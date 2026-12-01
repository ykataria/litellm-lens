# Configuration

litellm-lens reads its settings from environment variables. It also loads a `.env` file, but a variable that is already set in the environment always wins over the same variable in the file.

All settings are optional. With none set, the database connection falls back to the libpq defaults described below.

## Where settings come from

1. **`.env` file.** If `LITELLM_LENS_ENV_FILE` is set, that file is loaded. Otherwise litellm-lens loads `.env` from the current working directory, if there is one. Parent folders are not searched. Values from the file never replace variables that are already set.
2. **The environment.** Everything is then read from the environment.

If the file exists but cannot be read, litellm-lens stops with `error: cannot read <path>: <reason>`, for example `Permission denied`.

This applies to the CLI and the MCP server. The variables of `scripts/refresh.sh` are different: see [scripts and scheduling](#scripts-and-scheduling).

Copy the template to start:

```sh
cp .env.example .env
chmod 600 .env
```

`.env` is in `.gitignore`. Never commit it.

> **Watch out for variables already in your shell.** If your shell already sets any `PG*` variable (for example `PGHOST` for another project), that value wins over `.env`, and litellm-lens connects to the wrong database. Check with:
>
> ```sh
> env | grep -E '^(PG|LITELLM_LENS_)' | sed 's/=.*/=.../'
> ```
>
> This prints the names only, not the values. Unset anything you did not expect, or set `LITELLM_LENS_DATABASE_URL`, which takes precedence over the `PG*` variables.

## When changes take effect

- `litellm-lens export` and `litellm-lens verify` read the settings each time they run.
- `litellm-lens serve` reads them once and keeps them: over stdio on the first tool call, over HTTP when it starts. Restart the MCP server after you change `.env`. In Claude Code, restart the session or reconnect the server from `/mcp`.

## Database connection

The connection string is chosen in this order:

1. `LITELLM_LENS_DATABASE_URL`
2. Otherwise an empty connection string, so libpq applies its own defaults: `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSSLMODE`, `PGSERVICE` (with `pg_service.conf`), `~/.pgpass` and the rest of the [libpq environment variables](https://www.postgresql.org/docs/current/libpq-envars.html).

The generic `DATABASE_URL` is deliberately ignored. It is usually set for some other application (a web framework, a platform add-on), and following it would connect litellm-lens to that application's database.

Libpq variables still apply to anything a URL leaves out. For example, a URL without a password picks up the password from `PGPASSWORD` or `~/.pgpass`.

| Variable | Default | Example | Notes |
|---|---|---|---|
| `LITELLM_LENS_DATABASE_URL` | not set | `postgresql://litellm_lens_ro@db.example.internal:5432/litellm?sslmode=require` | A `postgresql://` URI or a `key=value` string such as `host=db.example.internal dbname=litellm user=litellm_lens_ro sslmode=require`. URL-encode special characters in a password, or leave the password out and use `~/.pgpass`. |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` | libpq defaults | `PGHOST=db.example.internal` | Used for anything `LITELLM_LENS_DATABASE_URL` does not set. No URL-encoding needed. Prefer `~/.pgpass` to `PGPASSWORD`. |
| `PGSSLMODE` | `prefer` (libpq); `.env.example` sets `require` | `require` | Use `require` or `verify-full` for any database that is not on your machine. `disable` or `prefer` only suit a database on this machine. See [database access](database-access.md#encrypt-the-connection). |
| `PGSERVICE` | not set | `litellm-lens` | Names a section in `~/.pg_service.conf`. |
| `LITELLM_LENS_CONNECT_TIMEOUT` | `10` | `5` | Seconds to wait for a connection. Whole number. `0` leaves it to libpq: `PGCONNECT_TIMEOUT` if set, otherwise no limit. |
| `LITELLM_LENS_STATEMENT_TIMEOUT` | `30` | `60` | Seconds a query may run before Postgres cancels it. Whole number. `0` turns it off, which you need behind PgBouncer in transaction mode. See [PgBouncer](database-access.md#pgbouncer-and-other-poolers). |

litellm-lens always connects with `application_name=litellm-lens`, so you can find its sessions in `pg_stat_activity`. Every query runs in a read-only transaction. The MCP server opens at most 4 connections at once, one per tool call in progress; the role from `sql/readonly_role.sql` allows 5.

## What the numbers include

| Variable | Default | Example | Notes |
|---|---|---|---|
| `LITELLM_LENS_SCHEMA` | `public` | `litellm` | The Postgres schema that holds the LiteLLM tables. Must be a plain identifier: letters, digits and underscores, not starting with a digit. If you change it, change `public` in [`sql/readonly_role.sql`](../sql/readonly_role.sql) too. |
| `LITELLM_LENS_EXCLUDE_API_KEYS` | `litellm-internal-health-check` | `litellm-internal-health-check,ci-pipeline-key` | Comma-separated values of the `api_key` column in the daily tables. Requests under these keys are left out of every number. See the notes below. |

Notes on `LITELLM_LENS_EXCLUDE_API_KEYS`:

- Setting it **replaces** the default. Keep `litellm-internal-health-check` in the list unless you want health checks counted.
- Setting it to an empty value (`LITELLM_LENS_EXCLUDE_API_KEYS=`) excludes nothing. This differs from the other variables, where an empty value means "use the default".
- For a real key, the daily tables store the hashed token (the same value as `LiteLLM_VerificationToken.token`), not the `sk-...` key you hand out.
- The dashboard data records only how many keys were excluded, not which ones.

Why health checks are excluded by default: [LiteLLM notes](litellm-notes.md#background-health-checks).

## Dashboard history

| Variable | Default | Example | Notes |
|---|---|---|---|
| `LITELLM_LENS_HISTORY_MONTHS` | `3` | `6` | Months before the current one that `litellm-lens export` includes, from 1 to 24. The dashboard's date picker can choose any range inside them. More months make `data.json` bigger: about 100 to 150 KB per month for a team of 15 people. The MCP tools are not affected. |

## Dashboard model groups and reference prices

These settings only change how the dashboard labels and judges models. They do not change the MCP tools.

| Variable | Default | Format |
|---|---|---|
| `LITELLM_LENS_PREMIUM_MODELS` | `Claude=claude` | `Label=regex` |
| `LITELLM_LENS_FLAGSHIP_MODELS` | `Opus=opus` | `Label=regex` |
| `LITELLM_LENS_SAVINGS_MODELS` | `open models=deepseek\|glm\|qwen\|kimi\|minimax\|llama\|mistral\|gemma\|gpt-oss` | `Label=regex` |
| `LITELLM_LENS_REFERENCE_PRICES` | `Claude Sonnet 5.5=2,2.5,0.1,10` | `Model name=input,cache_write,cache_read,output` |

What each group is for:

- **Premium**: the costly model family where prompt caching matters most. The caching check and the per-user premium data use it. The default `claude` matches anywhere in the name, so provider-prefixed names such as `us.anthropic.claude-...` (Bedrock) or `vertex_ai/claude-...` count too.
- **Flagship**: the most expensive tier within the premium family. The dashboard suggests using it less when it is over 40% of premium spend.
- **Savings**: cheaper models. The dashboard estimates what their tokens would have cost at the reference prices.
- **Reference prices**: USD per million tokens for fresh input, cache write, cache read and output, used for that estimate. The defaults are placeholders. Set them to the list prices of the model you would otherwise use.

Rules for the `Label=regex` values:

- The text before the first `=` is the label shown on the page. Everything after it is the pattern, so the pattern may contain `=`.
- Patterns match model names case-insensitively, anywhere in the name. Use `^` to anchor at the start.
- The same pattern runs in three regex engines: Python (to validate it), Postgres `~*` (the premium pattern, in the export query) and JavaScript (in the page). Keep to plain alternation, anchors and character classes, which mean the same in all three.
- A malformed value stops the export with an error such as `error: LITELLM_LENS_PREMIUM_MODELS must look like 'Label=regex', got 'claude'`.

Rules for `LITELLM_LENS_REFERENCE_PRICES`: exactly four finite, non-negative numbers after the `=`, in the order input, cache write, cache read, output. `nan`, `inf` and negative values are rejected.

Examples:

```sh
LITELLM_LENS_PREMIUM_MODELS='GPT-5=^gpt-5'
LITELLM_LENS_FLAGSHIP_MODELS='GPT-5 Pro=gpt-5-pro'
LITELLM_LENS_SAVINGS_MODELS='self-hosted=^(llama|qwen|mistral)'
LITELLM_LENS_REFERENCE_PRICES='GPT-5=1.25,1.25,0.125,10'
```

The prices above show the format only. Check your provider's current prices.

## HTTP transport

These apply only to `litellm-lens serve --transport http`. The server always checks the `Host` header, and the `Origin` header when a request has one, to block DNS-rebinding attacks. The check is on whatever address you bind with `--host`. A request with any other `Host` gets `421 Invalid Host header`; one with any other `Origin` gets `403 Invalid Origin header`.

| Variable | Default | Example | Notes |
|---|---|---|---|
| `LITELLM_LENS_ALLOWED_HOSTS` | `127.0.0.1:*,localhost:*,[::1]:*` | `mcp.example.com,mcp.example.com:*` | Comma-separated `Host` values to accept. A value ending in `:*` matches that host with any port; any other value must match exactly, so a host name sent without a port needs its own entry. |
| `LITELLM_LENS_ALLOWED_ORIGINS` | `http://127.0.0.1:*,http://localhost:*,http://[::1]:*` | `https://mcp.example.com` | Comma-separated `Origin` values to accept, scheme included, with the same `:*` rule. Requests without an `Origin` header, which most non-browser clients send, always pass. |

Setting either variable **replaces** its default. If you also call the server directly on the machine, add the localhost entries back, for example `LITELLM_LENS_ALLOWED_HOSTS=mcp.example.com,127.0.0.1:*,localhost:*`.

You need them behind a reverse proxy that forwards the public host name, and for Docker only if clients reach it by a name other than localhost. See [deployment](deployment.md#behind-a-reverse-proxy).

## Scripts and scheduling

The refresh script and the Docker setup read these variables. See [refresh and scheduling](refresh-and-scheduling.md) and [deployment](deployment.md#docker-compose).

The script reads its three variables from its process environment only. They are **not** read from `.env`, because the script itself does not load that file (only the `litellm-lens` command it runs does). Set them in the scheduler: `EnvironmentVariables` in the launchd plist, `Environment=` in the systemd service, or before the command in a crontab line.

| Variable | Used by | Default | Purpose |
|---|---|---|---|
| `LITELLM_LENS_BIN` | `scripts/refresh.sh` | the `litellm-lens` in the repo's `.venv` | Path to the `litellm-lens` command. |
| `LITELLM_LENS_LOG_DIR` | `scripts/refresh.sh` | `logs/` in the repo | Folder for `refresh.log`. |
| `LITELLM_LENS_SITE_DIR` | `scripts/refresh.sh` | not set | If set, the site folder is copied here after each refresh, for example a web server's document root. |
| `REFRESH_SECONDS` | `deploy/docker-compose.yml` | `3600` | Seconds between exports in the `refresh` container. |

## Tests

| Variable | Default | Purpose |
|---|---|---|
| `LITELLM_LENS_TEST_DATABASE_URL` | not set | A throwaway Postgres database for the integration tests. See [CONTRIBUTING](../CONTRIBUTING.md#tests). Never point it at your LiteLLM database. |
| `LITELLM_LENS_CHROME` | not set | Path to a Chrome or Chromium binary for the headless dashboard test, if it is not found automatically. |

## Full example

```sh
# .env
PGHOST=db.example.internal
PGPORT=5432
PGDATABASE=litellm
PGUSER=litellm_lens_ro
# PGPASSWORD lives in ~/.pgpass
PGSSLMODE=verify-full
PGSSLROOTCERT=/etc/ssl/certs/db-ca.pem

LITELLM_LENS_STATEMENT_TIMEOUT=60
LITELLM_LENS_REFERENCE_PRICES=Claude Sonnet 5.5=2,2.5,0.1,10
```
