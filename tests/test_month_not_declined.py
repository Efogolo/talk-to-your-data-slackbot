"""A named month (even in 2026) is never a reason to decline; code decides period validity."""
import pytest

from slackbot import orchestrator, reasoning
from slackbot.catalog import all_metrics
from slackbot.understand import _system_prompt, understand

ALL = {"kind": "all_time", "n": None, "month": None, "start": None, "end": None}


def matcher(action, month):
    period = {**ALL, "kind": "month", "month": month}
    return lambda q, p: {"action": action, "candidates": [], "period": period, "breakdown": None}


def test_prompt_says_never_decline_for_a_period():
    prompt = _system_prompt(all_metrics())
    assert "ONLY when the question needs data that does not exist" in prompt
    assert "Never choose 'decline' because of a date or period" in prompt
    assert "September 2026" in prompt and "August 2026" in prompt


@pytest.mark.parametrize("action,month", [
    ("trials_started", "2026-09"),
    ("trial_conversion_rate", "2026-08"),
    ("users_canceled", "2026-08"),
    ("revenue_by_plan", "2026-06"),
])
def test_2026_month_matches_metric_with_period(action, month):
    u = understand("question", None, matcher(action, month))
    assert u.action == "metric" and u.metric_id == action
    assert u.parameters["period"]["month"] == month


def test_period_outside_data_is_answered_by_code_not_pandasai(monkeypatch):
    monkeypatch.setattr(reasoning, "run", lambda *a, **k: pytest.fail("PandasAI must not run"))
    out = []
    orchestrator.handle("How many trials started in 2031-01?", post=out.append,
                        matcher=matcher("trials_started", "2031-01"))
    assert out  # replied (data-window message or failure), without running PandasAI


def test_schema_restricts_month_to_yyyy_mm():
    from slackbot.understand import _response_schema
    import re
    props = _response_schema(["trials_started"])["schema"]["properties"]["period"]["properties"]
    pat = props["month"]["pattern"]
    assert re.fullmatch(pat, "2026-08") and not re.fullmatch(pat, "2026-08},")


def test_prompt_maps_a_whole_year_to_a_date_range():
    prompt = _system_prompt(all_metrics())
    assert "date_range" in prompt and "2025-01-01" in prompt and "2025-12-31" in prompt
