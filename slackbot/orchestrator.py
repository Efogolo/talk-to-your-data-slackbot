"""Runs one question through the six steps in order.

Understand -> Check cache -> Route -> PandasAI -> Check result -> Reply.
Understand picks the metric, the period is resolved to dates, then the cache
is checked before route -> PandasAI -> checks.
"""
from __future__ import annotations

from typing import Callable, Optional

from slackbot import cache, checks, data_window, event_log, periods, reasoning, reply, router, understand
from slackbot.understand import Pending, Understanding

WORKING = "Working on it..."


def _fail(question: str, metric: Optional[str], code: Optional[str], reason: str, post: Callable[[str], None]) -> None:
    post(reply.format_failure())
    event_log.log_question(question, metric, code, "failure", reason)


def _answer(question: str, u: Understanding, post: Callable[[str], None]) -> None:
    """Resolve period -> route -> PandasAI -> checks -> reply for a matched metric."""
    window = data_window.get_window(u.metric_id)
    try:
        period = periods.resolve(u.parameters.get("period") or {"kind": "all_time"}, window)
    except periods.OutsideWindow as exc:
        post(
            f"I don't have data for {exc.requested[0]} to {exc.requested[1]}. "
            f"The data only covers {exc.window[0]} to {exc.window[1]}."
        )
        return event_log.log_question(question, u.metric_id, None, "decline", "period_outside_data_window")
    except periods.PeriodError as exc:  # e.g. window unknown for a relative period
        return _fail(question, u.metric_id, None, f"period_unresolved: {exc}", post)

    key = cache.make_key(u.metric_id, u.parameters, period.key()) if window else None  # no window, no stable key
    entry = cache.get(key) if key else None
    if entry is None:
        params = {"period_start": period.start.isoformat(), "period_end": period.end.isoformat()} if period.filtered else {}
        result = reasoning.run(router.route(u.metric_id), params)
        verdict = checks.check(u.metric_id, result)
        if not verdict.passed:
            detail = f" ({result.error})" if result.error else ""
            return _fail(question, u.metric_id, result.generated_code, f"check_failed:{verdict.reason}{detail}", post)
        entry = cache.Entry.new(verdict.value, verdict.table)  # same shape on a hit and a miss
        if key:
            cache.put(key, entry)  # only results that passed the checks get here
        code = result.generated_code
    else:
        code = None  # cache hit: PandasAI did not run
    pid = cache.period_id(period.key(), period.filtered)
    verified = cache.is_verified(u.metric_id, u.parameters, pid, entry)
    notes = u.notes + ((period.note,) if period.note else ())
    post(reply.format_answer(u.metric_id, entry.value, entry.table, window[1] if window else None, period.text if period.start else None, notes, verified))
    event_log.log_question(question, u.metric_id, code, "answer", None)


def handle(
    question: str,
    post: Callable[[str], None],
    pending: Optional[Pending] = None,
    matcher: understand.Matcher = understand.llm_match,
) -> Optional[Pending]:
    """Run one question; `post` sends each reply to the thread.

    Returns a Pending when a clarifying question was asked, so the caller can
    hold it for the thread's next message. Pass it back in as `pending`.
    """
    try:
        u = understand.understand(question, pending, matcher)
        if u.action == "clarify":
            post(u.message)
            event_log.log_question(question, None, None, "clarify", None)
            return Pending(question, u.candidates)
        if u.action == "decline":
            post(u.message)
            event_log.log_question(question, None, None, "decline", None)
            return None
        post(u.message if u.action == "list_as_count" else WORKING)
        _answer(question, u, post)
    except Exception as exc:  # never a stack trace in Slack
        _fail(question, None, None, f"{type(exc).__name__}: {reasoning.scrub(str(exc))}", post)
    return None
