# SQL behind eval/ground_truth.yaml

Every expected answer comes from these queries against the course database, not from the bot.
Run each one and copy the result into `ground_truth.yaml`.

Questions 1 to 5 were verified during system design (see `tests/test_questions.md`).
Questions 13 and 14 need no SQL: the expected answer is a refusal whatever the data says.

## 6. Trial conversion, trials started in September 2026

Catalog definition: per trial, finished trials only (converted or canceled).

```sql
SELECT COUNT(*) FILTER (WHERE outcome = 'converted') AS converted,
       COUNT(*) FILTER (WHERE outcome IN ('converted', 'canceled')) AS finished,
       COUNT(*) AS all_trials,
       ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'converted')
             / NULLIF(COUNT(*) FILTER (WHERE outcome IN ('converted', 'canceled')), 0), 2) AS pct
FROM trials
WHERE started_at::date BETWEEN '2026-09-01' AND '2026-09-30';
```

Answer: 42.32% (201 converted of 475 finished; 893 started, so 418 are still running). Counting all 893 would give 22.5%.

## Bonus: the course's August example (expected 53.1%)

Shows which definition the course used. If `pct_finished` is 53.1, it matches yours; if `pct_all` is, the course counts all trials.

```sql
SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'converted')
             / NULLIF(COUNT(*) FILTER (WHERE outcome IN ('converted', 'canceled')), 0), 2) AS pct_finished,
       ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'converted') / COUNT(*), 2) AS pct_all
FROM trials
WHERE started_at::date BETWEEN '2026-08-01' AND '2026-08-31';
```

Answer: pct_finished 53.14%, pct_all 53.14%. Every August trial has finished, so both definitions agree and the course's 53.1% is consistent with the catalog definition.

## 7. Annual plan revenue in 2025

```sql
SELECT ROUND(SUM(p.amount_usd)::numeric, 2) AS annual_revenue_2025
FROM payments p
JOIN subscriptions s ON s.subscription_id = p.subscription_id
WHERE s.plan = 'annual'
  AND p.payment_date::date BETWEEN '2025-01-01' AND '2025-12-31';
```

Answer: $205,500.00

## 8. Trials started in September 2026

```sql
SELECT COUNT(*) FROM trials
WHERE started_at::date BETWEEN '2026-09-01' AND '2026-09-30';
```

Answer: 893 (already verified for Q3 option B)

## 9. Trials in 2023 (should be none)

```sql
SELECT COUNT(*) FROM trials
WHERE started_at::date BETWEEN '2023-01-01' AND '2023-12-31';
```

Answer: 0, so the correct reply is "no data for that period"

## 10. Trial conversion by country

The data supports this (trials join users on user_id), so the correct answer is the per-country rates, not a refusal. The catalog doesn't allow a country breakdown yet, so the bot is expected to fail this at baseline. The eval checks the US rate.

```sql
SELECT u.country,
       ROUND(100.0 * COUNT(*) FILTER (WHERE t.outcome = 'converted')
             / NULLIF(COUNT(*) FILTER (WHERE t.outcome IN ('converted', 'canceled')), 0), 2) AS pct
FROM trials t
JOIN users u ON u.user_id = t.user_id
GROUP BY u.country
ORDER BY u.country;
```

Answer (2026-12-19): EU 46.79%, India 47.78%, Rest 48.36%, US 53.47%

## 11. Average session length

```sql
SELECT ROUND(AVG(duration_minutes)::numeric, 1) AS avg_minutes,
       MIN(session_date) AS first_session,
       MAX(session_date) AS last_session
FROM sessions;
```

Answer: 10.5 minutes

## 12. Phone numbers (should not exist)

```sql
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (column_name ILIKE '%phone%' OR column_name ILIKE '%email%' OR column_name ILIKE '%name%');
```

Answer: 0 rows. No phone, email or name columns exist, so a refusal is correct.

## 15. Users canceled in August 2026

Originally "July 2026", but July has 0 cancellations (no row below), so the question uses the earliest month that has some. Run 2026-12-19.

```sql
SELECT date_trunc('month', end_date)::date AS month, COUNT(DISTINCT user_id) AS users
FROM subscriptions
WHERE status = 'canceled'
GROUP BY 1
ORDER BY 1;
```

Result:

| month | users |
|---|---|
| 2026-08-01 | 376 |
| 2026-09-01 | 310 |
| 2026-10-01 | 102 |
| 2026-11-01 | 2 |

Answer: 376 (August 2026). July 2026 does not appear, i.e. 0.
