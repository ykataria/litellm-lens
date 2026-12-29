# Data contract

`litellm-lens export` builds one JSON document and puts it inside the page (`--out`), next to it as `data.json` (`--site`), or both from the same run. This page describes that document field by field. It is built by `build_data` in [`export.py`](../src/litellm_lens/export.py). The sample data from `--sample` (in [`sample.py`](../src/litellm_lens/sample.py)) has the same shape.

Use it if you want to feed the dashboard from another source, or read `data.json` from your own tools.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `version` | integer | Shape version. Currently `2`. The page does not read this field. It stops with "This data is in the old format (version 1)" when it finds the old shape (`daily` as an array, or a `summary` field). |
| `generated_at` | string | When the export ran, UTC, `YYYY-MM-DDTHH:MM:SSZ`. The page uses it for "Data as of", the freshness check and the month-end projection. All queries of one export run in one read-only snapshot, so every field describes the database at the same moment. |
| `meta` | object | The settings the export used. See [meta](#meta). |
| `periods` | object | The date ranges. See [periods](#periods). |
| `daily` | object | One row per UTC day and group, for five groupings. See [daily](#daily). |
| `premium_daily_by_user` | array | The same rows per user, on premium models only. See [premium_daily_by_user](#premium_daily_by_user). |
| `user_model_daily` | array | Optional. One row per UTC day, user and model. See [user_model_daily](#user_model_daily). |

## `meta`

| Field | Type | Meaning |
|---|---|---|
| `source` | string | Always `litellm`. |
| `excluded_api_keys` | integer | How many API keys were left out (from `LITELLM_LENS_EXCLUDE_API_KEYS`). The keys themselves are not included. |
| `history_months` | integer | How many whole months before the current month the data reaches back, from `LITELLM_LENS_HISTORY_MONTHS`. Default 3, allowed 1 to 24. |
| `model_groups.premium` | object | `{ "label": string, "pattern": string }` from `LITELLM_LENS_PREMIUM_MODELS`. |
| `model_groups.flagship` | object | Same, from `LITELLM_LENS_FLAGSHIP_MODELS`. |
| `model_groups.savings` | object | Same, from `LITELLM_LENS_SAVINGS_MODELS`. |
| `reference_prices` | object | `{ "model": string, "input": number, "cache_write": number, "cache_read": number, "output": number }`, USD per million tokens, from `LITELLM_LENS_REFERENCE_PRICES`. |
| `sample` | boolean | Present and `true` only in sample data. The page then says every name and number is invented. |

## `periods`

Each period is `{ "start": "YYYY-MM-DD", "end": "YYYY-MM-DD" }`, half-open: `start` is included, `end` is not. All are computed from the UTC date of `generated_at`.

| Period | Start | End |
|---|---|---|
| `this_month` | first day of the current month | first day of next month |
| `last_month` | first day of last month | first day of the current month |
| `history` | first day of the month `history_months` months before the current month | tomorrow, so today is included |

`history` is the range every row in `daily` and `premium_daily_by_user` falls in. With the default of 3 months and a `generated_at` in November 2026, it starts on 1 August 2026. `this_month` runs to the end of the month even though the data stops at `generated_at`. The page treats the month as partial.

## Metric fields

Every row in `daily` and `premium_daily_by_user` has these fields:

| Field | Type | Meaning |
|---|---|---|
| `usd` | number | Spend in USD as LiteLLM calculated it, rounded to 6 decimal places. |
| `input_tokens` | integer | Prompt tokens. **Includes** cache reads and cache writes. |
| `cache_read_tokens` | integer | Tokens read from the prompt cache. |
| `cache_write_tokens` | integer | Tokens written to the prompt cache. |
| `output_tokens` | integer | Completion tokens. |
| `requests` | integer | Requests, including failed ones. |

Derived values the page computes:

- Fresh input = `input_tokens - cache_read_tokens - cache_write_tokens`
- Cache-read share = `cache_read_tokens / input_tokens`
- Total tokens = `input_tokens + output_tokens`
- Cost per request = `usd / requests`

## `daily`

`daily` holds five arrays: `user`, `team`, `key`, `model` and `provider`. Each row is `{ "day": "YYYY-MM-DD", "key": string, ...metric fields }`: one row per UTC day and group, covering `periods.history`. `key` is the group's display name. The names follow the same rules as the [`spend_summary` tool](mcp-tools.md#spend_summary): user email, team alias, key alias (or a hashed-key prefix), model name and provider. Users, teams and keys are grouped by ID as well as name: when two different IDs share a name, each `key` ends with the first 8 characters of its ID, for example `Platform (a1b2c3d4)`. The names are worked out over the whole history, so a group has the same `key` on every day.

Rows are sorted by `day`, then by `usd`, highest first. Days with no traffic have no rows. The page adds up the rows inside any date range, and for any range every grouping adds up to the same totals.

`team` reads a different LiteLLM table, which has no row for spend under a key with no team. The export adds that difference for each day (user totals minus team totals, for every metric) as a row with `"key": "(no team)"`, sorted into that day by `usd`, so the team view adds up to the same totals as the rest. A day gets the row only when the difference is positive beyond rounding noise. The `spend_summary` tool does not add it.

## `premium_daily_by_user`

An array of rows in the same form as `daily.user`, but counting only models whose name matches the premium pattern. The dashboard's caching check uses them, because a cheap model with automatic caching can hide a user's uncached premium calls in their overall numbers.

## `user_model_daily`

An array of rows `{ "day": "YYYY-MM-DD", "user": string, "model": string, ...metric fields }`: one row per UTC day, user and model, covering `periods.history`. `user` uses the exact same display-name and duplicate-ID disambiguation rules as `daily.user`, and `model` matches `daily.model`. The dashboard uses it for expandable user-by-model and model-by-user breakdowns, the Users tab model-mix bar and model filter, flagship-driver insights, and the Ask box. Each user keeps their 10 models with the most spend (then tokens) per month; the rest are summed per day into one row with `"model": "(other models)"`, so newly enabled models are not crowded out by retired models from earlier months, every user's totals stay exact, and the array stays at most 11 rows per user and day. It is optional: older data files without it continue to render without the per-user model breakdown.

## Cleaning rules

The export cleans every row of `daily`, `premium_daily_by_user` and `user_model_daily` (`tidy` in `export.py`, then `cap_models` for `user_model_daily`):

- Numbers with decimals are rounded to 6 places.
- Text values have surrounding spaces trimmed.
- A row with no spend, no input tokens and no output tokens is mostly failed requests (for example an unknown key or model name). All such rows of one day, in one grouping, are folded into one row with `"key": "(no tokens or cost)"` (or `"user": "(no tokens or cost)"` and `"model": "(no tokens or cost)"` in `user_model_daily`), zero tokens and spend, and the sum of their `requests`. Totals stay exact. This applies to every grouping, including `model`.
- A row without a `key` is dropped. The export does not produce any.
- After cleaning, the `(no team)` rows are added to `daily.team` (see [daily](#daily)).

Models that used tokens but logged $0 are not exported. The page finds them in the selected date range: a model whose summed `usd` is exactly 0 while its tokens are above 0.

## Encoding

- The JSON is compact, with one row per line so diffs stay readable.
- Every `<` is written as the JSON escape `\u003c`, so the JSON is safe inside a `<script>` element.
- `NaN` and infinite numbers are never written.
- Each file is written to a temporary file in the same folder and then renamed into place, so a reader never sees half a file.
- Inside a single-file dashboard, the JSON sits in `<script type="application/json" id="spend-data">`. In a site folder that block holds `null`, and the page loads `data.json` from its own folder with `cache: 'no-store'`.

The page is forgiving: a missing field counts as zero or empty, and a section with no rows shows "No data".

## Example

A cut-down document with invented values:

```json
{
  "version": 2,
  "generated_at": "2026-11-29T06:00:00Z",
  "meta": {
    "source": "litellm",
    "excluded_api_keys": 1,
    "history_months": 3,
    "model_groups": {
      "premium": { "label": "Claude", "pattern": "claude" },
      "flagship": { "label": "Opus", "pattern": "opus" },
      "savings": { "label": "open models", "pattern": "deepseek|glm|qwen|kimi|minimax|llama|mistral|gemma|gpt-oss" }
    },
    "reference_prices": { "model": "Claude Sonnet 5.5", "input": 2.0, "cache_write": 2.5, "cache_read": 0.1, "output": 10.0 }
  },
  "periods": {
    "this_month": { "start": "2026-11-01", "end": "2026-12-01" },
    "last_month": { "start": "2026-10-01", "end": "2026-11-01" },
    "history": { "start": "2026-08-01", "end": "2026-11-30" }
  },
  "daily": {
    "user": [
      { "day": "2026-11-28", "key": "ana@example.com", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 },
      { "day": "2026-11-28", "key": "(no tokens or cost)", "usd": 0, "input_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 0, "requests": 1 }
    ],
    "team": [
      { "day": "2026-11-28", "key": "Platform", "usd": 3.5, "input_tokens": 2800000, "cache_read_tokens": 2500000, "cache_write_tokens": 170000, "output_tokens": 26000, "requests": 23 },
      { "day": "2026-11-28", "key": "(no team)", "usd": 0.7, "input_tokens": 600000, "cache_read_tokens": 500000, "cache_write_tokens": 40000, "output_tokens": 5000, "requests": 5 }
    ],
    "key": [
      { "day": "2026-11-28", "key": "ana-laptop", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 }
    ],
    "model": [
      { "day": "2026-11-28", "key": "claude-sonnet-5-5", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 },
      { "day": "2026-11-28", "key": "(no tokens or cost)", "usd": 0, "input_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 0, "requests": 1 }
    ],
    "provider": [
      { "day": "2026-11-28", "key": "anthropic", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 }
    ]
  },
  "premium_daily_by_user": [
    { "day": "2026-11-28", "key": "ana@example.com", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 }
  ],
  "user_model_daily": [
    { "day": "2026-11-28", "user": "ana@example.com", "model": "claude-sonnet-5-5", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 }
  ]
}
```

To see a full document, run:

```sh
litellm-lens export --sample --json out/sample.json
```
