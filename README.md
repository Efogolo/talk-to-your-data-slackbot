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

## Clear the cache

Run this when the data is refreshed:

```bash
poetry run python -c "from slackbot.cache import clear; print(clear(), 'cached answers deleted')"
```

## Project structure

```text
talk-to-your-data-slackbot/
├── PROJECT_CONTEXT.md     # Scope, architecture and design rationale
├── AGENTS.md              # Development rules for the coding assistant
├── docs/architecture.png  # System design diagram
├── slackbot/
│   ├── main.py            # Entry point
│   ├── orchestrator.py    # Runs the six steps in order
│   ├── slack_app/         # Slack in and out, feedback
│   ├── understand/        # Step 1: match question to metric
│   ├── cache/             # Step 2: reuse earlier answers
│   ├── router/            # Step 3: datasets + definition from catalog
│   ├── reasoning/         # Step 4: PandasAI
│   ├── checks/            # Step 5: validate result
│   ├── reply/             # Step 6: format Slack answer
│   ├── catalog/           # Metric catalog (metrics.yaml)
│   └── event_log/         # Logging
└── tests/
    └── test_questions.md  # Five questions with SQL-verified answers
```
