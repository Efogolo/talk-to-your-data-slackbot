"""Metric catalog (shared).

Loads metrics.yaml: each metric's definition, datasets and valid range.
Used by understand (matching), router (datasets + definition) and checks (ranges).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

CATALOG_PATH = Path(__file__).parent / "metrics.yaml"


@dataclass(frozen=True)
class Metric:
    """One catalog metric, exactly as defined in metrics.yaml."""

    id: str
    description: str
    datasets: tuple[str, ...]
    definition: str
    valid_range: tuple[Optional[float], Optional[float]]
    allowed_parameters: tuple[str, ...] = ()
    date_columns: dict[str, str] = field(default_factory=dict)
    phrasings: tuple[str, ...] = ()


def _load_all(path: Path = CATALOG_PATH) -> dict[str, Metric]:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)["metrics"]
    return {
        mid: Metric(
            id=mid,
            description=m["description"].strip(),
            datasets=tuple(m["datasets"]),
            definition=" ".join(m["definition"].split()),
            valid_range=tuple(m["valid_range"]),
            allowed_parameters=tuple(m.get("allowed_parameters", ())),
            date_columns=dict(m.get("date_columns", {})),
            phrasings=tuple(m.get("phrasings", ())),
        )
        for mid, m in raw.items()
    }


def get_metric(metric_id: str, path: Path = CATALOG_PATH) -> Metric:
    """Return one metric by id; raise KeyError if it isn't in the catalog."""
    metrics = _load_all(path)
    if metric_id not in metrics:
        raise KeyError(f"Unknown metric: {metric_id}")
    return metrics[metric_id]


def dataset_names() -> tuple[str, ...]:
    """Every dataset any catalog metric needs, sorted."""
    return tuple(sorted({d for m in _load_all().values() for d in m.datasets}))
