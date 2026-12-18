# Build plan

Approved plan for building the Slackbot. Build one phase at a time, get it working and tested, then stop for review before starting the next.

Status: [ ] = not started, [x] = done.

## Ground rules

- No new dependencies without asking. Poetry already has slack-bolt, python-dotenv, pyyaml, pandasai, pandasai-litellm and pandasai-sql.
- Each phase gets a test under `tests/` and stays inside its package.
- `slackbot/orchestrator.py` is the only place that calls the steps in order. `slackbot/main.py` only loads config and starts Slack.
- In `main`, call `load_dotenv(override=True)` before constructing the Slack app or a database connection, so `.env` wins over variables already exported in the shell. Read `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `OPENAI_API_KEY` and `DB_*` from the environment only. Never log their values.

Thin slice first:

```
Slack mention -> orchestrator -> router -> reasoning -> reply -> same thread
```

Later phases add steps around that path: checks before posting, understand before routing, cache between understand and route, then full logging and feedback.

## [x] Phase 1: Thin slice

A mention in a channel runs one hardcoded metric (`trial_conversion_rate`) and posts the number in that thread. The question text is ignored. Direct messages, clarifying questions and "Working on it..." wait until Phase 3.

- **Catalog** (`slackbot/catalog/`): load `metrics.yaml` and return one metric by id. The definition used later is the YAML definition, never a copy in Python. Add to `metrics.yaml`: an `allowed_parameters` list per metric (`period` on all four; `breakdown: plan` only on `revenue_by_plan`), and the date column per dataset (`trials.started_at`, `payments.payment_date`, `subscriptions.end_date`).
- **Router** (`slackbot/router/`): given a metric id, return its datasets and definition. No LLM.
- **Reasoning** (`slackbot/reasoning/`): the only PandasAI caller. Build a new Agent for every call (no reused conversation). Use `pai.load` for each dataset and call `pai.create` only when the dataset path doesn't exist yet (`pai.create` fails on an existing path). Connect to the course Postgres with the env credentials and a LiteLLM OpenAI model. The prompt is the catalog definition plus "return the conversion rate as a percentage." Catch every exception, including PandasAI rejecting an honest failure, and return a structured failure instead of a traceback. Also return `last_code_executed`. Never commit `datasets/` (it contains the DB password).
- **Reply** (`slackbot/reply/`): turn a passing number into one Slack message stating the percentage. Failure text: "I couldn't get a reliable answer to that."
- **Slack** (`slackbot/slack_app/`): Socket Mode. On `app_mention`, ack immediately, strip the bot mention, call the orchestrator, and `chat_postMessage` in the thread (`thread_ts`, or the message `ts`).
- **Orchestrator**: route `trial_conversion_rate`, call reasoning, pass the result to reply, return the text.
- **Minimal logging** (`slackbot/event_log/`): one JSON line per question under `logs/` with `question`, `metric`, `generated_code`, `outcome`. Called from the orchestrator.

Tests: catalog load, router lookup, orchestrator with reasoning mocked. Manual check: mention the bot, confirm a number lands in the thread, and that a PandasAI error produces the failure line, not a traceback.

## [x] Phase 2: Checks

`slackbot/checks/` runs before any reasoning result is posted. Reject an error payload, an empty result, a value outside the catalog's `valid_range`, anything that looks like rows or user IDs (a dataframe, a list, or text containing `user_id`), and generated code whose SQL is not a read-only `SELECT`. A rejection uses the failure reply. Step 1 early replies, once they exist, skip this gate.

Tests: pass, out of range, empty, row-level payload, non-SELECT SQL.

## [x] Phase 3: Understand

`slackbot/understand/` replaces the hardcoded metric. A separate LiteLLM call (not PandasAI) at `temperature=0`, with structured output limited to the catalog metric ids plus `clarify`, `decline` and `list_as_count`. It returns a metric id plus validated `allowed_parameters` (period, breakdown). Tables and definitions still come from the router.

- **Clear match** (Q1, "What's our trial conversion rate?"): an immediate "Working on it..." in the thread, then route.
- **Ambiguous** (Q3, "How are trials doing?"): ask once, with options built from each candidate metric's `description` (e.g. `trial_conversion_rate` and `trials_started`). The next message in that thread is the answer. If it's still unclear, answer with the closest catalog metric and say which one was used. No second clarification.
- **Related but not in the catalog** (e.g. "engagement score"): offer the closest catalog metrics as options.
- **List request** (Q4): don't list users. Offer the count and continue as `users_canceled`.
- **Data that doesn't exist in any table** (Q5, age): `decline` in plain language, mention what is available, and stop. It never reaches PandasAI.

Slack events: add a `message` handler that only handles DMs and replies in a thread waiting on a clarification. Ignore bot messages, and leave any message containing `<@...>` to `app_mention`, so the two events never both run the pipeline. Thread state for the clarifying round lives in the Slack app (in memory is fine), not in reasoning.

"Data as of" and the time period come from a deterministic `max(date_column)` query in code, not from PandasAI.

Tests: mock the matcher against Q1, Q3, Q4 and Q5.

## [ ] Phase 4: Cache

`slackbot/cache/` sits after a successful understand and before route. Key: metric id + validated parameters, not the raw question text. A hit skips PandasAI and reuses the stored number. A miss runs route, reasoning and checks, then stores only a result that passed checks. Cache files go under `cache/` (gitignored) and are safe to delete when the data is refreshed.

Marker: ✓ verified when the cached value matches `tests/expected_answers.yaml` (metric id + parameters -> value + tolerance), otherwise ◇ new.

`reply/` grows to the full answer: number, catalog description, time period, "data as of", marker. A chart only when the user asked for one.

## [ ] Phase 5: Full logging

Extend the event log to: question, user and thread IDs, matched metric and parameters, generated code, check results, cache hit or miss, outcome (answer, clarify, decline, list_as_count, failure). No tokens, no row dumps. The orchestrator calls the logger; packages don't write the log themselves.

## [ ] Phase 6: Feedback

Add thumbs up / thumbs down buttons on each posted answer. The handler writes the feedback to the event log against the thread and does not re-run the pipeline.

## [ ] Phase 7: Scoring

Run the five questions in `tests/test_questions.md` through the orchestrator directly (no Slack client). Report pass/fail for each: numbers within tolerance of `tests/expected_answers.yaml`, and the expected behaviour for clarify (Q3), list-as-count (Q4) and decline (Q5).

## Out of scope

Per-user access control, showing SQL in Slack, writes to Postgres, and non-aggregate answers.
