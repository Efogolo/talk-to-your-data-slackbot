"""Runs one question through the six steps in order.

Understand -> Check cache -> Route -> PandasAI -> Check result -> Reply.
Phase 1: thin slice. The metric is hardcoded and the question text is ignored.
"""
from __future__ import annotations

from slackbot import event_log, reasoning, reply, router

HARDCODED_METRIC = "trial_conversion_rate"


def answer(question: str) -> str:
    """Route the hardcoded metric, run reasoning, log, and return the reply text."""
    result = reasoning.run(router.route(HARDCODED_METRIC))
    try:
        if not result.ok:
            raise ValueError("reasoning failed")
        text, outcome = reply.format_percentage(result.value), "answer"
    except (ValueError, TypeError):  # failed call or non-numeric value
        text, outcome = reply.format_failure(), "failure"
    event_log.log_question(question, HARDCODED_METRIC, result.generated_code, outcome, result.error)
    return text
