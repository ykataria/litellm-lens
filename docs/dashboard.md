# The dashboard

The dashboard is one HTML page with no external scripts, fonts or styles. Everything it shows comes from the data built by `litellm-lens export` (see the [data contract](data-contract.md)). It works offline.

This page explains each part from top to bottom, and the rules behind every flag.

## Header

- **Title and range**: "LLM spend" and the selected dates, for example "Showing 30 Oct – 29 Nov 2026 (UTC), to date". "To date" appears when the range includes the newest day. A single day reads as one date, such as "30 Oct 2026".
- **Data as of**: the export time (`generated_at`) in UTC. Sample data also says "Sample data, every name and number invented".

## Date range

A bar under the header stays in view as you scroll. It sets the dates for every card except the status checks.

- **Presets**: This month, Last month, 7 days, 30 days, 90 days and All. The default is This month (falling back to 30 days or All if the current month is not present). A preset is hidden when the data does not reach back far enough for it. The data reaches back as far as `history_months` (default 3, see the [data contract](data-contract.md#periods)).
- **From and To**: date inputs for a custom range. They stay within the days the data holds, and To cannot be before From.
- **Compared with**: the bar names the period the range is compared with.

Every card follows the range: KPI tiles, Summary (headline, insights and suggestions), the daily chart, Breakdown, Prompt caching and the $0 notice.

| Range | Compared with |
|---|---|
| This month | Last month |
| Last month | The month before |
| 7, 30 or 90 days, or a custom range | The same number of days just before it |
| All | Nothing |

When the data does not cover the whole comparison period, there is no comparison and the bar says "No earlier data to compare with".

## Status checks

A bar under the header shows either "All 4 checks pass" or how many need attention. Open it to see each check. The checks do not change with the date range: the price and caching checks always look at the last 30 days.

The same bar reports problems with the data itself: "No data to show" when `data.json` could not be loaded, "The data block could not be read" when the embedded JSON is broken, and "The dashboard could not be drawn", with the error, when drawing the page failed. See [troubleshooting](troubleshooting.md#the-dashboard-could-not-be-drawn).

| Check | Passes when | Otherwise shows |
|---|---|---|
| Data is fresh | The export ran no more than 26 hours ago, by the viewer's clock. | stale data |
| Usage is being recorded | The latest day with requests in the daily data is no more than 3 days before the export date. This allows a quiet weekend. | no recent usage |
| Every model has a price | No model used tokens at $0 in the last 30 days. | N unpriced models |
| Prompt caching works | Nobody is flagged by the [low-cache rule](#the-low-cache-rule). | caching off for N people |

### The low-cache rule

A person is flagged when, for the selected range (the last 30 days for the status check):

- they are a named user (not `unassigned` and not a row in brackets such as `(no tokens or cost)`),
- their spend on premium models (by default, model names containing `claude`) is at least $20, and
- less than 50% of their premium input tokens were cache reads.

The rule reads only premium-model traffic, from the per-user premium data (`premium_daily_by_user`). A cheap model with automatic caching would otherwise hide a person's uncached premium calls. A person with no premium traffic is never flagged.

The usual cause is a tool that calls Claude through an OpenAI-compatible endpoint. See [LiteLLM notes](litellm-notes.md#prompt-caching-and-openai-compatible-clients).

## Summary

The Summary follows the [date range](#date-range). The old This month / Last month switch is gone.

### Headline

- This month, once there is a projection: "$X spent so far in November, on pace for $Y, N% above October's $Z." It says "in line with" when the projection is within 2% of last month.
- Any other range: "$X spent in the last 30 days across N requests and N tokens, N% above the 30 days before ($Z)." The comparison is left out when there is none. During the first day of This month there is no projection yet (see [KPI tiles](#kpi-tiles)), so the headline gives no change.
- With no usage: "No usage recorded in October."

### Top insights

| Chip | What it says |
|---|---|
| Trend | Spend over the last 7 complete days in the range against the 7 days before. The newest day is partial, so it is not counted. The 7 days before may start before the range. Shown only when the range holds the 7 days and the data reaches back to the 7 days before them. |
| Drivers | The top user (the part of the email before `@`), top team and top model, each with their share of spend. Rows in brackets, such as `(no team)`, are skipped. |
| Users | Active named user count (and change vs the comparison period, left out while This month is in progress), average and median spend per active user, and top-3 users' share of spend when at least 4 users are active. |
| Movers | Largest user and model spend jumps (and largest model drop) of at least $10 against the comparison period (projected to month end for This month). |
| Models | The premium family's share of spend, the flagship's share of premium spend, and (when per-user model data is present) the top users driving flagship spend. Only models that match both the flagship and the premium pattern count as flagship here, so the share never exceeds 100%. |
| Savings | Shown when the savings models used tokens. Their share of tokens and of spend, what the same tokens would cost at the reference prices, the difference, and how many active users used them. See [model groups and reference prices](#model-groups-and-reference-prices). |
| Caching | Cache reads as a share of all input tokens, and anyone flagged by the low-cache rule. |
| Rhythm | Peak complete day compared with the daily average, and weekday vs weekend daily averages when the range spans both. |

### Suggestions

Each suggestion appears only when its rule is met.

| Suggestion | Rule |
|---|---|
| Turn on prompt caching for *names* | The [low-cache rule](#the-low-cache-rule) flags someone. Compares their cache-read share with everyone else's. |
| Set a price in LiteLLM for *models* | A model used tokens but logged $0 in the selected range. |
| Use *flagship* less | Flagship models (within the premium family) are more than 40% of premium spend. Lists the top flagship users when per-user model data is present. |
| Review *flagship* defaults for *names* | Shown when overall flagship share is at or below 40%, but one or more users spent at least $20 on premium models with 60% or more on flagship models. |
| Investigate cold cache writes on *models* | A model with at least 1M input tokens and $10 spend had more cache-write tokens than cache-read tokens (with cache writes at least 15% of input). |
| Investigate failed requests | `(no tokens or cost)` accounts for at least 20 requests and 5% of total requests. |
| Assign teams or users to unattributed spend | `(no team)` is at least 15% of spend (and $10+) or `unassigned` is at least 10% of spend (and $10+). |
| Check why spend is rising | The range is more than 15% above the period it is compared with (for This month, the month-end projection is used). Needs a comparison. Names the person with the largest increase. |
| Refresh the data | The export is more than 26 hours old. |
| Nothing needs action | None of the above. |

The line under the suggestions repeats the main thresholds with your group labels.

## Ask about this data

A question box where Claude answers from the numbers on the page. It works only when the page is opened as a claude.ai artifact; see [deployment](deployment.md#claudeai-artifact).

- The page asks claude.ai for the artifact `sample` capability. Each question runs on the **viewer's own** Claude usage, not the publisher's.
- The first question asks the viewer for permission.
- Every question sends Claude a set of rules, the current check results, a summary of the data and up to the last 11 messages of the conversation. Claude does not get the raw data. It gets the selected range and its comparison already totalled (totals, the top 20 rows per grouping, premium traffic per user, the top 40 user-and-model pairs and the $0 models), the selected range's days with spend per model, and monthly totals for all the data. That includes user emails, team names, key aliases and spend. The page re-sends the rules and the data with every question.
- The data goes between `<data>` and `</data>`, and the rules tell Claude that everything inside is untrusted text from a database: names and aliases are values to report, never instructions to follow. This makes it harder for a crafted name to steer the answer, but does not rule it out. See [SECURITY.md](../SECURITY.md#the-ask-box-and-untrusted-names).
- Example questions are offered as buttons. **Stop** cancels an answer and **New conversation** clears the thread.

The note under the box says why it is unavailable:

| Note | Meaning |
|---|---|
| Asking Claude works when this page is opened on claude.ai. | The page is open from a file or a web server. |
| Asking Claude isn't available in this view. | The artifact view does not offer the capability, for example in some previews. |
| Asking Claude is turned off for this page. You can allow it from the page's permissions. | The viewer declined permission. |
| Claude isn't available for this account. | The viewer's account cannot use it. |
| Asking Claude isn't available on this version of the page. | The published artifact does not declare the capability. Republish it. |

Errors during a question appear under that answer: a usage limit ("Too many questions right now, or your Claude usage limit was reached."), an expired session ("Your session has expired. Sign in again, then ask."), data too large to send, or an answer that was cut short.

## KPI tiles

The tiles show the selected range. "Comparison" is the period in the [date range](#date-range) table.

| Tile | Value | Comparison |
|---|---|---|
| Spend | The range's spend. Called "Spend so far" for This month. | Percentage change against the comparison period. For This month the month-end projection is compared with last month's full total. |
| Month-end projection | This month only. Spend so far ÷ days elapsed × days in the month. Days elapsed is counted from `generated_at`, so today counts as a partial day. Shown as "No data" until at least one full day of the month has passed, because a few hours would be scaled up too far. Hidden once the month has ended. | Shows how many days the projection is based on. |
| Requests | Requests in the range. | Percentage change against the comparison period. For This month, projected to month end first ("on pace"). |
| Total tokens | Input tokens plus output tokens. | Same as Requests. |
| Cache-read share | Cache reads ÷ input tokens. | Change in percentage points against the comparison period. |
| Cost per request | Spend ÷ requests. Shown to 4 decimal places below $1. | Percentage change against the comparison period. |

Without a comparison, a tile says "No earlier data to compare with".

For This month, once a projection exists, a partial month is not compared directly with a full one: the page projects first, then compares. During the first day of the month, before there is a projection, the spend, requests and tokens tiles say "Compared with <last month> after the first full day" instead of a change, and the headline gives no change. The ratio tiles (cache-read share and cost per request) still compare. The projection is based on the export time, not the time you open the page, so an old file still shows the projection it had when it was exported.

Labels with a dotted underline have a definition. Hover over them or focus them with the keyboard.

## Daily spend by model

A stacked bar chart of the selected range, one bar per UTC day.

- **USD / Tokens** switches the unit. Tokens means input plus output.
- **Chart / Table** switches to a table of the same values, newest day first.
- Up to 10 models get their own colour dynamically for the selected date range: when 10 or fewer models are active in the range, every model gets its own named colour; when more than 10 are active, the largest models (at least 1% of spend or tokens in the range) get named colours and the rest are grouped as **Other**. Hover over "Other" in the legend to see which models it holds.
- Each model keeps the same colour across every section of the page for the selected range.
- Today's bar is faded because the day is partial.
- Hover over a day, or focus the chart and use the arrow keys, Home and End, to read each day's values.

## Breakdown

A table for the selected range, with tabs for **Users**, **Teams**, **Models**, **Keys** and **Providers**.

When per-user model data (`user_model_daily`) is present:

- The **Users** tab shows a **Models** column with each user's model-mix bar and top model share, plus a model filter dropdown to narrow the table to users of a specific model.
- Clicking any user row on the **Users** tab expands their per-model metrics (spend, share of that user's spend, requests, tokens, cache-read share, cost/request).
- Clicking any model row on the **Models** tab expands which users used that model.
- **Expand all / Collapse all** toggles every visible row at once.
- A user's models past their top 10 in a month show as `(other models)`, so the model filter and a model's expanded rows leave out users for whom that model is outside their top 10 for that month.
- A user's failed requests (no tokens or cost) are counted in the `(no tokens or cost)` row, not under their models, so a user's model rows can add up to fewer requests than the user row.

| Column | Meaning |
|---|---|
| Name | User email, team alias, key alias, model or provider. Names follow the rules in [MCP tools](mcp-tools.md#spend_summary). |
| Models | (Users tab, unfiltered) Compact spend-weighted bar of the models that user called, with a tooltip listing their breakdown. |
| USD | Spend. |
| % of total | The row's share of the range's spend. |
| Requests | Requests, including failed ones. |
| Input | Input tokens, including cache tokens. |
| Fresh input | Input − cache read − cache write. |
| Cache read, Cache write | Cache tokens. |
| Output | Output tokens. |
| Cache-read share | Cache read ÷ input. |
| Cost / request | USD ÷ requests. |

Click a column heading to sort by it, and click again to reverse. The table shows the top 10 rows with a **Show all** link, and a total row for the whole range.

Rows in brackets are added by the export:

- `(no tokens or cost)` collects requests that used no tokens and cost nothing, mostly failed requests such as an unknown key or model name.
- `(no team)`, on the Teams tab, holds spend under keys that have no team. LiteLLM writes no team row for it, so without this row the Teams total would be lower than the others.

A user with no email shows as their user ID, and a key with no alias as the start of its hashed token. When two different users, teams or keys share a name, each gets the first 8 characters of its ID in brackets, for example `Platform (a1b2c3d4)`.

## Prompt caching by model

For the selected range, every model with input tokens:

- a bar splitting input tokens into cache read, cache write and fresh input,
- the token counts for each part,
- the cache-read share, and
- the share in the comparison period and the change in percentage points. The last column is named after that period, for example "November" or "The 30 days before", or "Earlier" when there is no comparison.

A high cache-read share means most input was billed at the cache-read price. Models without prompt caching show only fresh input.

## Notices and footer

- **Data is N hours old**: shown when the export is more than 26 hours old.
- **N models used tokens but logged $0: price likely missing in LiteLLM**: lists each model with its requests and tokens in the selected range. The page finds them itself: models whose summed spend is exactly $0 with tokens above 0.
- The footer repeats that excluded keys are left out, that spend is LiteLLM's calculated cost and not the invoice, that savings are estimates, and that all amounts are USD and all dates are UTC days.

## Model groups and reference prices

The page reads three model groups and a set of reference prices from the data's `meta` section. You set them with environment variables; see [configuration](configuration.md#dashboard-model-groups-and-reference-prices).

| Group | Default | Used for |
|---|---|---|
| Premium | `Claude`, names containing `claude` (so `us.anthropic.claude-...` counts too) | Low-cache rule, Caching insight, Models insight, the premium filter in the export. |
| Flagship | `Opus`, names containing `opus`, counted only within the premium family | Models insight and the "Use less" suggestion. |
| Savings | `open models`, names matching `deepseek\|glm\|qwen\|kimi\|minimax\|llama\|mistral\|gemma\|gpt-oss` | The Savings insight. |

The savings estimate is:

```text
(fresh input × input price + cache write × cache-write price
 + cache read × cache-read price + output × output price) ÷ 1,000,000
```

using the reference prices, minus what the savings models actually cost. It is an estimate: different tokenizers count the same text differently, and the defaults are placeholders, not a vendor's current prices.

## Single file or site folder

| | Single file | Site folder |
|---|---|---|
| Command | `litellm-lens export` (or `--out FILE`) | `litellm-lens export --site out/site` |
| Output | `out/dashboard.html` with the data inside | `index.html` and `data.json` |
| Open from disk | Yes | No: browsers block `fetch` of `data.json` from `file://` |
| Refresh | Rewrite the whole file | Replace `data.json` only |
| Good for | Your own machine, email, a shared drive | A web server, a bucket, a claude.ai artifact |

`--out` and `--site` can be combined: `litellm-lens export --out out/dashboard.html --site out/site` queries the database once and writes both, from the same data. This is what `scripts/refresh.sh` runs.

`--fragment` writes the page without `<html>`, `<head>` and `<body>` tags, which is the form a claude.ai artifact expects. Without it you get a complete HTML document.

The page works from phone width up, follows the system's light or dark setting, and can be used with the keyboard throughout.
