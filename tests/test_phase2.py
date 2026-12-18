"""Phase 2 tests: result checks."""
import json

import numpy as np
import pandas as pd
import pytest

from slackbot import checks, event_log, orchestrator, reasoning
from slackbot.reasoning import ReasoningResult

SQL_CODE = 'df = execute_sql_query("SELECT 100.0 * COUNT(*) FILTER (WHERE outcome = \'converted\') / COUNT(*) FROM trials")\nresult = {"type": "number", "value": df.iloc[0, 0]}'
M = "trial_conversion_rate"


def res(value, code=SQL_CODE, ok=True, error=None):
    return ReasoningResult(ok, value, code, error)


def test_pass():
    v = checks.check(M, res(np.float64(41.3)))
    assert v.passed and v.value == 41.3


@pytest.mark.parametrize("value", [-0.1, 100.1])
def test_out_of_range(value):
    assert checks.check(M, res(value)).reason == "out_of_range"


def test_open_ended_range():
    assert checks.check("users_canceled", res(10**9)).passed


@pytest.mark.parametrize("value", [None, "", "  ", float("nan")])
def test_empty(value):
    assert checks.check(M, res(value)).reason == "empty_result"


def test_error_payload():
    assert checks.check(M, res(None, ok=False, error="boom")).reason == "error_payload"


@pytest.mark.parametrize(
    "value",
    [pd.DataFrame({"user_id": [1]}), [1, 2], {"a": 1}, "user_id 1, 2", pd.Series([1])],
)
def test_row_level(value):
    assert checks.check(M, res(value)).reason == "row_level_output"


def test_not_a_number():
    assert checks.check(M, res("forty")).reason == "not_a_number"


@pytest.mark.parametrize(
    "code",
    [
        'execute_sql_query("DELETE FROM trials")',
        'execute_sql_query("UPDATE trials SET outcome = \'x\'")',
        'execute_sql_query("SELECT 1; DROP TABLE trials")',
        'execute_sql_query("SELECT * INTO new_t FROM trials")',
        'execute_sql_query("WITH d AS (DELETE FROM trials RETURNING *) SELECT count(*) FROM d")',
        'x = 1',
        None,
    ],
)
def test_non_select_sql(code):
    assert checks.check(M, res(50, code=code)).reason == "non_select_sql"


def test_quoted_keyword_in_select_is_fine():
    code = "execute_sql_query(\"SELECT COUNT(*) FROM trials WHERE outcome = 'update'\")"
    assert checks.check(M, res(50, code=code)).passed


def test_orchestrator_rejects_and_logs(monkeypatch, tmp_path):
    real = event_log.log_question
    monkeypatch.setattr(event_log, "log_question", lambda q, m, c, o, e=None: real(q, m, c, o, e, log_dir=tmp_path))
    monkeypatch.setattr(reasoning, "run", lambda r, p=None: res(250))
    out = []
    orchestrator.handle("q", out.append, None, lambda q, p: {"action": M, "candidates": [], "period": None, "breakdown": None})
    assert out[-1] == "I couldn't get a reliable answer to that."
    line = json.loads((tmp_path / "questions.jsonl").read_text())
    assert line["outcome"] == "failure" and "out_of_range" in line["error"]
