"""Phase 5 tests: full event log, and no 'Working on it...' on a cache hit."""
import json

import pandas as pd
import pytest

from slackbot import cache, event_log, orchestrator, reasoning
from slackbot.reasoning import ReasoningResult

SQL = 'execute_sql_query("SELECT 1")'
ALL = {"kind": "all_time", "n": None, "month": None, "start": None, "end": None}
WORKING = "Working on it..."


def matcher(action, candidates=(), period=None):
    return lambda q, p: {"action": action, "candidates": list(candidates), "period": period or ALL, "breakdown": None}


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda mid: ("2024-01-02", "2026-08-20"))
    calls = []

    def set_result(result):
        monkeypatch.setattr(reasoning, "run", lambda r, p=None: calls.append(r.metric_id) or result)

    def ask(m, question="q", pending=None, user="U1", thread="T1"):
        out = []
        new = orchestrator.handle(question, out.append, pending, m, user_id=user, thread_id=thread)
        return out, new

    def lines():
        f = tmp_path / "questions.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    return ask, set_result, lines, calls


def test_answer_line_has_every_field(run):
    ask, set_result, lines, _ = run
    set_result(ReasoningResult(True, 50.03, SQL))
    ask(matcher("trial_conversion_rate", period={**ALL, "kind": "month", "month": "2026-07"}), "What's our conversion rate?")
    (line,) = lines()
    assert line["question"] == "What's our conversion rate?"
    assert (line["user_id"], line["thread_id"]) == ("U1", "T1")
    assert line["metric"] == "trial_conversion_rate"
    assert line["parameters"] == {"period": {"kind": "month", "month": "2026-07"}}
    assert line["resolved_period"] == {"start": "2026-07-01", "end": "2026-07-31", "label": "2026-07"}
    assert line["generated_code"] == SQL
    assert line["checks"] == {"passed": True, "reason": None, "from_cache": False}
    assert (line["cache"], line["outcome"], line["error"]) == ("miss", "answer", None)
    assert "ts" in line


def test_cache_hit_logged_and_no_working_message(run):
    ask, set_result, lines, calls = run
    set_result(ReasoningResult(True, 50.03, SQL))
    first, _ = ask(matcher("trial_conversion_rate"))
    second, _ = ask(matcher("trial_conversion_rate"))
    assert first[0] == WORKING and len(first) == 2
    assert len(second) == 1 and WORKING not in second[0]  # straight to the answer
    assert len(calls) == 1
    hit = lines()[1]
    assert hit["cache"] == "hit" and hit["generated_code"] is None
    assert hit["checks"] == {"passed": True, "reason": None, "from_cache": True}


def test_list_as_count_working_only_on_miss(run):
    ask, set_result, lines, _ = run
    set_result(ReasoningResult(True, 87, SQL))
    miss, _ = ask(matcher("list_as_count", ["users_canceled"]))
    hit, _ = ask(matcher("list_as_count", ["users_canceled"]))
    assert "not lists" in miss[0] and miss[0].endswith(WORKING) and len(miss) == 2
    assert len(hit) == 2 and "not lists" in hit[0] and WORKING not in "".join(hit)
    assert [l["outcome"] for l in lines()] == ["list_as_count", "list_as_count"]


def test_clarify_decline_and_failure_outcomes(run):
    ask, set_result, lines, _ = run
    _, pending = ask(matcher("clarify", ["trial_conversion_rate", "trials_started"]), "How are trials doing?")
    assert pending is not None
    ask(matcher("decline"), "average age?")
    set_result(ReasoningResult(True, 250.0, SQL))
    ask(matcher("trial_conversion_rate"))
    got = lines()
    assert [l["outcome"] for l in got] == ["clarify", "decline", "failure"]
    assert got[0]["cache"] is None and got[0]["user_id"] == "U1"
    assert got[2]["checks"] == {"passed": False, "reason": "out_of_range", "from_cache": False}
    assert got[2]["error"] == "check_failed:out_of_range" and got[2]["cache"] == "miss"


def test_outside_window_is_a_decline_with_reason(run):
    ask, _, lines, calls = run
    out, _ = ask(matcher("trials_started", period={**ALL, "kind": "month", "month": "2020-01"}))
    assert WORKING not in out and calls == []
    assert lines()[0]["outcome"] == "decline" and lines()[0]["error"] == "period_outside_data_window"


def test_unexpected_exception_logged_as_failure(run):
    ask, _, lines, _ = run

    def boom(q, p):
        raise RuntimeError("llm down")

    ask(boom)
    assert lines()[0]["outcome"] == "failure" and "llm down" in lines()[0]["error"]


def test_no_tokens_or_rows_in_the_log(run, monkeypatch, tmp_path):
    ask, set_result, lines, _ = run
    monkeypatch.setenv("OPENAI_API_KEY", "sk-supersecretvalue1234567890")
    monkeypatch.setenv("DB_PASS", "hunter2hunter2")
    set_result(ReasoningResult(False, None, SQL, "auth failed sk-supersecretvalue1234567890 pw hunter2hunter2 xoxb-123-abc"))
    ask(matcher("trial_conversion_rate"))
    text = (tmp_path / "questions.jsonl").read_text()
    assert "supersecret" not in text and "hunter2" not in text and "xoxb-123" not in text and "***" in text
    # a result table is never written to the log
    set_result(ReasoningResult(True, pd.DataFrame({"plan": ["annual", "monthly"], "revenue_usd": [622900.0, 1453128.0]}), SQL))
    ask(matcher("revenue_by_plan"))
    assert "622900" not in (tmp_path / "questions.jsonl").read_text()


def test_logger_stubs_objects_and_rejects_unknown_outcome(tmp_path):
    event_log.log_question({"question": "q", "outcome": "answer", "parameters": {"df": pd.DataFrame({"a": [1]})}}, log_dir=tmp_path)
    assert json.loads((tmp_path / "questions.jsonl").read_text())["parameters"] == {"df": "[omitted]"}
    with pytest.raises(ValueError):
        event_log.log_question({"question": "q", "outcome": "success"}, log_dir=tmp_path)


def test_orchestrator_never_logs_a_missing_outcome(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestrator, "_run", lambda *a: None)
    orchestrator.handle("q", lambda t: None)
    line = json.loads((tmp_path / "questions.jsonl").read_text())
    assert line["outcome"] == "failure" and line["error"] == "no_outcome_set"
