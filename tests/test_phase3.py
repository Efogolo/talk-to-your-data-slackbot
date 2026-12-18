"""Phase 3 tests: understand (matcher mocked), tables in checks and reply, Slack filters."""
import json

import pandas as pd
import pytest

from slackbot import checks, event_log, orchestrator, reasoning, reply
from slackbot.reasoning import ReasoningResult
from slackbot.slack_app import should_handle_message
from slackbot.understand import Pending, understand

SQL = 'df = execute_sql_query("SELECT s.plan, SUM(p.amount_usd) FROM payments p JOIN subscriptions s ON 1=1 GROUP BY s.plan")'


ALL = {"kind": "all_time", "n": None, "month": None, "start": None, "end": None}


def per(kind, **kw):
    return {**ALL, "kind": kind, **kw}


def m(action, candidates=(), period=None, breakdown=None):
    return lambda q, p: {"action": action, "candidates": list(candidates), "period": period or ALL, "breakdown": breakdown}


# ---- understand ----------------------------------------------------------

def test_q1_clear_match():
    u = understand("What's our trial conversion rate?", matcher=m("trial_conversion_rate"))
    assert (u.action, u.metric_id) == ("metric", "trial_conversion_rate")


def test_q3_ambiguous_asks_once_with_catalog_descriptions():
    u = understand("How are trials doing?", matcher=m("clarify", ["trial_conversion_rate", "trials_started"]))
    assert u.action == "clarify" and u.candidates == ("trial_conversion_rate", "trials_started")
    assert "Share of finished trials" in u.message and "Number of trials started" in u.message


def test_q3_second_round_answers_with_closest_and_says_so():
    pending = Pending("How are trials doing?", ("trial_conversion_rate", "trials_started"))
    u = understand("hmm either", pending, m("clarify", []))
    assert u.action == "metric" and u.metric_id == "trial_conversion_rate"
    assert any("Trial conversion rate" in n for n in u.notes)


def test_q3_second_round_clear_answer():
    pending = Pending("How are trials doing?", ("trial_conversion_rate", "trials_started"))
    u = understand("the second one", pending, m("trials_started"))
    assert u.metric_id == "trials_started" and not u.notes


def test_related_not_in_catalog_offers_closest():
    u = understand("engagement score", matcher=m("clarify", ["trials_started"]))
    assert u.action == "clarify" and u.candidates == ("trials_started",)


def test_q4_list_request_becomes_count():
    u = understand("Which users canceled last month?", matcher=m("list_as_count", ["users_canceled"], per("last_full_month")))
    assert u.action == "list_as_count" and u.metric_id == "users_canceled"
    assert u.parameters == {"period": {"kind": "last_full_month"}} and "not lists" in u.message


def test_q5_decline_mentions_what_is_available():
    u = understand("What's the average age of our users?", matcher=m("decline"))
    assert u.action == "decline" and "Trial conversion rate" in u.message


def test_parameters_validated():
    u = understand("q", matcher=m("revenue_by_plan", breakdown="country"))
    assert u.parameters == {} and len(u.notes) == 1
    ok = understand("q", matcher=m("revenue_by_plan", breakdown="Plan", period=per("month", month="2025-03")))
    assert ok.parameters == {"period": {"kind": "month", "month": "2025-03"}, "breakdown": "plan"}


def test_malformed_period_declines_instead_of_guessing():
    u = understand("q", matcher=m("users_canceled", period=per("month", month="last march")))
    assert u.action == "decline" and "time period" in u.message


def test_invalid_action_raises():
    with pytest.raises(ValueError):
        understand("q", matcher=m("hack"))


# ---- orchestrator --------------------------------------------------------

@pytest.fixture
def logs(monkeypatch, tmp_path):
    real = event_log.log_question
    monkeypatch.setattr(event_log, "log_question", lambda q, mm, c, o, e=None: real(q, mm, c, o, e, log_dir=tmp_path))
    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda mid: ("2024-01-01", "2024-12-15"))
    return lambda: [json.loads(x) for x in (tmp_path / "questions.jsonl").read_text().splitlines()]


def test_clarify_returns_pending_and_never_reaches_pandasai(monkeypatch, logs):
    monkeypatch.setattr(reasoning, "run", lambda *a: pytest.fail("PandasAI must not run"))
    out = []
    pending = orchestrator.handle("How are trials doing?", out.append, None, m("clarify", ["trial_conversion_rate", "trials_started"]))
    assert pending == Pending("How are trials doing?", ("trial_conversion_rate", "trials_started"))
    assert len(out) == 1 and logs()[0]["outcome"] == "clarify"


def test_decline_stops_before_pandasai(monkeypatch, logs):
    monkeypatch.setattr(reasoning, "run", lambda *a: pytest.fail("PandasAI must not run"))
    out = []
    assert orchestrator.handle("age?", out.append, None, m("decline")) is None
    assert logs()[0]["outcome"] == "decline"


def test_list_as_count_runs_users_canceled(monkeypatch, logs):
    seen = {}
    monkeypatch.setattr(reasoning, "run", lambda r, p=None: seen.update(metric=r.metric_id, params=p) or ReasoningResult(True, 87, SQL))
    out = []
    orchestrator.handle("who canceled?", out.append, None, m("list_as_count", ["users_canceled"], per("last_full_month")))
    assert seen == {"metric": "users_canceled", "params": {"period_start": "2024-11-01", "period_end": "2024-11-30"}}
    assert "not lists" in out[0] and "87" in out[1]
    assert "Period: 2024-11-01 to 2024-11-30 (last full month)" in out[1]


def test_unexpected_exception_becomes_failure_reply(logs):
    def boom(q, p):
        raise RuntimeError("llm down")
    out = []
    orchestrator.handle("q", out.append, None, boom)
    assert out == ["I couldn't get a reliable answer to that."]
    assert "llm down" in logs()[0]["error"]


# ---- table checks --------------------------------------------------------

REV = "revenue_by_plan"


def table(**cols):
    return ReasoningResult(True, pd.DataFrame(cols), SQL)


def test_valid_revenue_by_plan_table_passes():
    v = checks.check(REV, table(plan=["basic", "premium"], revenue_usd=[1200.5, 3400.0]))
    assert v.passed and list(v.table.columns) == ["plan", "revenue_usd"]


def test_valid_month_table_passes():
    v = checks.check("trials_started", table(month=["2026-01", "2026-02"], trials=[10, 12]))
    assert v.passed


@pytest.mark.parametrize("extra", ["user_id", "subscription_id", "trial_id", "payment_id", "User_ID"])
def test_table_with_id_column_rejected(extra):
    v = checks.check(REV, table(**{extra: [1, 2], "plan": ["a", "b"], "revenue_usd": [1.0, 2.0]}))
    assert v.reason == "id_column"


def test_table_individual_rows_rejected():
    n = 30
    v = checks.check(REV, table(plan=[f"p{i}" for i in range(n)], revenue_usd=[1.0] * n))
    assert v.reason == "too_many_rows"


def test_table_unknown_text_column_rejected():
    assert checks.check(REV, table(plan=["a"], email=["x@y.z"], revenue_usd=[1.0])).reason == "unexpected_columns"


def test_table_without_group_column_rejected():
    assert checks.check(REV, table(revenue_usd=[1.0, 2.0])).reason == "unexpected_columns"


def test_table_value_out_of_range_rejected():
    assert checks.check(REV, table(plan=["a", "b"], revenue_usd=[5.0, -1.0])).reason == "out_of_range"


def test_table_duplicate_groups_and_empty_and_nan():
    assert checks.check(REV, table(plan=["a", "a"], revenue_usd=[1.0, 2.0])).reason == "duplicate_groups"
    assert checks.check(REV, table(plan=[], revenue_usd=[])).reason == "empty_result"
    assert checks.check(REV, table(plan=["a"], revenue_usd=[float("nan")])).reason == "not_a_number"


def test_table_needs_read_only_sql():
    r = ReasoningResult(True, pd.DataFrame({"plan": ["a"], "revenue_usd": [1.0]}), 'execute_sql_query("DELETE FROM payments")')
    assert checks.check(REV, r).reason == "non_select_sql"


def test_dataframe_for_number_metric_and_scalar_for_table_metric_rejected():
    assert checks.check("trial_conversion_rate", table(user_id=[1], x=[2])).reason == "row_level_output"
    assert checks.check(REV, ReasoningResult(True, 100.0, SQL)).reason == "not_a_table"


# ---- reply ---------------------------------------------------------------

def test_reply_formats_table_as_short_list():
    df = pd.DataFrame({"plan": ["basic", "premium"], "revenue_usd": [1200.5, 3400.0]})
    text = reply.format_answer(REV, table=df, window=("2024-01-02", "2024-12-31"))
    assert "• basic: $1,200.50" in text and "• premium: $3,400.00" in text
    assert "Data as of 2024-12-31" in text


def test_reply_formats_month_table_and_numbers():
    df = pd.DataFrame({"month": pd.to_datetime(["2026-01-01", "2026-02-01"]), "trials": [10, 1200]})
    text = reply.format_answer("trials_started", table=df)
    assert "• 2026-01: 10" in text and "• 2026-02: 1,200" in text
    assert "41.3%" in reply.format_answer("trial_conversion_rate", 41.26)


# ---- slack filters -------------------------------------------------------

def test_message_filter():
    dm = {"channel_type": "im", "text": "hi"}
    assert should_handle_message(dm, False)
    assert not should_handle_message({"channel_type": "channel", "text": "hi"}, False)
    assert should_handle_message({"channel_type": "channel", "text": "the first"}, True)
    assert not should_handle_message({**dm, "bot_id": "B1"}, False)
    assert not should_handle_message({**dm, "subtype": "message_changed"}, False)
    assert not should_handle_message({"channel_type": "im", "text": "<@U1> hi"}, True)
