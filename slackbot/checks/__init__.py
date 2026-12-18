"""Step 5: Check result.

Catches errors, empty results, values outside the metric's valid range,
and row-level output (answers are aggregates only). Also rejects generated
code whose SQL is not a read-only SELECT.
"""
from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass, field
from numbers import Real
from typing import Any, Optional

import pandas as pd

from pandas.api.types import is_bool_dtype, is_numeric_dtype

from slackbot.catalog import Metric, get_metric
from slackbot.reasoning import ReasoningResult

SQL_START = re.compile(
    r"^\s*(with|select|insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|copy|call|do|vacuum|set)\b",
    re.IGNORECASE,
)
WRITE_WORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|copy|call|into|vacuum|set)\b",
    re.IGNORECASE,
)
QUOTED = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/", re.DOTALL)


MAX_TABLE_ROWS = 24
ID_COLUMNS = {"user_id", "subscription_id", "trial_id", "payment_id"}


@dataclass(frozen=True)
class CheckResult:
    """Outcome of the result gate: passed, the number or table, and why it failed (if it did)."""

    passed: bool
    value: Optional[float] = None
    reason: Optional[str] = None
    table: Optional[pd.DataFrame] = field(default=None, compare=False)


def _fail(reason: str) -> CheckResult:
    return CheckResult(False, None, reason)


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, Real) and not isinstance(value, bool):
        return math.isnan(value)
    return False


def _is_row_level(value: Any) -> bool:
    if isinstance(value, (pd.DataFrame, pd.Series, list, tuple, set, dict)):
        return True
    return isinstance(value, str) and "user_id" in value.lower()


def _sql_statements(code: str) -> list[str]:
    """Pull SQL strings out of generated Python (or treat the text as SQL itself)."""
    try:
        strings = [n.value for n in ast.walk(ast.parse(code))
                   if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    except SyntaxError:
        strings = [code]
    return [s for s in strings if SQL_START.match(s)]


def sql_is_read_only(code: Optional[str]) -> bool:
    """True only if the code holds at least one SQL statement and all are plain SELECT/WITH reads."""
    if not code:
        return False
    statements = _sql_statements(code)
    if not statements:
        return False
    for stmt in statements:
        body = QUOTED.sub(" ", stmt).strip().rstrip(";").strip()
        if ";" in body:  # stacked statements
            return False
        if not re.match(r"(select|with)\b", body, re.IGNORECASE) or WRITE_WORDS.search(body):
            return False
    return True


def _is_id_column(name: object) -> bool:
    n = str(name).strip().lower()
    return n in ID_COLUMNS or n == "id" or n.endswith("_id")


def _in_range(values: Any, metric: Metric) -> bool:
    low, high = metric.valid_range
    return not ((low is not None and (values < low).any()) or (high is not None and (values > high).any()))


def check_table(metric: Metric, df: pd.DataFrame) -> Optional[str]:
    """Return a failure reason for a grouped-totals table, or None if it is acceptable."""
    if df.empty:
        return "empty_result"
    if any(_is_id_column(c) for c in df.columns):
        return "id_column"
    if len(df) > MAX_TABLE_ROWS:
        return "too_many_rows"
    allowed = {c.lower() for c in metric.group_columns}
    labels = [c for c in df.columns if str(c).strip().lower() in allowed]
    values = [c for c in df.columns if c not in labels]
    if not labels or not values:
        return "unexpected_columns"
    if any(not is_numeric_dtype(df[c]) or is_bool_dtype(df[c]) for c in values):
        return "unexpected_columns"
    if df[values].isna().any().any():
        return "not_a_number"
    if df.duplicated(subset=labels).any():
        return "duplicate_groups"
    if not all(_in_range(df[c], metric) for c in values):
        return "out_of_range"
    return None


def check(metric_id: str, result: ReasoningResult) -> CheckResult:
    """Gate a reasoning result: pass only a clean, in-range aggregate from read-only SQL."""
    metric = get_metric(metric_id)
    if not result.ok or result.error:
        return _fail("error_payload")
    value = result.value
    if isinstance(value, pd.DataFrame) and metric.result_kind == "table":
        reason = check_table(metric, value)
        if reason is None and not sql_is_read_only(result.generated_code):
            reason = "non_select_sql"
        return _fail(reason) if reason else CheckResult(True, table=value.reset_index(drop=True))
    if _is_empty(value):
        return _fail("empty_result")
    if _is_row_level(value):
        return _fail("row_level_output")
    if metric.result_kind == "table":
        return _fail("not_a_table")
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        return _fail("not_a_number")
    if not sql_is_read_only(result.generated_code):
        return _fail("non_select_sql")
    if not _in_range(pd.Series([value]), metric):
        return _fail("out_of_range")
    return CheckResult(True, float(value))
