"""Runs one question through the six steps in order.

Understand -> Check cache -> Route -> PandasAI -> Check result -> Reply.
Phase 2: thin slice plus the result checks. The metric is hardcoded and the
question text is ignored.
"""
from __future__ import annotations

from slackbot import checks, event_log, reasoning, reply, router

HARDCODED_METRIC = "trial_conversion_rate"


def answer(question: str) -> str:
    """Route the hardcoded metric, run reasoning, check, log, and return the reply text."""
    result = reasoning.run(router.route(HARDCODED_METRIC))
    verdict = checks.check(HARDCODED_METRIC, result)
    if verdict.passed:
        text, outcome, error = reply.format_percentage(verdict.value), "answer", None
    else:
        text, outcome = reply.format_failure(), "failure"
        error = f"check_failed:{verdict.reason}" + (f" ({result.error})" if result.error else "")
    event_log.log_question(question, HARDCODED_METRIC, result.generated_code, outcome, error)
    return text
