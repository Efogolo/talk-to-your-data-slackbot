"""Step 6: Reply.

Formats the Slack answer: number, definition, time period, "data as of" date,
verified/new marker, chart only if asked. Also the failure message.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from slackbot.catalog import get_metric

FAILURE_TEXT = "I couldn't get a reliable answer to that."


def format_value(value: float, unit: str) -> str:
    """Format one number for Slack by unit (percent, usd or count)."""
    if unit == "percent":
        return f"{value:.1f}%"
    if unit == "usd":
        return f"${value:,.2f}"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def _label(value: object) -> str:
    return value.strftime("%Y-%m") if isinstance(value, (pd.Timestamp,)) else str(value)


def format_table(df: pd.DataFrame, unit: str, label_columns: tuple[str, ...]) -> str:
    """Render a grouped-totals table as a short bullet list."""
    lowered = {c.lower() for c in label_columns}
    labels = [c for c in df.columns if str(c).lower() in lowered]
    values = [c for c in df.columns if c not in labels]
    lines = []
    for _, row in df.iterrows():
        name = " / ".join(_label(row[c]) for c in labels)
        nums = " · ".join(
            format_value(float(row[c]), unit) + ("" if len(values) == 1 else f" {c}") for c in values
        )
        lines.append(f"• {name}: {nums}")
    return "\n".join(lines)


def format_answer(
    metric_id: str,
    value: Optional[float] = None,
    table: Optional[pd.DataFrame] = None,
    window: Optional[tuple[str, str]] = None,
    parameters: Optional[dict] = None,
    notes: tuple[str, ...] = (),
) -> str:
    """Turn a passing number or table into one Slack message."""
    m = get_metric(metric_id)
    if table is not None:
        body = f"*{m.title}*\n{format_table(table, m.unit, m.group_columns)}"
    else:
        body = f"*{m.title}*: {format_value(value, m.unit)}"
    lines = [body]
    period = (parameters or {}).get("period")
    if period:
        lines.append(f"Period: {period}")
    if window:
        lines.append(f"Data as of {window[1]} (covers {window[0]} to {window[1]})")
    lines.extend(f"_{n}_" for n in notes)
    return "\n".join(lines)


def format_failure() -> str:
    """The standard failure reply."""
    return FAILURE_TEXT
