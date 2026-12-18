"""Step 6: Reply.

Formats the Slack answer: number, definition, time period, "data as of" date,
verified/new marker, chart only if asked. Also the failure message.
"""
from __future__ import annotations

FAILURE_TEXT = "I couldn't get a reliable answer to that."


def format_percentage(value: float) -> str:
    """Turn a passing percentage into one Slack message."""
    return f"Trial conversion rate: {float(value):.1f}%"


def format_failure() -> str:
    """The standard failure reply."""
    return FAILURE_TEXT
