# MCP tools

`litellm-lens serve` runs an MCP server named `litellm-lens` with three read-only tools. It reports the package version (for example `0.1.0`) as its server version. None of the tools accepts SQL. Every argument is validated and passed to Postgres as a bound parameter.

All three tools carry the MCP annotations read-only, non-destructive and idempotent, so clients that honour annotations know the tools change nothing.

## Rules that apply to every tool

- **Dates** are `YYYY-MM-DD` strings for UTC days. LiteLLM writes one row per UTC day.
- **Ranges are half-open**: `[start_date, end_date)`. The start day is included and the end day is not. For all of November 2026, pass `start_date=2026-11-01` and `end_date=2026-12-01`.
- `end_date` must be after `start_date`.
- **Amounts** are USD as LiteLLM calculates them from its price table. They are not your provider's invoice.
- **`input_tokens` already includes `cache_read_tokens` and `cache_write_tokens`.** Fresh (uncached) input is `input_tokens - cache_read_tokens - cache_write_tokens`.
- **Excluded keys**: rows whose `api_key` is in `LITELLM_LENS_EXCLUDE_API_KEYS` (by default LiteLLM's health-check key) are left out. See [configuration](configuration.md#what-the-numbers-include).
- **`model_pattern`**, where accepted, is a case-insensitive regular expression matched anywhere in the model name with Postgres `~*`. `claude` matches every name that contains "claude", including provider-prefixed ones such as `us.anthropic.claude-...`; `^claude` matches only names that start with it. A blank value means no filter. It must be at most 500 characters and must compile as a Python regular expression.
- **Rows are returned as stored.** The tools do not round amounts or fold rows with no tokens or cost. The dashboard export does both; see the [data contract](data-contract.md#cleaning-rules).
- **Concurrent calls.** Each call opens its own read-only connection. The server runs at most 4 at once and makes further calls wait, so it stays under the read-only role's limit of 5 connections.
- A number can be `null` if LiteLLM stored no value in that column for any row in the group. Treat `null` as 0.

The server also sends these instructions to the client:

> Read-only spend aggregates from a LiteLLM proxy's daily spend tables. Amounts are USD as LiteLLM calculates them; dates are UTC days and every range is [start_date, end_date). input_tokens already includes cache_read_tokens and cache_write_tokens.

## `spend_summary`

Total spend, tokens and requests for a period, grouped one way, biggest spender first.

### Arguments

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `start_date` | string | yes | | First day, `YYYY-MM-DD`. |
| `end_date` | string | yes | | Day after the last day, `YYYY-MM-DD`. |
| `group_by` | string | no | `user` | One of `user`, `team`, `key`, `model`, `provider`. |
| `model_pattern` | string | no | none | Case-insensitive regex on the model name. |

### Returned rows

| Field | Type | Meaning |
|---|---|---|
| `key` | string | The group's name. See the table below. |
| `usd` | number | Spend in USD. |
| `input_tokens` | integer | Prompt tokens, including cache reads and cache writes. |
| `cache_read_tokens` | integer | Tokens read from the prompt cache. |
| `cache_write_tokens` | integer | Tokens written to the prompt cache. |
| `output_tokens` | integer | Completion tokens. |
| `requests` | integer | Requests, including failed ones. |

Rows are sorted by `usd`, highest first, then by `key`.

For `user`, `team` and `key`, rows are grouped by the ID as well as the display name, because LiteLLM does not keep names unique. When two different IDs share a name, each row's `key` gets the first 8 characters of its ID in brackets, for example `Platform (a1b2c3d4)`, so the rows stay apart.

How `key` is filled in for each grouping:

| `group_by` | Table read | `key` is | Fallback |
|---|---|---|---|
| `user` | `LiteLLM_DailyUserSpend` | the user's `user_email` | the `user_id`, then `unassigned` |
| `team` | `LiteLLM_DailyTeamSpend` | the team's `team_alias` | the `team_id`, then `unassigned` |
| `key` | `LiteLLM_DailyUserSpend` | the key's `key_alias` | the first 10 characters of the hashed key followed by `...`, then `no key` |
| `model` | `LiteLLM_DailyUserSpend` | the model name | `unknown` |
| `provider` | `LiteLLM_DailyUserSpend` | `custom_llm_provider` | `unknown` |

Team totals come from a different table from the other groupings, and can be **lower**. LiteLLM writes no team row for a request whose key has no team, so that spend is in the user, key, model and provider totals but not in the team rows. This tool returns no row for it. The dashboard export adds a `(no team)` row for the difference (see the [data contract](data-contract.md#summary)); `spend_summary` with `group_by=team` does not.

### Example

Call:

```json
{
  "start_date": "2026-11-01",
  "end_date": "2026-12-01",
  "group_by": "model",
  "model_pattern": "claude"
}
```

Result (invented numbers):

```json
[
  {
    "key": "claude-sonnet-5-5",
    "usd": 812.40,
    "input_tokens": 905000000,
    "cache_read_tokens": 790000000,
    "cache_write_tokens": 71000000,
    "output_tokens": 9800000,
    "requests": 6120
  },
  {
    "key": "claude-haiku-5-5",
    "usd": 21.37,
    "input_tokens": 52000000,
    "cache_read_tokens": 41000000,
    "cache_write_tokens": 2600000,
    "output_tokens": 900000,
    "requests": 1300
  }
]
```

## `daily_spend`

Spend, tokens and requests per UTC day and model. It reads `LiteLLM_DailyUserSpend`.

### Arguments

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `start_date` | string | yes | | First day, `YYYY-MM-DD`. |
| `end_date` | string | yes | | Day after the last day, `YYYY-MM-DD`. |
| `model_pattern` | string | no | none | Case-insensitive regex on the model name. |

### Returned rows

| Field | Type | Meaning |
|---|---|---|
| `day` | string | UTC day, `YYYY-MM-DD`. |
| `model` | string | Model name, or `unknown`. |
| `usd`, `input_tokens`, `cache_read_tokens`, `cache_write_tokens`, `output_tokens`, `requests` | | As in `spend_summary`. |

Rows are sorted by day, then by `usd` (highest first), then by model. Days with no traffic have no rows.

### Example

```json
{ "start_date": "2026-11-23", "end_date": "2026-11-30" }
```

```json
[
  {
    "day": "2026-11-23",
    "model": "claude-sonnet-5-5",
    "usd": 31.02,
    "input_tokens": 34100000,
    "cache_read_tokens": 30000000,
    "cache_write_tokens": 2700000,
    "output_tokens": 380000,
    "requests": 228
  }
]
```

## `zero_cost_models`

Models that used tokens but logged $0 in the period. A row here usually means LiteLLM has no price for that model, so its cost is missing from every total. See [LiteLLM notes](litellm-notes.md#models-that-log-0).

### Arguments

| Name | Type | Required | Description |
|---|---|---|---|
| `start_date` | string | yes | First day, `YYYY-MM-DD`. |
| `end_date` | string | yes | Day after the last day, `YYYY-MM-DD`. |

### Returned rows

| Field | Type | Meaning |
|---|---|---|
| `model` | string | Model name as LiteLLM logged it. |
| `provider` | string | `custom_llm_provider`, or `unknown`. |
| `requests` | integer | Requests in the period. |
| `tokens` | integer | Input plus output tokens. |

Rows are sorted by `tokens`, highest first. An empty list means every model that used tokens has a cost.

### Example

```json
{ "start_date": "2026-11-01", "end_date": "2026-12-01" }
```

```json
[
  { "model": "gemini-3.8-flash", "provider": "gemini", "requests": 14, "tokens": 120400 }
]
```

## Errors

A failed call returns an MCP tool error whose text is one of the messages below. The messages never include the host name or credentials.

| Message | Cause |
|---|---|
| `dates must be YYYY-MM-DD: ...` | A date is missing or not in ISO format. |
| `end_date must be after start_date (the range is [start_date, end_date))` | The range is empty or reversed. |
| `group_by must be one of: user, team, key, model, provider` | Unknown grouping. |
| `model_pattern must be at most 500 characters` | Pattern too long. |
| `model_pattern is not a valid regular expression: ...` | Pattern does not compile. |
| `cannot connect to the LiteLLM database: check the network and the connection settings` | Network, credentials, TLS or a pooler rejected the connection. When Postgres gave a reason that names no host, it appears in brackets after `database`, for example `(too many connections for role "litellm_lens_ro")` or `(password authentication failed for user "litellm_lens_ro")`. |
| `query failed: ...` | Postgres rejected the query. The rest is Postgres's own message, for example `permission denied for table LiteLLM_DailyUserSpend` or `canceling statement due to statement timeout`. |
| `LITELLM_LENS_... must ...` | A setting has an invalid value. See [configuration](configuration.md). |

For fixes, see [troubleshooting](troubleshooting.md).

## Connecting a client

### Claude Code (stdio)

The repository's [`.mcp.json`](../.mcp.json) starts the server from the project's virtual environment:

```json
{
  "mcpServers": {
    "litellm-lens": {
      "command": ".venv/bin/litellm-lens",
      "args": ["serve"]
    }
  }
}
```

Start Claude Code in the repository folder and approve the `litellm-lens` project server when asked. Run `/mcp` to check that it is connected. The path assumes the virtual environment is at `.venv` in the repository root. On Windows, use `.venv\Scripts\litellm-lens.exe` (written `.venv\\Scripts\\litellm-lens.exe` inside the JSON).

To use the tools from another folder, add the server with an absolute path:

```sh
claude mcp add litellm-lens -- /path/to/litellm-lens/.venv/bin/litellm-lens serve
```

Settings come from the environment Claude Code starts the server with, plus `.env` in the server's working directory (parent folders are not searched). From another folder there is usually no `.env` there, so set `LITELLM_LENS_ENV_FILE` to the file you want:

```sh
claude mcp add litellm-lens -e LITELLM_LENS_ENV_FILE=/path/to/litellm-lens/.env \
  -- /path/to/litellm-lens/.venv/bin/litellm-lens serve
```

### Other clients over HTTP

```sh
litellm-lens serve --transport http --host 127.0.0.1 --port 8000
```

The endpoint is `http://127.0.0.1:8000/mcp` (MCP streamable HTTP). The server has **no authentication**. Keep it on localhost or a VPN, or put it behind an authenticating reverse proxy. It always checks the `Host` and `Origin` headers and by default accepts only localhost; behind a proxy, set `LITELLM_LENS_ALLOWED_HOSTS`. See [deployment](deployment.md#mcp-server-over-http).

### Check every tool

```sh
litellm-lens verify
```

This starts the server over stdio, as a client would, and calls every tool for this month and last month. It prints the totals, the top users, teams and models, and any zero-cost models, then `OK: every tool answered for both months.` A month with no rows prints `no usage recorded` and does not fail the check. It exits with status 1 and a `FAIL ...` line if a tool returns an error, or if both months have no rows.

## Example questions for Claude

- "What did we spend on Claude models last month, by team?"
- "Which users have a cache-read share under 50% on Claude this month?"
- "Show daily spend for the last 14 days and tell me which model drove the peak."
- "Are any models missing a price?"
