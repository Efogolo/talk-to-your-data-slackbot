"""Runs one question through the six steps in order.

Understand -> resolve period -> Check cache -> Route -> PandasAI -> Check result -> Reply.
Every question ends in exactly one event-log line, whichever way it exits.
"""
from __future__ import annotations

import uuid
from typing import Callable, Optional

from slackbot import cache, checks, data_window, event_log, periods, reasoning, reply, router, understand
from slackbot.catalog import get_metric
from slackbot.redact import scrub
from slackbot.understand import Pending, Understanding

WORKING = "Working on it..."
Post = Callable[[str], None]
PostAnswer = Callable[[str, str], None]  # (text, question_id): the answer message, with feedback buttons


def _answer_value(metric_id: str, entry: cache.Entry) -> object:
    """The number, or grouped totals as a small dict. Never individual rows."""
    if entry.table is None:
        return None if entry.value is None else float(entry.value)
    allowed = {c.lower() for c in get_metric(metric_id).group_columns}
    labels = [c for c in entry.table.columns if str(c).lower() in allowed]
    values = [c for c in entry.table.columns if c not in labels]
    out: dict = {}
    for _, row in entry.table.iterrows():
        name = " / ".join(str(row[c]) for c in labels)
        out[name] = float(row[values[0]]) if len(values) == 1 else {str(c): float(row[c]) for c in values}
    return out


def _fail(rec: dict, post: Post, reason: str) -> None:
    post(reply.format_failure())
    rec.update(outcome="failure", error=reason)


def _early(u: Understanding, post: Post, miss: bool) -> None:
    """The step 1 early reply. "Working on it..." only when PandasAI will actually run."""
    text = " ".join(t for t in (u.message if u.action == "list_as_count" else None, WORKING if miss else None) if t)
    if text:
        post(text)


def _answer(u: Understanding, post: Post, rec: dict, post_answer: Optional[PostAnswer] = None) -> None:
    """Resolve period -> cache -> route -> PandasAI -> checks -> reply for a matched metric."""
    rec.update(metric=u.metric_id, parameters=u.parameters)
    window = data_window.get_window(u.metric_id)
    try:
        period = periods.resolve(u.parameters.get("period") or {"kind": "all_time"}, window)
    except periods.OutsideWindow as exc:
        post(
            f"I don't have data for {exc.requested[0]} to {exc.requested[1]}. "
            f"The data only covers {exc.window[0]} to {exc.window[1]}."
        )
        return rec.update(outcome="decline", error="period_outside_data_window")
    except periods.PeriodError as exc:  # e.g. window unknown for a relative period
        return _fail(rec, post, f"period_unresolved: {exc}")
    start, end = period.key()
    rec["resolved_period"] = {"start": start, "end": end, "label": period.label}

    key = cache.make_key(u.metric_id, u.parameters, period.key()) if window else None  # no window, no stable key
    entry = cache.get(key) if key else None
    rec["cache"] = "hit" if entry else ("miss" if key else "uncached")
    _early(u, post, miss=entry is None)

    if entry is None:
        params = {"period_start": period.start.isoformat(), "period_end": period.end.isoformat()} if period.filtered else {}
        result = reasoning.run(router.route(u.metric_id), params)
        rec["generated_code"] = result.generated_code
        verdict = checks.check(u.metric_id, result)
        rec["checks"] = {"passed": verdict.passed, "reason": verdict.reason, "from_cache": False}
        if not verdict.passed:
            detail = f" ({result.error})" if result.error else ""
            return _fail(rec, post, f"check_failed:{verdict.reason}{detail}")
        entry = cache.Entry.new(verdict.value, verdict.table)  # same shape on a hit and a miss
        if key:
            cache.put(key, entry)  # only results that passed the checks get here
    else:
        rec["checks"] = {"passed": True, "reason": None, "from_cache": True}  # passed when it was stored

    verified = cache.is_verified(u.metric_id, u.parameters, cache.period_id(period.key(), period.filtered), entry)
    notes = u.notes + ((period.note,) if period.note else ())
    text = reply.format_answer(
        u.metric_id, entry.value, entry.table, window[1] if window else None,
        period.text if period.start else None, notes, verified,
    )
    rec["answer"] = _answer_value(u.metric_id, entry)
    if post_answer:  # only answers get feedback buttons
        post_answer(text, rec["question_id"])
    else:
        post(text)
    rec["outcome"] = "list_as_count" if u.action == "list_as_count" else "answer"


def _run(
    question: str, post: Post, pending: Optional[Pending], matcher: understand.Matcher, rec: dict,
    post_answer: Optional[PostAnswer] = None,
) -> Optional[Pending]:
    u = understand.understand(question, pending, matcher)
    if u.metric_id:
        rec["metric"] = u.metric_id
    if u.action == "clarify":
        post(u.message)
        rec["outcome"] = "clarify"
        return Pending(question, u.candidates)
    if u.action == "decline":
        post(u.message)
        rec["outcome"] = "decline"
        return None
    _answer(u, post, rec, post_answer)
    return None


def handle(
    question: str,
    post: Post,
    pending: Optional[Pending] = None,
    matcher: understand.Matcher = understand.llm_match,
    user_id: Optional[str] = None,
    thread_id: Optional[str] = None,
    post_answer: Optional[PostAnswer] = None,
) -> Optional[Pending]:
    """Run one question; `post` sends each reply to the thread. One log line per call.

    Returns a Pending when a clarifying question was asked, so the caller can
    hold it for the thread's next message. Pass it back in as `pending`.
    `post_answer(text, question_id)` sends answers (and only answers) with feedback buttons;
    without it, answers go through `post` as plain text.
    """
    rec: dict = {"question_id": uuid.uuid4().hex, "question": question, "user_id": user_id, "thread_id": thread_id}
    new_pending: Optional[Pending] = None
    try:
        new_pending = _run(question, post, pending, matcher, rec, post_answer)
    except Exception as exc:  # never a stack trace in Slack
        _fail(rec, post, f"{type(exc).__name__}: {scrub(str(exc))}")
    if not rec.get("outcome"):  # a path that forgot to set one is a bug; never log it as success
        rec.update(outcome="failure", error=rec.get("error") or "no_outcome_set")
    event_log.log_question(rec)
    return new_pending


def record_feedback(question_id: str, user_id: Optional[str], rating: str, thread_id: Optional[str] = None) -> None:
    """Log a thumbs up/down against one answer. Does not re-run the pipeline."""
    event_log.log_feedback(question_id, user_id, rating, thread_id)
