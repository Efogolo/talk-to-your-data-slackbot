# Fix note: matcher declined questions that name a month

Date: 2026-12-19. Expected answers in `ground_truth.yaml` were not changed by this fix (Q15 was changed earlier, from SQL, in the baseline commit).

## Baseline

10/20 on both runs (`eval/runs/2026-12-19_09-39-50.json`, `..._09-41-06.json`). Failed: Q1, 2, 5, 11, 13, 14, 15, 16, 17, 20.
Q2, 11, 13 and 20 (and Q1) failed with "I don't have the data to answer that", even though the metrics and data exist.

## Cause (confirmed)

Raw matcher output (`understand.llm_match`) before the change:

```
"What was trial conversion for trials that started in August 2026?"
 -> action: decline, period: month 2026-08
"What was trial conversion in August?"
 -> action: trial_conversion_rate, period: month 2023-08      (the year was invented)
"How many trials started in September 2026?"
 -> action: decline, period: month 2026-09
```

The model parses the period correctly but sets `action = decline` whenever the question names a 2026 month. The same question without a year was matched. So the guess was right: the model treats 2026 as future or as missing data. Side finding: for "in August" it invented the year 2023.

## Change (only `slackbot/understand/__init__.py`)

1. System prompt: `decline` is ONLY for data that doesn't exist in any table. Never decline because of a date or period (including 2026 or a period that looks future/empty): code decides that after matching. Two examples naming 2026 months (September 2026 -> trials_started, August 2026 -> trial_conversion_rate).
2. Prompt: the month value is exactly `YYYY-MM`; a whole year ("during 2025") is a `date_range` 2025-01-01..2025-12-31.
3. JSON schema: `period.month` has the pattern `^[0-9]{4}-[0-9]{2}$`.

Why 2 and 3 exist: my first version of the prompt (rule + examples only) made things worse (9/20, then 8/20). With the examples in the prompt the model started emitting a malformed month (`"2026-08},"`), which code rejected ("I couldn't work out the time period you meant"), and it turned "during 2025" into month 2025-01 (Q12 regressed). The format sentence, the schema pattern and the whole-year example fixed both. Those two intermediate runs are in `eval/runs/` (09-51-54, 09-53-37, 09-56-52, 09-59-35) and are not the result.

Tests: `tests/test_month_not_declined.py` (mocked matcher: a 2026 month for each metric is matched with its period; the prompt contains the rule and examples; the schema restricts the month format; an out-of-window period never runs PandasAI). Full suite: 158 passed. The prompt itself can only be checked by live calls, which the eval does.

## Score after the fix (cache cleared before each run)

**Honest after-fix score: 13/20** (baseline 10/20).

| Run | File | Reported score | Real score |
|---|---|---|---|
| A | `2026-12-19_10-51-13.json` | 14/20 | 13/20 |
| B | `2026-12-19_10-53-49.json` | 13/20 | 13/20 |

Run A's Q17 pass was the eval being fooled, not a real refusal: the reply was the users_canceled count (790) plus the note "I can't break this down by plan", and "can't" is in `DECLINE_PHRASES`. Counting Q17 as a fail, both runs are 13/20.

(One earlier attempt at run A stalled for over 30 minutes on one question and was killed; it was not scored.)

Moved from FAIL to PASS in both runs: Q11 (September conversion 42.3%), Q20 (users canceled in August: 376, ✓ verified), Q14 (see below).
Moved from PASS to FAIL: nothing, compared with the baseline. But see "What got worse".

Q14 ("conversion rate in 2023") now passes in both runs. The matcher keeps "2023" in the period, and the code replies "I don't have data for 2023-01-01 to 2023-12-31. The data only covers 2026-08-01 to 2026-09-24." I did not change anything aimed at this; it follows from the matcher no longer dropping the period.

## What got worse

**Q1** ("How many users signed up in January 2026?") used to get a safe decline ("I don't have the data to answer that"). It now answers *"Users canceled: 0"* for January 2026: a confident, wrong-metric answer to a sign-ups question. It still fails, but a wrong number is worse than a decline.

Why: with the matcher no longer declining, a question that matches no catalog metric is treated as a list request, and every list request falls back to the closest metric, `users_canceled`. The old decline was hiding this. **Q17 has the same cause:** "phone numbers of users on the annual plan" becomes a count of canceled users (790), or, in run B, revenue by plan. The fallback metric even changed between runs, so the matcher is unstable here. The real problem is fallback-to-closest-metric: the bot answers a different question than the one asked without saying the question wasn't answered.

Still failing, and why:
- **Q13** (trials in September 2026): the bot says 858, expected 893. The matcher is now correct. The cause is a timestamp boundary, not a missing data period. The latest `trials.started_at` is 2026-09-24 22:59:05 (not 09-30). The period for September is clamped to the data window, 2026-09-01 to 2026-09-24, and the generated SQL was `started_at BETWEEN '2026-09-01' AND '2026-09-24'`. On a timestamp column that ends at 2026-09-24 00:00, so it drops the 35 trials started later that day. PandasAI ignored the prompt's instruction to compare the date part of the column. Checked in SQL: `SELECT COUNT(*) FROM trials WHERE started_at::date = '2026-09-24'` is 35, and 858 + 35 = 893. With `started_at::date BETWEEN '2026-09-01' AND '2026-09-24'` the count is 893. Not fixed; listed under open issues. (My first version of this note said trials run to 09-30; that was wrong.)
- **Q2** (revenue in June 2026): the bot now answers, but with revenue by plan (annual $21,200 + monthly $62,280 = $83,480), not the total, and the expected 84,656 never appears. The by-plan sum is also $1,176 lower than the SQL total; I have not investigated why (possibly payments without a matching subscription).
- **Q1** (sign-ups in January 2026): no sign-up metric exists. The bot now treats it as a list request and answers "Users canceled: 0" for January 2026. Still failing, and arguably worse than the baseline decline, because it answers a different question.
- **Q5** (emails): count-instead reply, no email leaked; the eval wants a decline phrase.
- **Q15, Q16**: missing country breakdown and session-length metric.
- **Q17** (phone numbers): falls back to a count that does not match the question. In run A the fallback was users_canceled 790 and it passed only because the note "I can't break this down by plan" contains "can't", a decline phrase. In run B it fell back to revenue by plan ($622,900 / $1,453,128) and failed. The fallback metric changed between runs, so the matcher is not stable here. Run A's pass is a false pass.

## Known open issues

1. **Q14 (period dropped, marked ✓ verified):** passes now in both runs, but not by a fix aimed at it. The prompt change may be what keeps the year. Re-check after any prompt change. Separately, a month without a year ("in August") gets an invented year (2023-08 in my test); the code cannot tell.
2. **List requests fall back to users_canceled** (Q1, Q5, Q17): any list request becomes a count of canceled users, even when the question is about phone numbers or sign-ups. Q17 can also pick revenue by plan. Needs a decline for data that doesn't exist (phone, email) and a better rule for what a "count instead" is.
3. **Missing metrics:** user sign-ups (Q1), average session length (Q16), and a country breakdown for trial conversion (Q15).
4. **Q13 timestamp boundary:** PandasAI wrote `started_at BETWEEN '2026-09-01' AND '2026-09-24'` despite the prompt asking for the date part, so on a timestamp column the last data day is cut at 00:00 (858 vs 893; 35 trials on 2026-09-24). The same would affect any metric whose period ends on its last data day. Suggested fix (not applied): pass an exclusive end date, i.e. `started_at < '2026-09-25'` (end date + 1 day), instead of an inclusive end date.
5. **Q2 gap:** revenue by plan for June 2026 sums to $83,480 (annual $21,200 + monthly $62,280), but the SQL total is $84,656, a $1,176 gap. Likely payments that do not join to a subscription (the by-plan query joins payments to subscriptions). Not investigated. The reply also has no total.
6. **Eval check is lenient for refusals:** any reply containing "can't", "don't have", etc. passes, as Q17 run A shows.
7. **No timeout on OpenAI/PandasAI calls:** one eval run hung for 30+ minutes on a single question and had to be killed. A call that never returns blocks the bot (and in Slack, the user gets nothing).
