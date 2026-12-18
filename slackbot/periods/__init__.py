"""Periods (shared).

Turns the matcher's structured period into explicit start/end dates, anchored to
the metric's data window (its latest date), never to today's date. Pure code.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

KINDS = ("all_time", "last_full_month", "last_n_days", "month", "date_range")
MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
MAX_DAYS = 3660


class PeriodError(ValueError):
    """The period could not be understood."""


class WindowUnavailable(PeriodError):
    """The data window is unknown, so a relative period cannot be anchored."""


class OutsideWindow(PeriodError):
    """The period does not overlap the data at all."""

    def __init__(self, requested: tuple[date, date], window: tuple[date, date]):
        self.requested, self.window = requested, window
        super().__init__(f"{requested[0]} to {requested[1]} is outside {window[0]} to {window[1]}")


@dataclass(frozen=True)
class Resolved:
    """A period as explicit dates. `filtered` is False for all_time (no date filter)."""

    start: Optional[date]
    end: Optional[date]
    label: str
    filtered: bool
    note: Optional[str] = None

    @property
    def text(self) -> str:
        """Plain-language dates, e.g. '2026-08-01 to 2026-08-31 (last full month)'."""
        return f"{self.start} to {self.end} ({self.label})"

    def key(self) -> tuple[Optional[str], Optional[str]]:
        """Stable (start, end) ISO pair for the cache key."""
        return (self.start.isoformat() if self.start else None, self.end.isoformat() if self.end else None)


def _iso(value: object, field: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise PeriodError(f"bad {field}: {value!r}") from None


def normalize(raw: Optional[dict]) -> dict:
    """Validate the matcher's period and keep only the fields its kind uses."""
    raw = raw or {}
    kind = raw.get("kind") or "all_time"
    if kind not in KINDS:
        raise PeriodError(f"unknown period kind: {kind!r}")
    if kind == "last_n_days":
        n = raw.get("n")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_DAYS:
            raise PeriodError(f"bad n: {n!r}")
        return {"kind": kind, "n": n}
    if kind == "month":
        if not MONTH_RE.match(str(raw.get("month"))):
            raise PeriodError(f"bad month: {raw.get('month')!r}")
        return {"kind": kind, "month": raw["month"]}
    if kind == "date_range":
        start, end = _iso(raw.get("start"), "start"), _iso(raw.get("end"), "end")
        if start > end:
            raise PeriodError("start is after end")
        return {"kind": kind, "start": start.isoformat(), "end": end.isoformat()}
    return {"kind": kind}


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _requested(spec: dict, latest: date) -> tuple[date, date, str]:
    kind = spec["kind"]
    if kind == "last_full_month":
        first, last = _month_bounds(latest.year, latest.month)
        if latest != last:  # the latest month is still in progress
            prev = first - timedelta(days=1)
            first, last = _month_bounds(prev.year, prev.month)
        return first, last, "last full month"
    if kind == "last_n_days":
        return latest - timedelta(days=spec["n"] - 1), latest, f"last {spec['n']} days"
    if kind == "month":
        y, m = map(int, spec["month"].split("-"))
        return (*_month_bounds(y, m), spec["month"])
    return date.fromisoformat(spec["start"]), date.fromisoformat(spec["end"]), "date range"


def resolve(spec: dict, window: Optional[tuple[str, str]]) -> Resolved:
    """Resolve a normalized period against the data window (ISO min, max).

    Raises OutsideWindow when there is no overlap, WindowUnavailable when a
    non-all_time period has no window. A partial overlap is clamped, with a note.
    """
    if spec["kind"] == "all_time":
        if not window:
            return Resolved(None, None, "all data", False)
        return Resolved(date.fromisoformat(window[0]), date.fromisoformat(window[1]), "all data", False)
    if not window:
        raise WindowUnavailable("data window unknown")
    wmin, wmax = date.fromisoformat(window[0]), date.fromisoformat(window[1])
    req_start, req_end, label = _requested(spec, wmax)
    start, end = max(req_start, wmin), min(req_end, wmax)
    if start > end:
        raise OutsideWindow((req_start, req_end), (wmin, wmax))
    note = None
    if (start, end) != (req_start, req_end):
        note = (
            f"The data only covers {wmin} to {wmax}, so this is {start} to {end}, "
            f"not the full {req_start} to {req_end}."
        )
    return Resolved(start, end, label, True, note)
