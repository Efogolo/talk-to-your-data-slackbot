# Development rules

Read `PROJECT_CONTEXT.md` first. It defines what this bot does, the six-step flow and what's out of scope.

## How to work

- Build one subsystem at a time, in the order of the flow, and get it working before starting the next. Plan first, then code.
- Each step lives in its own package under `slackbot/` (see the docstring in each `__init__.py`). Keep responsibilities there. Don't put logic for one step inside another.
- `slackbot/orchestrator.py` runs the steps in order. `slackbot/main.py` only starts the app.
- Ask before adding a dependency. Use Poetry (`poetry add`), never pip.
- Python 3.10 or 3.11 only (pandasai-sql doesn't support 3.12).
- Keep functions small, use type hints, and write a short docstring for each public function.
- Add or update a test in `tests/` when you build a step.

## Rules that protect reliability

- **Definitions come from `slackbot/catalog/metrics.yaml`.** Never hard-code a metric definition anywhere else.
- **The LLM only matches questions to metrics.** Tables, definitions and valid ranges are looked up from the catalog in code.
- **PandasAI is only called from `slackbot/reasoning/`.** Start a fresh PandasAI context for every question, so one question's code doesn't leak into the next prompt.
- **Wrap every PandasAI call in error handling.** PandasAI raises on some valid outcomes (e.g. an honest "data not available" answer). A failure becomes the standard failure reply, never a stack trace in Slack.
- **Nothing reaches Slack without passing `slackbot/checks/`.** The only exceptions are the step 1 early replies.
- **Aggregates only.** Never send user IDs, lists of users or individual rows to Slack.
- **Read-only database.** Never write SQL that modifies data.
- **Log every step** through `slackbot/event_log/`: question, matched metric, generated code, check results, outcome, feedback.

## Secrets

- Credentials come from `.env` only. Never hard-code them or print them in logs.
- Never put real keys in `.env.example`.
- `datasets/` (PandasAI's local schemas) contains the database password and is gitignored. Don't force-add it.

## Testing

- `tests/test_questions.md` holds five questions with SQL-verified answers and expected behaviour. The finished bot is scored against them.
- When a step changes, re-run the test questions it affects.
