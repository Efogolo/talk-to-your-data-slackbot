"""Phase 4 tests: cache, verified/new marker, full reply."""
import pandas as pd
import pytest

from slackbot import cache, orchestrator, reasoning, reply
from slackbot.cache import Entry
from slackbot.reasoning import ReasoningResult

SQL = 'execute_sql_query("SELECT 1")'
ALL = {"kind": "all_time", "n": None, "month": None, "start": None, "end": None}


def matcher(metric, period=None):
    return lambda q, p: {"action": metric, "candidates": [], "period": period or ALL, "breakdown": None}


@pytest.fixture
def env(monkeypatch, tmp_path):
    from slackbot import event_log

    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda mid: ("2024-01-02", "2026-08-20"))
    calls = []

    def fake(result):
        def run(route, params=None):
            calls.append((route.metric_id, params))
            return result

        monkeypatch.setattr(reasoning, "run", run)

    return calls, fake


def ask(metric="trial_conversion_rate", question="q", period=None):
    out = []
    orchestrator.handle(question, out.append, None, matcher(metric, period))
    return out


# ---- cache behaviour -----------------------------------------------------

def test_hit_skips_pandasai_and_ignores_question_text(env):
    calls, fake = env
    fake(ReasoningResult(True, 50.03, SQL))
    first = ask(question="What's our conversion rate?")
    second = ask(question="how many trials convert, overall?")
    assert len(calls) == 1  # second answer came from the cache
    assert first[-1] == second[-1]


def test_key_uses_resolved_dates_not_words(env):
    calls, fake = env
    fake(ReasoningResult(True, 40.0, SQL))
    month = {**ALL, "kind": "month", "month": "2026-07"}
    rng = {**ALL, "kind": "date_range", "start": "2026-07-01", "end": "2026-07-31"}
    ask(period=month)
    ask(period=rng)  # same resolved dates -> same key
    assert len(calls) == 1
    ask(period={**ALL, "kind": "month", "month": "2026-06"})
    ask()  # all time is a different key
    assert len(calls) == 3


def test_failed_checks_are_never_cached(env):
    calls, fake = env
    fake(ReasoningResult(True, 250.0, SQL))  # out of range
    assert ask()[-1] == "I couldn't get a reliable answer to that."
    assert cache.clear() == 0
    ask()
    assert len(calls) == 2


def test_damaged_cache_file_is_a_miss(env):
    calls, fake = env
    fake(ReasoningResult(True, 50.03, SQL))
    ask()
    for f in cache.CACHE_DIR.glob("*.json"):
        f.write_text("{not json")
    ask()
    assert len(calls) == 2


def test_clear_deletes_cached_answers(env):
    calls, fake = env
    fake(ReasoningResult(True, 50.03, SQL))
    ask()
    assert cache.clear() == 1 and cache.clear() == 0
    ask()
    assert len(calls) == 2


def test_table_round_trip_gives_identical_reply_on_miss_and_hit(env):
    calls, fake = env
    df = pd.DataFrame({"month": pd.to_datetime(["2026-01-01", "2026-02-01"]), "trials": [10, 12]})
    fake(ReasoningResult(True, df, SQL))
    a, b = ask("trials_started"), ask("trials_started")
    assert len(calls) == 1 and a[-1] == b[-1] and "• 2026-01: 10" in b[-1]


# ---- verified / new ------------------------------------------------------

def test_q1_matching_expected_is_verified_else_new(env):
    _, fake = env
    fake(ReasoningResult(True, 50.04, SQL))
    assert "✓ verified" in ask()[-1]
    cache.clear()
    fake(ReasoningResult(True, 50.2, SQL))
    out = ask()[-1]
    assert "◇ new" in out and "verified" not in out


def test_q2_table_verified_within_tolerance_and_group_set(env):
    _, fake = env
    fake(ReasoningResult(True, pd.DataFrame({"plan": ["annual", "monthly"], "revenue_usd": [622900.0, 1453128.0]}), SQL))
    out = ask("revenue_by_plan")[-1]
    assert "✓ verified" in out and "• annual: $622,900.00" in out
    cache.clear()
    fake(ReasoningResult(True, pd.DataFrame({"plan": ["annual", "monthly"], "revenue_usd": [622900.0, 1453129.0]}), SQL))
    assert "◇ new" in ask("revenue_by_plan")[-1]
    cache.clear()
    fake(ReasoningResult(True, pd.DataFrame({"plan": ["annual", "monthly", "family"], "revenue_usd": [622900.0, 1453128.0, 5.0]}), SQL))
    assert "◇ new" in ask("revenue_by_plan")[-1]


def test_wrong_value_and_other_periods_are_new(env):
    _, fake = env
    fake(ReasoningResult(True, 87, SQL))
    aug = {**ALL, "kind": "month", "month": "2026-08"}
    assert "◇ new" in ask("users_canceled", period=aug)[-1]  # 87 is not the expected 376
    fake(ReasoningResult(True, 50.03, SQL))
    june = {**ALL, "kind": "month", "month": "2026-06"}
    assert "◇ new" in ask("trial_conversion_rate", period=june)[-1]  # right number, but not the all-time period


def test_expected_answers_file_parses_with_known_values():
    entries = {(e["metric"], str(e["period"])): e for e in cache._load_expected(cache.EXPECTED_PATH)}
    assert entries[("trial_conversion_rate", "all_time")]["value"] == 50.03
    assert entries[("revenue_by_plan", "all_time")]["groups"] == {"annual": 622900.0, "monthly": 1453128.0}
    assert entries[("users_canceled", "2026-08-01..2026-08-31")]["value"] == 376


# ---- full reply ----------------------------------------------------------

def test_full_reply_layout(env):
    _, fake = env
    fake(ReasoningResult(True, 50.03, SQL))
    text = ask()[-1]
    assert text.splitlines() == [
        "*Trial conversion rate*  ✓ verified",
        "50.0%",
        "What this measures: Share of finished trials that converted to a paid subscription",
        "Period: 2024-01-02 to 2026-08-20 (all data)",
        "Data as of 2026-08-20",
    ]


def test_reply_marker_and_period_for_filtered_period(env):
    _, fake = env
    fake(ReasoningResult(True, 87, SQL))
    out = ask("users_canceled", period={**ALL, "kind": "last_full_month"})[-1]
    assert "Period: 2026-07-01 to 2026-07-31 (last full month)" in out
    assert "Users whose canceled subscription ended in the period (the data has no cancel-click date)." in out


def test_reply_format_answer_marker():
    assert "◇ new" in reply.format_answer("trial_conversion_rate", 1.0)
    assert "✓ verified" in reply.format_answer("trial_conversion_rate", 1.0, verified=True)


def test_date_object_labels_become_year_month():
    import datetime

    df = pd.DataFrame({"month": [datetime.date(2026, 8, 1), datetime.date(2026, 9, 1)], "trials": [1180, 893]})
    assert list(Entry.new(None, df).table["month"]) == ["2026-08", "2026-09"]
