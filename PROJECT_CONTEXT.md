# Project Context: Talk-to-Your-Data Slackbot

## Project Overview

A Slackbot that lets PMs, marketers and other business users ask questions about the company's subscription data in plain English and get a trustworthy number back, without writing SQL or opening a dashboard.

Reliability and trust come first. A business user should be able to paste the bot's answer into a deck without re-checking it. So every answer says what was measured, the same question always gets the same number, and the bot asks or declines rather than guesses.

The data is a subscription listening app: users, subscriptions, sessions (listen/browse activity), payments and trials.

## System Scope

**In scope**

- Questions about the metrics defined in the metric catalog (e.g. trial conversion rate, trials started, revenue by plan, users canceled), including breakdowns such as by plan or country.
- One clarifying question, with options, when a question could mean more than one metric or asks for one that isn't in the catalog.
- Declining clearly when the data doesn't exist (e.g. user age).
- Charts, only when the user explicitly asks for one.
- Thumbs up/down feedback on every answer.

**Out of scope**

- Row-level answers: lists of users, user IDs or individual records. The bot answers with totals only and offers a count instead of a list.
- Writing to the database. Access is read-only.
- Data outside the five course tables.
- Per-user access control (any team member can ask about any metric).
- Showing SQL to users. SQL is logged for the builder, not shown in Slack.

## Architecture Summary

A question passes through six steps, in order. Each step can end the flow early with a reply in the same Slack thread.

1. **Understand.** Matches the question to a metric in the catalog. If it's ambiguous or not in the catalog, it asks one clarifying question with options. If it's a list request, it offers the count. If the data doesn't exist, it declines. Otherwise it sends an immediate "Working on it..." reply.
2. **Check cache.** If this metric and these parameters were answered before, it reuses that answer.
3. **Route.** Looks up the datasets and the definition for the matched metric in the catalog. This is plain code, not an LLM decision.
4. **PandasAI (reasoning layer).** Receives the question plus the catalog definition and only the datasets that metric needs, then writes and runs the SQL against Postgres.
5. **Check result.** Rejects errors, empty results, values outside the metric's valid range and row-level output. On failure the bot replies "I couldn't get a reliable answer to that" and logs it.
6. **Reply.** Formats the answer for Slack: number, definition, time period, "data as of" date, a ✓ verified or ◇ new marker, a chart only if asked, and thumbs up/down.

**Shared components**

- **Metric catalog:** definitions, datasets and valid ranges. Used in steps 1, 3 and 5.
- **LLM (OpenAI, external):** used in steps 1 and 4. Sees sample rows of the data.
- **Postgres (external, read-only):** the five course tables.
- **Log:** every step for every question, plus failures and feedback.
- **Test set:** questions with SQL-verified answers. Confirms cached answers and grows from logged failures.

See `docs/architecture.png` for the diagram.

## Key Inputs and Outputs

**Inputs**

- A Slack message (@-mention or direct message): question text, user ID, thread ID.
- A reply to a clarifying question, in the same thread (one round at most).
- Thumbs up/down on an answer.

**Outputs** (always in the same Slack thread)

- An answer: number, definition, time period, "data as of" date, ✓ verified or ◇ new.
- A chart, only if asked.
- An early reply: "Working on it...", a clarifying question with options, a count instead of a list, or a clear decline.
- A failure reply: "I couldn't get a reliable answer to that."
- A log entry for every question.

## Design Rationale

- **Fixed definitions over model judgment.** Business metrics come from a catalog so "conversion" always means the same thing. In testing, PandasAI chose its own definition silently (user-level vs trial-level) when not given one.
- **Ask rather than guess.** A wrong number that looks right does more damage to trust than a clarifying question. The bot asks only when the metric is genuinely unclear, offers options, and asks at most once.
- **The LLM only matches; code decides.** The LLM maps a question to a catalog metric. Tables and definitions are looked up by code, so routing can't pick the wrong tables.
- **Consistency through caching.** PandasAI writes new SQL each time, so the same question could get slightly different numbers. Caching by metric and parameters keeps answers consistent. Cached answers that match the test set are marked ✓ verified.
- **Check before sending.** In testing, PandasAI crashed on an honest "no age data" answer and can return row-level output. Out-of-scope questions are caught in step 1, and results are checked in step 5, before anything reaches the user.
- **Answers explain themselves.** The users don't read SQL, so trust comes from stating the definition, period and data date in plain language.
- **Aggregates only.** Simpler and safer for a business audience. Note that PandasAI still sends sample rows to OpenAI in its prompts, which is acceptable for course data.

**Assumptions**

1. The five course tables are the only data source.
2. The tables cover different time periods (e.g. sessions in 2024, trials in 2026).
3. The data is static or refreshed on a known schedule, which is when the cache is cleared.
4. Database access is read-only.
5. Sending sample rows to OpenAI is acceptable for course data.
6. No per-user access control.
