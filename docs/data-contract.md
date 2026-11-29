# Data contract

`litellm-lens export` builds one JSON document and puts it inside the page (`--out`), next to it as `data.json` (`--site`), or both from the same run. This page describes that document field by field. It is built by `build_data` in [`export.py`](../src/litellm_lens/export.py). The sample data from `--sample` (in [`sample.py`](../src/litellm_lens/sample.py)) has the same shape.

Use it if you want to feed the dashboard from another source, or read `data.json` from your own tools.

## Top level

| Field | Type | Meaning |
|---|---|---|
| `version` | integer | Shape version. Currently `1`. The page does not check it yet. |
| `generated_at` | string | When the export ran, UTC, `YYYY-MM-DDTHH:MM:SSZ`. The page uses it for "Data as of", the freshness check and the month-end projection. All queries of one export run in one read-only snapshot, so every field describes the database at the same moment. |
| `meta` | object | The settings the export used. See [meta](#meta). |
| `periods` | object | The date ranges. See [periods](#periods). |
| `summary` | object | Totals per period and grouping. See [summary](#summary). |
| `premium_by_user` | object | Per-user totals on premium models only. See [premium_by_user](#premium_by_user). |
| `daily` | array | One row per UTC day and model. See [daily](#daily). |
| `zero_cost_models` | object | Models that used tokens but logged $0, per period. See [zero_cost_models](#zero_cost_models). |

## `meta`

| Field | Type | Meaning |
|---|---|---|
| `source` | string | Always `litellm`. |
| `excluded_api_keys` | integer | How many API keys were left out (from `LITELLM_LENS_EXCLUDE_API_KEYS`). The keys themselves are not included. |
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
| `daily` | first day of last month | tomorrow, so today is included |

`this_month` runs to the end of the month even though the data stops at `generated_at`. The page treats the month as partial.

## Metric fields

Summary and daily rows share these fields:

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

## `summary`

`summary.this_month` and `summary.last_month` each hold five arrays: `user`, `team`, `key`, `model` and `provider`. Each row is `{ "key": string, ...metric fields }`, where `key` is the group's display name. The names follow the same rules as the [`spend_summary` tool](mcp-tools.md#spend_summary): user email, team alias, key alias (or a hashed-key prefix), model name and provider. Users, teams and keys are grouped by ID as well as name: when two different IDs share a name, each `key` ends with the first 8 characters of its ID, for example `Platform (a1b2c3d4)`.

Rows are sorted by `usd`, highest first. Every grouping adds up to the same totals for the period.

`team` reads a different LiteLLM table, which has no row for spend under a key with no team. The export adds that difference (user totals minus team totals, for every metric) as a row with `"key": "(no team)"`, sorted in with the others by `usd`, so the team view adds up to the same totals as the rest. The row appears only when there is a difference. The `spend_summary` tool does not add it.

## `premium_by_user`

`premium_by_user.this_month` and `premium_by_user.last_month` are arrays of user rows, like `summary.<period>.user`, but counting only models whose name matches the premium pattern. The dashboard's caching check uses them, because a cheap model with automatic caching can hide a user's uncached premium calls in their overall numbers.

## `daily`

An array of rows `{ "day": "YYYY-MM-DD", "model": string, ...metric fields }` covering `periods.daily`. Sorted by day, then by `usd` (highest first), then by model. Days with no traffic have no rows.

## `zero_cost_models`

`zero_cost_models.this_month` and `zero_cost_models.last_month` are arrays of `{ "model": string, "provider": string, "requests": integer, "tokens": integer }`, where `tokens` is input plus output. A model appears when it used tokens but its total spend for the period is exactly 0.

## Cleaning rules

The export cleans every `summary`, `premium_by_user` and `daily` row (`tidy` in `export.py`):

- Numbers with decimals are rounded to 6 places.
- Text values have surrounding spaces trimmed.
- A row with no spend, no input tokens and no output tokens is mostly failed requests (for example an unknown key or model name).
  - In `summary` and `premium_by_user`, all such rows are folded into one row with `"key": "(no tokens or cost)"`, zero tokens and spend, and the sum of their `requests`. Totals stay exact.
  - In `daily`, they are dropped.
- After cleaning, the `(no team)` row is added to `summary.<period>.team` (see [summary](#summary)).

`zero_cost_models` rows are not cleaned.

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
  "version": 1,
  "generated_at": "2026-11-29T06:00:00Z",
  "meta": {
    "source": "litellm",
    "excluded_api_keys": 1,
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
    "daily": { "start": "2026-10-01", "end": "2026-11-30" }
  },
  "summary": {
    "this_month": {
      "user": [
        { "key": "ana@example.com", "usd": 120.5, "input_tokens": 98000000, "cache_read_tokens": 86000000, "cache_write_tokens": 6000000, "output_tokens": 900000, "requests": 800 },
        { "key": "(no tokens or cost)", "usd": 0, "input_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 0, "requests": 3 }
      ],
      "team": [
        { "key": "Platform", "usd": 100.0, "input_tokens": 80000000, "cache_read_tokens": 70000000, "cache_write_tokens": 5000000, "output_tokens": 750000, "requests": 650 },
        { "key": "(no team)", "usd": 20.5, "input_tokens": 18000000, "cache_read_tokens": 16000000, "cache_write_tokens": 1000000, "output_tokens": 150000, "requests": 153 }
      ],
      "key": [],
      "model": [
        { "key": "claude-sonnet-5-5", "usd": 120.5, "input_tokens": 98000000, "cache_read_tokens": 86000000, "cache_write_tokens": 6000000, "output_tokens": 900000, "requests": 800 },
        { "key": "(no tokens or cost)", "usd": 0, "input_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 0, "requests": 3 }
      ],
      "provider": []
    },
    "last_month": { "user": [], "team": [], "key": [], "model": [], "provider": [] }
  },
  "premium_by_user": {
    "this_month": [
      { "key": "ana@example.com", "usd": 120.5, "input_tokens": 98000000, "cache_read_tokens": 86000000, "cache_write_tokens": 6000000, "output_tokens": 900000, "requests": 800 }
    ],
    "last_month": []
  },
  "daily": [
    { "day": "2026-11-28", "model": "claude-sonnet-5-5", "usd": 4.2, "input_tokens": 3400000, "cache_read_tokens": 3000000, "cache_write_tokens": 210000, "output_tokens": 31000, "requests": 28 }
  ],
  "zero_cost_models": { "this_month": [], "last_month": [] }
}
```

To see a full document, run:

```sh
litellm-lens export --sample --json out/sample.json
```
