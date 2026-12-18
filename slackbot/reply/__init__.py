"""Step 6: Reply.

Formats the Slack answer: number, definition, time period, "data as of" date,
verified/new marker, chart only if asked. Also the failure message.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from slackbot.catalog import get_metric

FAILURE_TEXT = "I couldn't get a reliable answer to that."
VERIFIED = "✓ verified"
NEW = "◇ new"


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
    data_as_of: Optional[str] = None,
    period_text: Optional[str] = None,
    notes: tuple[str, ...] = (),
    verified: bool = False,
) -> str:
    """The full Slack answer: title and marker, number or list, definition, period, data as of."""
    m = get_metric(metric_id)
    marker = VERIFIED if verified else NEW
    if table is not None:
        head = f"*{m.title}*  {marker}\n{format_table(table, m.unit, m.group_columns)}"
    else:
        head = f"*{m.title}*  {marker}\n{format_value(value, m.unit)}"
    lines = [head, f"What this measures: {m.description}"]
    lines.append(f"Period: {period_text}" if period_text else "Period: all data")
    if data_as_of:
        lines.append(f"Data as of {data_as_of}")
    lines.extend(f"_{n}_" for n in notes)
    return "\n".join(lines)


def format_failure() -> str:
    """The standard failure reply."""
    return FAILURE_TEXT
