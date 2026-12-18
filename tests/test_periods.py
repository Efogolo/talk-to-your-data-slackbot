"""Period resolution: explicit dates anchored to the data window, not today."""
import json
from datetime import date

import pytest

from slackbot import event_log, orchestrator, periods, reasoning, router
from slackbot.periods import OutsideWindow, PeriodError, WindowUnavailable, normalize, resolve
from slackbot.reasoning import ReasoningResult

WINDOW = ("2024-01-02", "2024-12-15")  # latest month is still in progress


def r(kind, **kw):
    return resolve(normalize({"kind": kind, **kw}), WINDOW)


def test_last_month_is_last_full_month_in_the_data_not_today():
    p = r("last_full_month")
    assert (p.start, p.end) == (date(2024, 11, 1), date(2024, 11, 30))


def test_last_full_month_when_data_ends_on_month_end():
    p = resolve(normalize({"kind": "last_full_month"}), ("2024-01-02", "2024-12-31"))
    assert (p.start, p.end) == (date(2024, 12, 1), date(2024, 12, 31))


def test_last_full_month_across_year_boundary():
    p = resolve(normalize({"kind": "last_full_month"}), ("2023-05-01", "2024-01-10"))
    assert (p.start, p.end) == (date(2023, 12, 1), date(2023, 12, 31))


def test_last_n_days_anchored_on_latest_date():
    p = r("last_n_days", n=30)
    assert (p.start, p.end) == (date(2024, 11, 16), date(2024, 12, 15))


def test_specific_month_and_leap_february():
    assert (r("month", month="2024-02").end) == date(2024, 2, 29)


def test_date_range_and_all_time():
    p = r("date_range", start="2024-03-05", end="2024-03-20")
    assert (p.start, p.end, p.filtered) == (date(2024, 3, 5), date(2024, 3, 20), True)
    a = r("all_time")
    assert (a.start, a.end, a.filtered) == (date(2024, 1, 2), date(2024, 12, 15), False)


def test_partial_overlap_is_clamped_with_a_note():
    p = r("month", month="2024-12")
    assert (p.start, p.end) == (date(2024, 12, 1), date(2024, 12, 15))
    assert "only covers 2024-01-02 to 2024-12-15" in p.note
    assert r("last_n_days", n=1000).start == date(2024, 1, 2)


@pytest.mark.parametrize("kind,kw", [("month", {"month": "2026-08"}), ("date_range", {"start": "2020-01-01", "end": "2020-02-01"}), ("month", {"month": "2023-12"})])
def test_period_outside_window_raises(kind, kw):
    with pytest.raises(OutsideWindow) as e:
        r(kind, **kw)
    assert e.value.window == (date(2024, 1, 2), date(2024, 12, 15))


def test_relative_period_without_window_raises():
    with pytest.raises(WindowUnavailable):
        resolve({"kind": "last_full_month"}, None)
    assert resolve({"kind": "all_time"}, None).start is None


@pytest.mark.parametrize(
    "raw",
    [{"kind": "tomorrow"}, {"kind": "last_n_days", "n": 0}, {"kind": "last_n_days", "n": "7"}, {"kind": "month", "month": "2024-13"},
     {"kind": "date_range", "start": "2024-02-01", "end": "2024-01-01"}, {"kind": "date_range", "start": "x", "end": "y"}],
)
def test_bad_periods_rejected(raw):
    with pytest.raises(PeriodError):
        normalize(raw)


def test_normalize_drops_unused_fields_and_none_means_all_time():
    assert normalize({"kind": "month", "month": "2024-03", "n": 5}) == {"kind": "month", "month": "2024-03"}
    assert normalize(None) == {"kind": "all_time"}


def test_key_is_resolved_dates():
    assert r("last_full_month").key() == ("2024-11-01", "2024-11-30")


def test_prompt_has_explicit_dates_and_no_user_words():
    prompt = reasoning.build_prompt(
        router.route("trials_started"), {"period_start": "2026-08-01", "period_end": "2026-08-31"}
    )
    assert "trials.started_at is between 2026-08-01 and 2026-08-31 (inclusive)" in prompt
    assert "last month" not in prompt
    assert "between" not in reasoning.build_prompt(router.route("trials_started"), {})


def test_users_canceled_definition_no_longer_defines_last_month():
    assert "Last month" not in router.route("users_canceled").definition


def test_orchestrator_outside_window_skips_pandasai(monkeypatch, tmp_path):
    real = event_log.log_question
    monkeypatch.setattr(event_log, "log_question", lambda q, m, c, o, e=None: real(q, m, c, o, e, log_dir=tmp_path))
    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda mid: ("2024-01-02", "2024-12-15"))
    monkeypatch.setattr(reasoning, "run", lambda *a: pytest.fail("PandasAI must not run"))
    spec = {"kind": "month", "n": None, "month": "2026-08", "start": None, "end": None}
    out = []
    orchestrator.handle("trials in Aug 2026?", out.append, None,
                        lambda q, p: {"action": "trials_started", "candidates": [], "period": spec, "breakdown": None})
    assert "only covers 2024-01-02 to 2024-12-15" in out[-1] and "2026-08-01 to 2026-08-31" in out[-1]
    assert json.loads((tmp_path / "questions.jsonl").read_text())["error"] == "period_outside_data_window"


def test_orchestrator_passes_explicit_dates_and_states_them(monkeypatch, tmp_path):
    real = event_log.log_question
    monkeypatch.setattr(event_log, "log_question", lambda q, m, c, o, e=None: real(q, m, c, o, e, log_dir=tmp_path))
    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda mid: ("2024-01-02", "2024-12-15"))
    seen = {}
    monkeypatch.setattr(reasoning, "run", lambda rt, p=None: seen.update(p=p) or ReasoningResult(True, 55.5, 'execute_sql_query("SELECT 1")'))
    spec = {"kind": "month", "n": None, "month": "2024-12", "start": None, "end": None}
    out = []
    orchestrator.handle("q", out.append, None,
                        lambda q, p: {"action": "trial_conversion_rate", "candidates": [], "period": spec, "breakdown": None})
    assert seen["p"] == {"period_start": "2024-12-01", "period_end": "2024-12-15"}
    assert "Period: 2024-12-01 to 2024-12-15 (2024-12)" in out[-1] and "only covers" in out[-1]
