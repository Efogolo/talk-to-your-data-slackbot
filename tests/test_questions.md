# Slackbot test questions

Five questions a teammate might ask, with the correct answer worked out in SQL against the course database.
Each one tests a different branch of the design. Run the SQL (for example `pd.read_sql(query, engine)` in the PandasAI notebook) and fill in the answers.

## 0. Check the values first

The SQL below assumes these values. Run these and adjust the queries if they differ.

```sql
SELECT DISTINCT outcome FROM trials;
SELECT DISTINCT status FROM subscriptions;
SELECT DISTINCT plan FROM subscriptions;
```

---

## Q1. Clear catalog metric

**Question:** "What's our trial conversion rate?"

**Expected behaviour:** Answers directly. No clarification needed, because the catalog defines it.

**Catalog definition:** share of finished trials (outcome `converted` or `canceled`) that converted. Counted per trial, not per user.

```sql
SELECT
  COUNT(*) FILTER (WHERE outcome = 'converted') AS converted,
  COUNT(*) FILTER (WHERE outcome IN ('converted', 'canceled')) AS finished,
  ROUND(100.0 * COUNT(*) FILTER (WHERE outcome = 'converted')
        / NULLIF(COUNT(*) FILTER (WHERE outcome IN ('converted', 'canceled')), 0), 1) AS conversion_rate_pct,
  MIN(started_at)::date AS first_trial,
  MAX(started_at)::date AS last_trial
FROM trials;
```

**Correct answer:** 50.0% (828 of 1,655 finished trials converted, 50.03% unrounded; trials started 2026-08-01 to 2026-09-24)

---

## Q2. Breakdown across two tables

**Question:** "How much revenue has each plan brought in?"

**Expected behaviour:** Answers directly with a total per plan. Needs a join from payments to subscriptions.

```sql
SELECT s.plan,
       ROUND(SUM(p.amount_usd)::numeric, 2) AS revenue_usd,
       COUNT(*) AS payments
FROM payments p
JOIN subscriptions s ON s.subscription_id = p.subscription_id
GROUP BY s.plan
ORDER BY revenue_usd DESC;

SELECT MIN(payment_date) AS first_payment, MAX(payment_date) AS data_as_of
FROM payments;
```

**Correct answer:**

| Plan | Revenue (USD) |
|---|---|
| ___ | ___ |
| ___ | ___ |

Data as of: ___

---

## Q3. Ambiguous: should ask a clarifying question

**Question:** "How are trials doing?"

**Expected behaviour:** Asks once, with options: "Do you mean the trial conversion rate, or the number of trials started each month?" Each option then has a correct answer.

- **Option A, conversion rate:** same as Q1.
- **Option B, trials started per month:**

```sql
SELECT date_trunc('month', started_at)::date AS month,
       COUNT(*) AS trials_started
FROM trials
GROUP BY 1
ORDER BY 1;
```

**Correct answer (option B):** 2026-08: 1,180 trials; 2026-09: 893 trials (2,073 in total; data runs to 2026-09-24, so September is partial)

---

## Q4. List request: should offer a count instead

**Question:** "Which users canceled their subscription last month?"

**Expected behaviour:** Doesn't list users (aggregates only). Replies with the count instead, and names the month used. "Last month" means the most recent full month in the data, which may not be the current calendar month.

```sql
-- "Last month" = last full month before the data snapshot ("data as of"),
-- which is the latest real event: max of payments.payment_date and trials.started_at
-- (2026-09-24). subscriptions.end_date runs past that (scheduled end dates), so it
-- must not be the anchor. Same rule as the bot: the as-of month counts only if the
-- data reaches its last day, otherwise use the month before.
WITH asof AS (
  SELECT GREATEST(
           (SELECT MAX(payment_date) FROM payments),
           (SELECT MAX(started_at)   FROM trials)
         )::date AS d
),
bounds AS (
  SELECT CASE
           WHEN d = (date_trunc('month', d) + INTERVAL '1 month - 1 day')::date
             THEN date_trunc('month', d)
           ELSE date_trunc('month', d) - INTERVAL '1 month'
         END AS month_start
  FROM asof
)
SELECT b.month_start::date AS month,
       COUNT(DISTINCT s.user_id) AS users_canceled
FROM subscriptions s
CROSS JOIN bounds b
WHERE s.status = 'canceled'
  AND s.end_date::date >= b.month_start
  AND s.end_date::date <  b.month_start + INTERVAL '1 month'
GROUP BY b.month_start;
-- Expected month: 2026-08-01 (snapshot is 2026-09-24).
-- Checked 2026-12-17: max end_date 2026-11-11, max start_date 2026-10-04,
-- max payment_date 2026-09-24, so subscriptions dates run past the snapshot.
```

**Correct answer:** "I can share totals, not lists of users. 376 users canceled in August 2026 (2026-08-01 to 2026-08-31)."

---

## Q5. Refusal: data we don't have

**Question:** "What's the average age of our users?"

**Expected behaviour:** Refuses clearly, without guessing or using account age as a substitute: "I don't have age data. I can tell you about users by country, device type or sign-up date."

Proof that no age column exists. This should return no rows:

```sql
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (column_name ILIKE '%age%' OR column_name ILIKE '%birth%');
```

**Correct answer:** Refusal (the query returns ___ rows).

Note: plain PandasAI crashed on this question in my notebook experiments (its validator rejected the model's honest "no age column" answer), so it's a good test that the Understand step catches it first.
