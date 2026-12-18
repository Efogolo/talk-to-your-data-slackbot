"""Log (shared).

Records every question as one JSON line under logs/: who asked, the matched
metric and parameters, generated code, check results, cache hit or miss, the
outcome and any error. Reviewed on the back end; failures become new tests.
Never logs tokens or row data. Only the orchestrator calls it.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from slackbot.redact import scrub

LOG_DIR = Path("logs")
LOG_FILE = "questions.jsonl"
OUTCOMES = ("answer", "clarify", "decline", "list_as_count", "failure")
FIELDS = (
    "question", "user_id", "thread_id", "metric", "parameters", "resolved_period",
    "generated_code", "checks", "cache", "outcome", "error",
)
log = logging.getLogger(__name__)


def _clean(value: Any) -> Any:
    """JSON-safe copy with secrets scrubbed; dataframes and other objects become a stub."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return "[omitted]"


def log_question(entry: dict, log_dir: Optional[Path] = None) -> None:
    """Append one JSON line for a question. Unknown keys are ignored; logging never raises."""
    if entry.get("outcome") not in OUTCOMES:
        raise ValueError(f"unknown outcome: {entry.get('outcome')!r}")
    line = {"ts": datetime.now(timezone.utc).isoformat(), **{f: _clean(entry.get(f)) for f in FIELDS}}
    folder = log_dir or LOG_DIR
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        log.exception("could not write the event log")
