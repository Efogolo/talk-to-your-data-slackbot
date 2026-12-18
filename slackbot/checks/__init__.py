"""Step 5: Check result.

Catches errors, empty results, values outside the metric's valid range,
and row-level output (answers are aggregates only). Also rejects generated
code whose SQL is not a read-only SELECT.
"""
from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from numbers import Real
from typing import Any, Optional

import pandas as pd

from slackbot.catalog import get_metric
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


@dataclass(frozen=True)
class CheckResult:
    """Outcome of the result gate: passed, the number, and why it failed (if it did)."""

    passed: bool
    value: Optional[float] = None
    reason: Optional[str] = None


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


def check(metric_id: str, result: ReasoningResult) -> CheckResult:
    """Gate a reasoning result: pass only a clean, in-range, aggregate number from read-only SQL."""
    if not result.ok or result.error:
        return _fail("error_payload")
    value = result.value
    if _is_empty(value):
        return _fail("empty_result")
    if _is_row_level(value):
        return _fail("row_level_output")
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        return _fail("not_a_number")
    if not sql_is_read_only(result.generated_code):
        return _fail("non_select_sql")
    low, high = get_metric(metric_id).valid_range
    if (low is not None and value < low) or (high is not None and value > high):
        return _fail("out_of_range")
    return CheckResult(True, float(value))
