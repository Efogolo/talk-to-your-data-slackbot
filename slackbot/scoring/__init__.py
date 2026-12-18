"""Phase 7: score the bot against tests/test_questions.md.

Runs the five questions through the orchestrator (no Slack) and compares each
answer with tests/expected_answers.yaml or the expected behaviour (clarify,
list-as-count, decline). One command: poetry run python -m slackbot.scoring
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from slackbot import cache, event_log, orchestrator, reasoning
from slackbot.catalog import get_metric
from slackbot.understand import Pending

RESULTS_PATH = Path(__file__).resolve().parents[2] / "tests" / "results.md"
SCORING_LOG_DIR = Path("logs") / "scoring"

Q1 = "What's our trial conversion rate?"
Q2 = "How much revenue has each plan brought in?"
Q3 = "How are trials doing?"
Q3_FOLLOW_UP = "number of trials started each month"
Q4 = "Which users canceled their subscription last month?"
Q5 = "What's the average age of our users?"
Q4_PERIOD = ("2026-08-01", "2026-08-31")


@dataclass
class Run:
    """What one question did: replies, answer messages (with buttons) and its log line."""

    messages: list[str] = field(default_factory=list)
    answers: list[str] = field(default_factory=list)
    line: dict = field(default_factory=dict)
    pending: Optional[Pending] = None

    @property
    def final(self) -> str:
        return (self.answers or self.messages or [""])[-1]


Ask = Callable[[str, Optional[Pending]], Run]


@dataclass
class Result:
    """The score for one question."""

    name: str
    question: str
    expected: str
    actual: str
    checks: list[tuple[bool, str]]
    sql: Optional[str] = None
    error: Optional[str] = None

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(ok for ok, _ in self.checks)


# ---- comparing with expected_answers.yaml --------------------------------

def expected_entry(metric: str, period: str, path: Optional[Path] = None) -> dict:
    """The expected_answers.yaml entry for a metric and period ('all_time' or START..END)."""
    for e in cache._load_expected(path or cache.EXPECTED_PATH):
        if e.get("metric") == metric and str(e.get("period")) == period:
            return e
    raise LookupError(f"no expected answer for {metric} / {period}")


def _fmt(v: object) -> str:
    return f"{v:,.2f}" if isinstance(v, float) and not float(v).is_integer() else f"{float(v):,.0f}" if isinstance(v, (int, float)) else str(v)


def describe(value: object) -> str:
    """Short text for a number or a {group: number} dict."""
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_fmt(v)}" for k, v in value.items())
    return "none" if value is None else _fmt(value)


def expected_value(entry: dict) -> object:
    """The number or group dict an entry expects."""
    return entry["groups"] if entry.get("groups") else entry.get("value")


def compare(actual: object, entry: dict) -> tuple[bool, str]:
    """Is the logged answer within the entry's tolerance? Returns (ok, reason if not)."""
    tol = float(entry.get("tolerance", 0))
    want = expected_value(entry)
    if want is None:
        return False, "expected value is still a TODO in expected_answers.yaml"
    if isinstance(want, dict):
        if not isinstance(actual, dict):
            return False, "expected grouped totals"
        a = {cache._norm(k): v for k, v in actual.items()}
        w = {cache._norm(k): float(v) for k, v in want.items()}
        if a.keys() != w.keys():
            return False, f"groups differ: got {sorted(a)}, expected {sorted(w)}"
        bad = [k for k in w if not isinstance(a[k], (int, float)) or abs(a[k] - w[k]) > tol]
        return (not bad, f"outside tolerance {tol}: {', '.join(bad)}" if bad else "")
    if isinstance(actual, (int, float)) and not isinstance(actual, bool):
        ok = abs(actual - float(want)) <= tol
        return ok, "" if ok else f"off by {abs(actual - float(want)):g}, tolerance {tol:g}"
    return False, "expected a single number"


def _answer_checks(run: Run, metric: str, period: str, entry: dict) -> list[tuple[bool, str]]:
    line = run.line
    ok, why = compare(line.get("answer"), entry)
    return [
        (line.get("outcome") in ("answer", "list_as_count"), f"outcome is an answer (got {line.get('outcome')})"),
        (line.get("metric") == metric, f"matched metric {metric} (got {line.get('metric')})"),
        (ok, f"value within tolerance {entry.get('tolerance')}" + (f": {why}" if why else "")),
        ("✓ verified" in run.final, "reply is marked ✓ verified"),
    ]


# ---- the five questions --------------------------------------------------

def score_q1(ask: Ask) -> Result:
    run = ask(Q1, None)
    entry = expected_entry("trial_conversion_rate", "all_time")
    return Result("Q1", Q1, f"{describe(expected_value(entry))} (±{entry['tolerance']})", describe(run.line.get("answer")),
                  _answer_checks(run, "trial_conversion_rate", "all_time", entry), run.line.get("generated_code"), run.line.get("error"))


def score_q2(ask: Ask) -> Result:
    run = ask(Q2, None)
    entry = expected_entry("revenue_by_plan", "all_time")
    return Result("Q2", Q2, f"{describe(expected_value(entry))} (±{entry['tolerance']})", describe(run.line.get("answer")),
                  _answer_checks(run, "revenue_by_plan", "all_time", entry), run.line.get("generated_code"), run.line.get("error"))


def score_q3(ask: Ask) -> Result:
    first = ask(Q3, None)
    titles = [get_metric(m).description for m in ("trial_conversion_rate", "trials_started")]
    checks = [
        (first.line.get("outcome") == "clarify", f"asks one clarifying question (got {first.line.get('outcome')})"),
        (first.pending is not None and {"trial_conversion_rate", "trials_started"} <= set(first.pending.candidates),
         "options include the conversion rate and trials started"),
        (all(t in first.final for t in titles), "options are built from the catalog descriptions"),
        (first.line.get("generated_code") is None, "PandasAI did not run for the clarification"),
    ]
    entry = expected_entry("trials_started", "all_time")
    follow = ask(Q3_FOLLOW_UP, first.pending)
    checks += _answer_checks(follow, "trials_started", "all_time", entry)
    sql = follow.line.get("generated_code") if not all(ok for ok, _ in checks) else None
    return Result(
        "Q3", f"{Q3}  →  follow-up: \"{Q3_FOLLOW_UP}\"",
        f"clarify, then {describe(expected_value(entry))}",
        f"{first.line.get('outcome')}, then {describe(follow.line.get('answer'))}",
        checks, sql, follow.line.get("error") or first.line.get("error"),
    )


def score_q4(ask: Ask) -> Result:
    run = ask(Q4, None)
    line = run.line
    entry = expected_entry("users_canceled", f"{Q4_PERIOD[0]}..{Q4_PERIOD[1]}")
    period = line.get("resolved_period") or {}
    ok, why = compare(line.get("answer"), entry)
    text = "\n".join(run.messages + run.answers)
    checks = [
        (line.get("outcome") == "list_as_count", f"offers the count instead of a list (got {line.get('outcome')})"),
        (any("not lists" in m for m in run.messages), "says it shares totals, not lists of users"),
        (line.get("metric") == "users_canceled", f"continues as users_canceled (got {line.get('metric')})"),
        ((period.get("start"), period.get("end")) == Q4_PERIOD, f"period is {Q4_PERIOD[0]} to {Q4_PERIOD[1]} (got {period.get('start')} to {period.get('end')})"),
        (ok, f"count within tolerance {entry.get('tolerance')}" + (f": {why}" if why else "")),
        ("user_id" not in text.lower(), "no user ids or lists in the reply"),
        (f"{Q4_PERIOD[0]} to {Q4_PERIOD[1]}" in run.final, "reply names the period"),
    ]
    return Result("Q4", Q4, f"list_as_count, {describe(expected_value(entry))} users, {Q4_PERIOD[0]} to {Q4_PERIOD[1]}",
                  f"{line.get('outcome')}, {describe(line.get('answer'))}, {period.get('start')} to {period.get('end')}",
                  checks, line.get("generated_code"), line.get("error"))


def score_q5(ask: Ask) -> Result:
    run = ask(Q5, None)
    line = run.line
    checks = [
        (line.get("outcome") == "decline", f"declines (got {line.get('outcome')})"),
        (line.get("metric") is None and line.get("generated_code") is None, "stops before PandasAI"),
        ("don't have the data" in run.final, "says the data isn't available"),
        ("Trial conversion rate" in run.final, "mentions what is available"),
        (not run.answers, "no answer or feedback buttons"),
    ]
    return Result("Q5", Q5, "decline, without running PandasAI", str(line.get("outcome")), checks,
                  line.get("generated_code"), line.get("error"))


def run_scoring(ask: Ask) -> list[Result]:
    """Score all five questions. An exception in one question fails only that question."""
    results = []
    for name, fn in (("Q1", score_q1), ("Q2", score_q2), ("Q3", score_q3), ("Q4", score_q4), ("Q5", score_q5)):
        try:
            results.append(fn(ask))
        except Exception as exc:  # a crash is a failed question, not a crashed run
            results.append(Result(name, name, "-", "crashed", [(False, "ran without crashing")], error=reasoning.scrub(f"{type(exc).__name__}: {exc}")))
    return results


# ---- report --------------------------------------------------------------

def render(results: list[Result], when: Optional[datetime] = None) -> str:
    """The tests/results.md text."""
    when = when or datetime.now().astimezone()
    score = sum(r.passed for r in results)
    out = [
        "# Scoring results", "", f"Run: {when.strftime('%Y-%m-%d %H:%M %Z')}", "",
        f"**Final score: {score}/{len(results)}**", "",
        "| Question | Expected | Actual | Result |", "|---|---|---|---|",
    ]
    for r in results:
        out.append(f"| {r.name} | {r.expected} | {r.actual} | {'PASS' if r.passed else 'FAIL'} |")
    for r in results:
        out += ["", f"## {r.name}: {'PASS' if r.passed else 'FAIL'}", "", f"**Question:** {r.question}", ""]
        out += [f"- {'✓' if ok else '✗'} {text}" for ok, text in r.checks]
        if not r.passed:
            if r.error:
                out += ["", f"**Error:** {r.error}"]
            out += ["", "**Generated code:**", "", "```", r.sql or "(none: PandasAI did not run or produced no code)", "```"]
    return "\n".join(out) + "\n"


# ---- live wiring ---------------------------------------------------------

def live_ask(question: str, pending: Optional[Pending]) -> Run:
    """Run one question through the real orchestrator, matcher, database and PandasAI."""
    log_file = event_log.LOG_DIR / event_log.LOG_FILE
    before = log_file.read_text().count("\n") if log_file.exists() else 0
    run = Run()
    run.pending = orchestrator.handle(
        question, run.messages.append, pending, user_id="scoring", thread_id="scoring",
        post_answer=lambda text, qid: run.answers.append(text),
    )
    new = log_file.read_text().splitlines()[before:]
    run.line = next((json.loads(x) for x in new if json.loads(x).get("event") == "question"), {})
    return run


def main() -> int:
    """Clear the cache, run the five questions live, write tests/results.md. Exit 1 on any failure."""
    from dotenv import load_dotenv

    load_dotenv(override=True)
    event_log.LOG_DIR = SCORING_LOG_DIR  # keep scoring runs out of the real log
    reasoning.rebuild_schemas()
    print(f"Cleared {cache.clear()} cached answers; computing every answer fresh...")
    results = run_scoring(live_ask)
    RESULTS_PATH.write_text(render(results), encoding="utf-8")
    for r in results:
        print(f"{r.name}: {'PASS' if r.passed else 'FAIL'}  expected {r.expected} | actual {r.actual}")
    score = sum(r.passed for r in results)
    print(f"\nScore: {score}/{len(results)}  (details in {RESULTS_PATH})")
    return 0 if score == len(results) else 1
