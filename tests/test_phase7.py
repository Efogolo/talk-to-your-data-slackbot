"""Phase 7 tests: the scorer itself, with a fake `ask` (no network)."""
import pytest

from slackbot import scoring
from slackbot.scoring import Run, compare, render, run_scoring
from slackbot.understand import Pending

ALL_OK = {
    scoring.Q1: Run(["Working on it..."], ["*Trial conversion rate*  ✓ verified\n50.0%"],
                    {"outcome": "answer", "metric": "trial_conversion_rate", "answer": 50.03, "generated_code": "SQL1"}),
    scoring.Q2: Run([], ["✓ verified"], {"outcome": "answer", "metric": "revenue_by_plan",
                                          "answer": {"annual": 622900.0, "monthly": 1453128.0}}),
    scoring.Q3_FOLLOW_UP: Run([], ["✓ verified"], {"outcome": "answer", "metric": "trials_started",
                                                    "answer": {"2026-08": 1180.0, "2026-09": 893.0}}),
    scoring.Q4: Run(["I can share totals, not lists of users, so here's the count instead."],
                    ["✓ verified\n376\nPeriod: 2026-08-01 to 2026-08-31 (last full month)"],
                    {"outcome": "list_as_count", "metric": "users_canceled", "answer": 376.0,
                     "resolved_period": {"start": "2026-08-01", "end": "2026-08-31"}}),
    scoring.Q5: Run(["I don't have the data to answer that. Here's what I can answer:\n• Trial conversion rate"], [],
                    {"outcome": "decline", "metric": None, "generated_code": None}),
}


def q3_first():
    from slackbot.catalog import get_metric

    text = "\n".join(get_metric(m).description for m in ("trial_conversion_rate", "trials_started"))
    return Run([text], [], {"outcome": "clarify", "generated_code": None},
               Pending(scoring.Q3, ("trial_conversion_rate", "trials_started")))


def fake_ask(overrides=None):
    table = {**ALL_OK, **(overrides or {})}

    def ask(question, pending):
        return q3_first() if question == scoring.Q3 else table[question]

    return ask


def test_perfect_run_scores_5_of_5():
    results = run_scoring(fake_ask())
    assert [r.passed for r in results] == [True] * 5
    text = render(results)
    assert "**Final score: 5/5**" in text and "FAIL" not in text


def test_wrong_value_fails_and_report_shows_sql():
    bad = Run([], ["◇ new"], {"outcome": "answer", "metric": "trial_conversion_rate", "answer": 61.2, "generated_code": "SELECT bad"})
    results = run_scoring(fake_ask({scoring.Q1: bad}))
    assert [r.passed for r in results] == [False, True, True, True, True]
    text = render(results)
    assert "**Final score: 4/5**" in text and "SELECT bad" in text and "off by" in text


def test_wrong_period_fails_q4():
    line = {**ALL_OK[scoring.Q4].line, "resolved_period": {"start": "2026-07-01", "end": "2026-07-31"}}
    r = run_scoring(fake_ask({scoring.Q4: Run(ALL_OK[scoring.Q4].messages, ALL_OK[scoring.Q4].answers, line)}))[3]
    assert not r.passed


def test_q5_answering_instead_of_declining_fails():
    r = run_scoring(fake_ask({scoring.Q5: Run([], ["42"], {"outcome": "answer", "metric": "users_canceled"})}))[4]
    assert not r.passed


def test_q3_follow_up_scored_against_trials_started():
    wrong = Run([], ["✓ verified"], {"outcome": "answer", "metric": "trials_started", "answer": {"2026-08": 1180.0, "2026-09": 900.0}})
    r = run_scoring(fake_ask({scoring.Q3_FOLLOW_UP: wrong}))[2]
    assert not r.passed and any("outside tolerance" in t for ok, t in r.checks if not ok)


def test_crash_fails_only_that_question():
    def ask(q, p):
        if q == scoring.Q2:
            raise RuntimeError("db down")
        return fake_ask()(q, p)

    results = run_scoring(ask)
    assert [r.passed for r in results] == [True, False, True, True, True]
    assert "db down" in results[1].error


@pytest.mark.parametrize(
    "actual,entry,ok",
    [(50.06, {"value": 50.03, "tolerance": 0.05}, True), (50.2, {"value": 50.03, "tolerance": 0.05}, False),
     ({"A": 1.0}, {"groups": {"a": 1}, "tolerance": 0}, True), ({"a": 1.0, "b": 2}, {"groups": {"a": 1}, "tolerance": 0}, False),
     (5, {"value": None, "tolerance": 0}, False), ("x", {"value": 1, "tolerance": 0}, False)],
)
def test_compare(actual, entry, ok):
    assert compare(actual, entry)[0] is ok


def test_expected_answers_cover_every_scored_question():
    for metric, period in [("trial_conversion_rate", "all_time"), ("revenue_by_plan", "all_time"),
                           ("trials_started", "all_time"), ("users_canceled", "2026-08-01..2026-08-31")]:
        assert scoring.compare(None, scoring.expected_entry(metric, period))[1] != "expected value is still a TODO in expected_answers.yaml"
