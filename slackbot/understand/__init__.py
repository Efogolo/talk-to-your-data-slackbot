"""Step 1: Understand.

Matches the question to a metric in the catalog. Decides whether to answer,
ask one clarifying question with options, decline (data we don't have),
or turn a list request into a count.

The LLM only picks a catalog metric id (or clarify / decline / list_as_count)
and parameters. Code validates everything and builds every message from the catalog.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from slackbot.catalog import Metric, all_metrics

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
SPECIAL = ("clarify", "decline", "list_as_count")
COUNT_METRIC = "users_canceled"  # a list request about users becomes this count
PERIOD_RE = re.compile(r"^[A-Za-z0-9 ,/\-]{1,40}$")

DATA_HINT = (
    "The database has five tables: users (country, device type, sign-up date), "
    "subscriptions (plan, status, start/end dates), sessions (listen/browse activity), "
    "payments (amount in USD, payment date) and trials (outcome, started_at). "
    "It has no personal attributes such as age, gender or income."
)


@dataclass(frozen=True)
class Pending:
    """A clarifying question waiting for its answer in a thread (kept by the Slack app)."""

    question: str
    candidates: tuple[str, ...]


@dataclass(frozen=True)
class Understanding:
    """What step 1 decided. action is metric, clarify, decline or list_as_count."""

    action: str
    metric_id: Optional[str] = None
    parameters: dict = field(default_factory=dict)
    message: Optional[str] = None
    candidates: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


Matcher = Callable[[str, Optional[Pending]], dict]


def _response_schema(ids: list[str]) -> dict:
    nullable_str = {"type": ["string", "null"]}
    return {
        "name": "match",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["action", "candidates", "period", "breakdown"],
            "properties": {
                "action": {"type": "string", "enum": ids + list(SPECIAL)},
                "candidates": {"type": "array", "items": {"type": "string", "enum": ids}},
                "period": nullable_str,
                "breakdown": nullable_str,
            },
        },
    }


def _system_prompt(metrics: dict[str, Metric]) -> str:
    lines = [
        f"- {m.id}: {m.description}. Examples: {'; '.join(m.phrasings)}" for m in metrics.values()
    ]
    return (
        "You match a business question about a subscription app to ONE metric in a catalog.\n"
        "Catalog:\n" + "\n".join(lines) + "\n\n" + DATA_HINT + "\n\n"
        "Set action to a metric id when the question clearly means that metric. "
        "Use 'clarify' when it could mean more than one metric, or asks for something related "
        "that is not in the catalog (put the closest metric ids in candidates). "
        "Use 'decline' when the question needs data that does not exist in the tables. "
        "Use 'list_as_count' when the user asks for a list of users or records "
        "(put the metric that counts them in candidates). "
        "period: the time period asked for, in the user's words, or null. "
        "breakdown: the grouping asked for (e.g. plan, country), or null. "
        "Reply with JSON only."
    )


def llm_match(question: str, pending: Optional[Pending] = None) -> dict:
    """Ask the LLM (temperature 0, structured output) to match the question to a metric."""
    import litellm

    metrics = all_metrics()
    user = question
    if pending:
        options = "; ".join(f"{i}. {c}" for i, c in enumerate(pending.candidates, 1))
        user = (
            f"Original question: {pending.question}\n"
            f"I asked which they meant. Options: {options}\n"
            f"Their answer: {question}"
        )
    resp = litellm.completion(
        model=MODEL,
        temperature=0,
        messages=[{"role": "system", "content": _system_prompt(metrics)}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": _response_schema(list(metrics))},
    )
    return json.loads(resp.choices[0].message.content)


def _available(metrics: dict[str, Metric]) -> str:
    return "\n".join(f"• {m.title}: {m.description}" for m in metrics.values())


def _validate_parameters(metric: Metric, raw: dict) -> tuple[dict, list[str]]:
    """Keep only allowed, well-formed parameters; say what was dropped."""
    params: dict = {}
    notes: list[str] = []
    period, breakdown = raw.get("period"), raw.get("breakdown")
    if period:
        if "period" in metric.allowed_parameters and PERIOD_RE.match(period):
            params["period"] = period.strip()
        else:
            notes.append(f"I ignored the period \"{period[:40]}\" because I can't apply it to this metric.")
    if breakdown:
        if "breakdown" in metric.allowed_parameters and breakdown.lower() in metric.allowed_breakdowns:
            params["breakdown"] = breakdown.lower()
        elif breakdown.lower() not in metric.group_columns:  # inherent groupings need no note
            notes.append(f"I can't break this down by {breakdown[:40]}, so I ignored that.")
    return params, notes


def _clarify(candidates: list[str], metrics: dict[str, Metric]) -> Understanding:
    ids = candidates or list(metrics)
    options = "\n".join(f"{i}. {metrics[c].title}: {metrics[c].description}" for i, c in enumerate(ids, 1))
    msg = f"I want to get this right. Which of these do you mean?\n{options}"
    return Understanding("clarify", message=msg, candidates=tuple(ids))


def understand(
    question: str, pending: Optional[Pending] = None, matcher: Matcher = llm_match
) -> Understanding:
    """Decide how to handle a question. With `pending`, this is the one clarification answer."""
    metrics = all_metrics()
    raw = matcher(question, pending)
    action = raw.get("action")
    candidates = [c for c in raw.get("candidates") or [] if c in metrics]

    if action in metrics:
        params, notes = _validate_parameters(metrics[action], raw)
        return Understanding("metric", action, params, candidates=(action,), notes=tuple(notes))

    if action == "decline":
        msg = f"I don't have the data to answer that. Here's what I can answer:\n{_available(metrics)}"
        return Understanding("decline", message=msg)

    if action == "list_as_count":
        mid = candidates[0] if candidates else COUNT_METRIC
        params, notes = _validate_parameters(metrics[mid], raw)
        msg = f"I can share totals, not lists of users, so here's the count instead ({metrics[mid].title}). Working on it..."
        return Understanding("list_as_count", mid, params, message=msg, notes=tuple(notes))

    if action == "clarify":
        if pending is None:
            return _clarify(candidates, metrics)
        # Second round: no more questions. Use the closest metric and say so.
        mid = (candidates or [c for c in pending.candidates if c in metrics] or [COUNT_METRIC])[0]
        params, notes = _validate_parameters(metrics[mid], raw)
        notes.append(f"I wasn't sure which you meant, so I used {metrics[mid].title}.")
        return Understanding("metric", mid, params, candidates=(mid,), notes=tuple(notes))

    raise ValueError(f"matcher returned an invalid action: {action!r}")
