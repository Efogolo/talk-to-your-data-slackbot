"""Step 4: PandasAI.

The only place PandasAI is called. Builds the question + catalog definition,
runs it against the chosen datasets, and returns the value and generated code.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from typing import Any, Optional

from slackbot.catalog import dataset_names
from slackbot.router import Route

ORG = "course"
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")


@dataclass(frozen=True)
class ReasoningResult:
    """Structured outcome of one PandasAI call. Never raises."""

    ok: bool
    value: Any = None
    generated_code: Optional[str] = None
    error: Optional[str] = None


def build_prompt(route: Route, parameters: Optional[dict] = None) -> str:
    """Catalog definition, output instruction, and explicit period dates (if any).

    `parameters` may hold period_start / period_end as ISO dates, already resolved
    by code. The user's own words about the period never reach PandasAI.
    """
    parts = [route.definition, route.output_instruction, "Return aggregates only: no ID columns and no individual rows."]
    start, end = (parameters or {}).get("period_start"), (parameters or {}).get("period_end")
    if start and end:
        for table, column in route.date_columns:
            parts.append(
                f"Only include rows where the date part of {table}.{column} "
                f"is between {start} and {end} (inclusive)."
            )
    return " ".join(p for p in parts if p)


SECRET_ENV_VARS = ("DB_PASS", "OPENAI_API_KEY", "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN")


def scrub(text: str) -> str:
    """Replace any secret value from the environment with ***."""
    for var in SECRET_ENV_VARS:
        secret = os.environ.get(var)
        if secret:
            text = text.replace(secret, "***")
    return text


def _create_dataset(name: str):
    """Create the PandasAI Postgres schema for one table from the DB_* env vars."""
    import pandasai as pai

    return pai.create(
        path=f"{ORG}/{name}",
        source={
            "type": "postgres",
            "connection": {
                "host": os.environ["DB_HOST"],
                "port": int(os.environ.get("DB_PORT", "5432")),
                "database": os.environ["DB_NAME"],
                "user": os.environ["DB_USER"],
                "password": os.environ["DB_PASS"],
            },
            "table": name,
        },
    )


def rebuild_schemas(names: tuple[str, ...] | None = None) -> None:
    """Delete datasets/course/ and recreate it from the current DB_* env vars.

    Run at startup so the stored connection always matches .env.
    """
    import pandasai as pai

    shutil.rmtree(pai.config.get().file_manager.abs_path(ORG), ignore_errors=True)
    try:
        for name in names or dataset_names():
            _create_dataset(name)
    except Exception as exc:
        raise RuntimeError(scrub(f"Could not rebuild dataset schemas: {type(exc).__name__}: {exc}")) from None


def _load_datasets(names: tuple[str, ...]) -> list:
    """Load each dataset, creating the PandasAI schema only if it is missing."""
    import pandasai as pai
    from pandasai.exceptions import DatasetNotFound

    frames = []
    for name in names:
        try:
            frames.append(pai.load(f"{ORG}/{name}"))
        except DatasetNotFound:
            frames.append(_create_dataset(name))
    return frames


def run(route: Route, parameters: Optional[dict] = None) -> ReasoningResult:
    """Ask PandasAI the routed question with a fresh Agent; return a structured result."""
    agent = None
    try:
        import pandasai as pai
        from pandasai import Agent
        from pandasai_litellm.litellm import LiteLLM

        pai.config.set({"llm": LiteLLM(model=MODEL, temperature=0)})
        agent = Agent(_load_datasets(route.datasets))
        response = agent.chat(build_prompt(route, parameters))
        code = getattr(agent, "last_code_executed", None)
        if getattr(response, "type", None) == "error":
            return ReasoningResult(False, generated_code=code, error=scrub(str(response.value)))
        return ReasoningResult(True, value=response.value, generated_code=code)
    except Exception as exc:  # PandasAI raises on some valid outcomes too
        code = getattr(agent, "last_code_executed", None) if agent else None
        return ReasoningResult(False, generated_code=code, error=scrub(f"{type(exc).__name__}: {exc}"))
