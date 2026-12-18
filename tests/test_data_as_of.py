"""Global data-as-of: future scheduled dates must not anchor relative periods."""
from datetime import date

from slackbot import catalog, data_window, periods

RANGES = {  # (table, column) -> (min, max)
    ("payments", "payment_date"): (date(2024, 1, 3), date(2026, 8, 20)),
    ("trials", "started_at"): (date(2024, 2, 1), date(2026, 8, 18)),
    ("subscriptions", "end_date"): (date(2024, 3, 1), date(2026, 12, 31)),  # runs past the snapshot
}


def fake(monkeypatch, ranges=RANGES):
    monkeypatch.setattr(data_window, "_query_range", lambda t, c: ranges[(t, c)])


def test_catalog_defines_global_as_of_columns():
    assert catalog.data_as_of_columns() == {"payments": "payment_date", "trials": "started_at"}


def test_as_of_is_latest_of_payments_and_trials(monkeypatch):
    fake(monkeypatch)
    assert data_window.get_data_as_of() == date(2026, 8, 20)


def test_end_date_past_snapshot_is_capped(monkeypatch):
    fake(monkeypatch)
    assert data_window.get_window("users_canceled") == ("2024-03-01", "2026-08-20")


def test_last_month_is_last_full_month_before_snapshot_not_future(monkeypatch):
    fake(monkeypatch)
    p = periods.resolve(periods.normalize({"kind": "last_full_month"}), data_window.get_window("users_canceled"))
    assert (p.start, p.end) == (date(2026, 7, 1), date(2026, 7, 31))  # not 2026-10 or 2026-11


def test_last_n_days_anchored_on_snapshot(monkeypatch):
    fake(monkeypatch)
    p = periods.resolve(periods.normalize({"kind": "last_n_days", "n": 7}), data_window.get_window("users_canceled"))
    assert (p.start, p.end) == (date(2026, 8, 14), date(2026, 8, 20))


def test_future_month_is_outside_window(monkeypatch):
    fake(monkeypatch)
    spec = periods.normalize({"kind": "month", "month": "2026-10"})
    try:
        periods.resolve(spec, data_window.get_window("users_canceled"))
        raise AssertionError("expected OutsideWindow")
    except periods.OutsideWindow as exc:
        assert exc.window == (date(2024, 3, 1), date(2026, 8, 20))


def test_metric_own_max_wins_when_earlier_than_snapshot(monkeypatch):
    fake(monkeypatch, {**RANGES, ("trials", "started_at"): (date(2024, 2, 1), date(2026, 6, 30))})
    assert data_window.get_window("trials_started") == ("2024-02-01", "2026-06-30")
    assert data_window.get_window("revenue_by_plan")[1] == "2026-08-20"


def test_window_unknown_if_as_of_unavailable(monkeypatch):
    def boom(t, c):
        if t == "trials":
            raise RuntimeError("db down")
        return RANGES[(t, c)]

    monkeypatch.setattr(data_window, "_query_range", boom)
    assert data_window.get_window("users_canceled") is None
