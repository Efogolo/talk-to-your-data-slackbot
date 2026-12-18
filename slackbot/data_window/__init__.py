"""Data window (shared).

Deterministic "data as of" and time period for a metric: min/max of the
catalog's date columns, queried directly (a read-only SELECT), never by PandasAI.
"""
from __future__ import annotations

import os
import re
from datetime import date
from typing import Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from slackbot.catalog import get_metric

IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _query_range(table: str, column: str) -> tuple[Optional[date], Optional[date]]:
    """SELECT min/max of one date column. Identifiers come from the catalog, not users."""
    if not (IDENT.match(table) and IDENT.match(column)):
        raise ValueError("bad identifier in catalog")
    url = URL.create(
        "postgresql+psycopg2",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASS"],
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        database=os.environ["DB_NAME"],
    )
    engine = create_engine(url, connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as conn:
            row = conn.execute(text(f'SELECT MIN("{column}"), MAX("{column}") FROM "{table}"')).one()
    finally:
        engine.dispose()
    return _as_date(row[0]), _as_date(row[1])


def _as_date(value: object) -> Optional[date]:
    return value.date() if hasattr(value, "date") else value  # type: ignore[return-value]


def get_window(metric_id: str) -> Optional[tuple[str, str]]:
    """Return (first_date, data_as_of) as ISO strings, or None if it can't be determined."""
    try:
        ranges = [_query_range(t, c) for t, c in get_metric(metric_id).date_columns.items()]
        starts = [r[0] for r in ranges if r[0]]
        ends = [r[1] for r in ranges if r[1]]
        return (min(starts).isoformat(), max(ends).isoformat()) if starts and ends else None
    except Exception:
        return None
