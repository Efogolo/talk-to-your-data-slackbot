"""Step 3: Route.

Looks up the datasets and definition for the matched metric from the catalog.
Plain code, no LLM: the LLM never picks tables directly.
"""
from __future__ import annotations

from dataclasses import dataclass

from slackbot.catalog import get_metric


@dataclass(frozen=True)
class Route:
    """The datasets and definition needed to answer one metric."""

    metric_id: str
    datasets: tuple[str, ...]
    definition: str
    output_instruction: str = ""
    result_kind: str = "number"
    date_columns: tuple[tuple[str, str], ...] = ()


def route(metric_id: str) -> Route:
    """Look up datasets and definition for a metric id (KeyError if unknown)."""
    m = get_metric(metric_id)
    return Route(
        metric_id=m.id,
        datasets=m.datasets,
        definition=m.definition,
        output_instruction=m.output_instruction,
        result_kind=m.result_kind,
        date_columns=tuple(m.date_columns.items()),
    )
