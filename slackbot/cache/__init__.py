"""Step 2: Check cache.

Stores passing answers keyed by metric + parameters + resolved period dates
(not by question text), so the same question always gets the same number.
Also decides the verified/new marker by comparing an answer with
tests/expected_answers.yaml.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

from slackbot.catalog import get_metric

CACHE_DIR = Path("cache")
EXPECTED_PATH = Path(__file__).resolve().parents[2] / "tests" / "expected_answers.yaml"


@dataclass(frozen=True)
class Entry:
    """A stored answer: a number or a small grouped table (labels as plain strings)."""

    value: Optional[float] = None
    table: Optional[pd.DataFrame] = None

    @staticmethod
    def new(value: Optional[float], table: Optional[pd.DataFrame]) -> "Entry":
        """Build an entry from a passing check, turning date labels into 'YYYY-MM' text."""
        if table is not None:
            table = table.copy()
            for col in table.columns:
                if pd.api.types.is_datetime64_any_dtype(table[col]):
                    table[col] = table[col].dt.strftime("%Y-%m")
                elif table[col].dtype == object and len(table) and table[col].map(lambda x: hasattr(x, "strftime")).all():
                    table[col] = table[col].map(lambda x: x.strftime("%Y-%m"))  # date objects from SQL
            table = table.reset_index(drop=True)
        return Entry(value, table)


def _breakdown(metric_id: str, parameters: dict) -> Optional[str]:
    """The breakdown that shapes the answer. A table metric's only breakdown is implied."""
    metric = get_metric(metric_id)
    if metric.result_kind == "table" and len(metric.allowed_breakdowns) == 1:
        return metric.allowed_breakdowns[0]
    return parameters.get("breakdown")


def period_id(period_key: tuple[Optional[str], Optional[str]], filtered: bool) -> str:
    """'all_time' for an unfiltered period, else 'START..END'."""
    return "all_time" if not filtered else f"{period_key[0]}..{period_key[1]}"


def make_key(metric_id: str, parameters: dict, period_key: tuple[Optional[str], Optional[str]]) -> str:
    """Canonical key text: metric id + validated breakdown + resolved period dates."""
    return json.dumps(
        {"metric": metric_id, "breakdown": _breakdown(metric_id, parameters), "period": list(period_key)},
        sort_keys=True,
    )


def _path(key: str, cache_dir: Optional[Path]) -> Path:
    return (cache_dir or CACHE_DIR) / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"


def get(key: str, cache_dir: Optional[Path] = None) -> Optional[Entry]:
    """Return the stored answer for a key, or None (a damaged file counts as a miss)."""
    try:
        data = json.loads(_path(key, cache_dir).read_text(encoding="utf-8"))
        if data["key"] != key:
            return None
        table = pd.DataFrame(data["table"]["data"], columns=data["table"]["columns"]) if data.get("table") else None
        return Entry(data.get("value"), table)
    except (OSError, ValueError, KeyError):
        return None


def put(key: str, entry: Entry, cache_dir: Optional[Path] = None) -> None:
    """Store an answer that has already passed the checks (written atomically)."""
    path = _path(key, cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = json.loads(entry.table.to_json(orient="split", index=False, double_precision=15)) if entry.table is not None else None
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"key": key, "value": entry.value, "table": table}), encoding="utf-8")
    os.replace(tmp, path)


def clear(cache_dir: Optional[Path] = None) -> int:
    """Delete every cached answer (run when the data is refreshed). Returns how many."""
    folder = cache_dir or CACHE_DIR
    files = list(folder.glob("*.json")) if folder.exists() else []
    for f in files:
        f.unlink()
    return len(files)


def _load_expected(path: Path) -> list[dict]:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")).get("answers") or []
    except (OSError, AttributeError, yaml.YAMLError):
        return []


def _norm(label: object) -> str:
    return str(label).strip().lower()


def is_verified(
    metric_id: str,
    parameters: dict,
    period: str,
    entry: Entry,
    expected_path: Optional[Path] = None,
) -> bool:
    """True only if the answer matches tests/expected_answers.yaml within tolerance."""
    breakdown = _breakdown(metric_id, parameters)
    for exp in _load_expected(expected_path or EXPECTED_PATH):
        if exp.get("metric") != metric_id or str(exp.get("period")) != period:
            continue
        if exp.get("breakdown") not in (None, breakdown):
            continue
        tol = float(exp.get("tolerance", 0))
        if exp.get("value") is not None and entry.value is not None:
            return abs(entry.value - float(exp["value"])) <= tol
        if exp.get("groups") and entry.table is not None:
            return _table_matches(entry.table, exp["groups"], tol, metric_id)
    return False


def _table_matches(df: pd.DataFrame, groups: dict, tol: float, metric_id: str) -> bool:
    allowed = {c.lower() for c in get_metric(metric_id).group_columns}
    labels = [c for c in df.columns if _norm(c) in allowed]
    values = [c for c in df.columns if c not in labels]
    if len(labels) != 1 or len(values) != 1:
        return False
    actual = {_norm(k): float(v) for k, v in zip(df[labels[0]], df[values[0]])}
    expected = {_norm(k): float(v) for k, v in groups.items()}
    return actual.keys() == expected.keys() and all(abs(actual[k] - expected[k]) <= tol for k in expected)
