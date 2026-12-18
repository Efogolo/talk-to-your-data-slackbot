# Talk-to-Your-Data Slackbot

A Slackbot that answers business questions about subscription data in plain English. It matches each question to a defined metric, uses PandasAI to compute it against Postgres, checks the result, and replies with the number, definition, time period and data date.

Capstone project for the Future Proof Data Science AI Workflows Bootcamp.

![Architecture](docs/architecture.png)

## Setup

Prerequisites: Python 3.10 or 3.11, Poetry, an OpenAI API key, access to the course Postgres database, and a Slack app with Socket Mode enabled.

```bash
poetry install
cp .env.example .env
```

Fill in `.env` with your Slack tokens, OpenAI key and database credentials.

## Run

```bash
poetry run slackbot
```

## Score the bot

Runs the five questions in `tests/test_questions.md` through the real matcher, database and PandasAI (no Slack), clears the cache first, and writes `tests/results.md`:

```bash
poetry run python -m slackbot.scoring
```

## Results and findings

### Score

The bot is scored against five questions with answers I worked out independently in SQL (`tests/test_questions.md`, `tests/expected_answers.yaml`). Each question tests a different branch of the design: a clear metric, a breakdown across two tables, an ambiguous question that should prompt a clarifying question, a list request that should become a count, and a question about data that doesn't exist.

- **First live run: 4/5.** The follow-up to the ambiguous question (trials started per month) failed. See the PandasAI finding below.
- **After one fix: 5/5 on two fresh runs** (cache cleared, real matcher, database and PandasAI). Full results are in `tests/results.md`.

The first run is the honest measure of how the bot handles questions it hasn't seen. Five questions is a small test set, so 5/5 shows the bot handles these five, not that it's reliable in general. The next step is adding rephrased and new questions.

### PandasAI changed the SQL after it was written, and the checks caught it

For "trials started per month", the model wrote `TO_CHAR(started_at, 'YYYY-MM')`. PandasAI rewrote that to `CAST(started_at AS TEXT)` before sending it to Postgres. The query grouped by the full timestamp and returned 2,071 rows instead of 2. The code PandasAI logged still showed the original, correct-looking SQL.

- **The checks step did its job.** The result failed the 24-row limit for grouped answers (`too_many_rows`), so the user would have seen "I couldn't get a reliable answer to that" instead of a wrong table.
- **The fix:** the catalog now tells PandasAI to use `date_trunc('month', started_at)::date`, which survives the rewrite. It's an instruction to the model, not a guarantee, so the row check stays.
- **Lesson:** the logged code isn't always the SQL that reached the database. Logs help with review, but they aren't proof.

### The definition changed the answer by 10 points

| Definition | Calculation | Result |
|---|---|---|
| Finished trials only (the catalog definition) | 828 converted / 1,655 finished | **50.0%** |
| All trials, including the 418 still running | 828 converted / 2,073 trials | **39.9%** |

Asked without a definition in an early notebook experiment, PandasAI answered 39.94% and didn't say how it got there. This is why business metrics come from a fixed catalog, and why every reply states the definition it used.

### Dates in the data run past the snapshot

The data was captured on 2026-09-24 (the latest payment and trial). But `subscriptions.end_date` runs to 2026-11-11 and `start_date` to 2026-10-04: scheduled end dates, and subscriptions starting when late-September trials convert.

At first, "Which users canceled last month?" resolved to October 2026, because "last month" was anchored to the latest end date. Every check passed and the number looked reasonable, but it counted subscriptions scheduled to end, in a month after the data was taken. Relative periods are now anchored to a single "data as of" date (the latest real event), so "last month" means August 2026: 376 users, which matches the SQL.

Related: the data has no date for when a user clicked cancel, so `users_canceled` counts subscriptions whose canceled status ended in the period. The catalog description says so.

### Other things I learned building it

- **An honest "I don't know" can crash PandasAI.** Asked for users' average age (there's no age data), the model correctly said so, but PandasAI rejected the answer because it didn't run a query, and raised an error after three retries. So questions about data that doesn't exist are declined in the Understand step, before PandasAI runs.
- **PandasAI saves database credentials in `datasets/…/schema.yaml`** and keeps using them even when `.env` changes. The bot rebuilds those schemas from `.env` at startup, and `datasets/` is gitignored.
- **Same question, same number.** PandasAI writes new SQL every time, so answers that passed the checks are cached by metric, parameters and resolved dates, not by question wording.

## Known limitations

- **Charts aren't supported yet.** The design shows a chart only when asked, but nothing detects chart requests and there's no plotting library.
- **The catalog has four metrics,** and breakdowns are only by plan. Anything else gets a clarifying question.
- **Clarifying questions are remembered in memory,** so a pending clarification is lost if the bot restarts. The answer cache is stored on disk.
- **Clear the cache after a data refresh,** or ✓ verified answers can go stale (see "Clear the cache" below).
- **Fixes to PandasAI are prompt-level.** The `date_trunc` fix makes the right SQL more likely, not certain. The checks are the safety net.
- **Sample rows go to OpenAI** in every PandasAI prompt. That's acceptable for course data, but would need approval with real company data.
- **No per-user access control.** Anyone in the workspace can ask about any metric.
- **The test set is small:** five questions, scored on two runs.

## Clear the cache

Run this when the data is refreshed:

```bash
poetry run python -c "from slackbot.cache import clear; print(clear(), 'cached answers deleted')"
```

## Project structure

```text
talk-to-your-data-slackbot/
├── PROJECT_CONTEXT.md        # Scope, architecture and design rationale
├── AGENTS.md                 # Development rules for coding assistants
├── CLAUDE.md                 # Claude Code entry point (imports the files above)
├── BUILD_PLAN.md             # Phase-by-phase build plan
├── docs/architecture.png     # System design diagram
├── slackbot/
│   ├── main.py               # Entry point
│   ├── orchestrator.py       # Runs the six steps in order
│   ├── slack_app/            # Slack in and out, feedback buttons
│   ├── understand/           # Step 1: match question to metric
│   ├── periods/              # Resolve periods to explicit dates
│   ├── data_window/          # "Data as of" and each table's date range
│   ├── cache/                # Step 2: reuse earlier answers
│   ├── router/               # Step 3: datasets + definition from catalog
│   ├── reasoning/            # Step 4: PandasAI
│   ├── checks/               # Step 5: validate result
│   ├── reply/                # Step 6: format Slack answer
│   ├── catalog/              # Metric catalog (metrics.yaml)
│   ├── event_log/            # Per-question and feedback logging
│   ├── redact.py             # Strips secrets from logs and errors
│   └── scoring/              # Scores the bot against the test questions
└── tests/
    ├── test_questions.md     # Five questions with SQL-verified answers
    ├── expected_answers.yaml # Machine-readable expected answers
    ├── results.md            # Latest scoring run
    └── test_*.py             # Unit tests for each phase
```
