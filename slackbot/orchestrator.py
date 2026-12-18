"""Runs one question through the six steps in order.

Understand -> Check cache -> Route -> PandasAI -> Check result -> Reply.
Phase 3: understand picks the metric. The cache step arrives in Phase 4.
"""
from __future__ import annotations

from typing import Callable, Optional

from slackbot import checks, data_window, event_log, reasoning, reply, router, understand
from slackbot.understand import Pending, Understanding

WORKING = "Working on it..."


def _fail(question: str, metric: Optional[str], code: Optional[str], reason: str, post: Callable[[str], None]) -> None:
    post(reply.format_failure())
    event_log.log_question(question, metric, code, "failure", reason)


def _answer(question: str, u: Understanding, post: Callable[[str], None]) -> None:
    """Route -> PandasAI -> checks -> reply for a matched metric."""
    result = reasoning.run(router.route(u.metric_id), u.parameters)
    verdict = checks.check(u.metric_id, result)
    if not verdict.passed:
        detail = f" ({result.error})" if result.error else ""
        return _fail(question, u.metric_id, result.generated_code, f"check_failed:{verdict.reason}{detail}", post)
    text = reply.format_answer(
        u.metric_id, verdict.value, verdict.table, data_window.get_window(u.metric_id), u.parameters, u.notes
    )
    post(text)
    event_log.log_question(question, u.metric_id, result.generated_code, "answer", None)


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
