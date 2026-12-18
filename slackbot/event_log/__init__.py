"""Log (shared).

Records every step per question: matched metric, generated SQL, check results,
failures and feedback. Reviewed on the back end; failures become new tests.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

LOG_DIR = Path("logs")


def log_question(
    question: str,
    metric: Optional[str],
    generated_code: Optional[str],
    outcome: str,
    error: Optional[str] = None,
    log_dir: Path = LOG_DIR,
) -> None:
    """Append one JSON line for a question under logs/."""
    log_dir.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "question": question,
        "metric": metric,
        "generated_code": generated_code,
        "outcome": outcome,
        "error": error,
    }
    with open(log_dir / "questions.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
