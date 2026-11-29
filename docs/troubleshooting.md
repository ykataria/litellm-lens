# Troubleshooting

Find the message you see, then follow the steps. Error messages from litellm-lens never include the host name or the password.

## `cannot connect to the LiteLLM database: check the network and the connection settings`

litellm-lens could not open a connection. When Postgres gave a reason that names no host or address, the message includes it in brackets, for example:

| Message part | Meaning |
|---|---|
| `(password authentication failed for user "...")` | Wrong password, or the password is not where you think (`~/.pgpass` line, `PGPASSWORD`). |
| `(role "..." does not exist)` | Wrong `PGUSER`, or the role from `sql/readonly_role.sql` was not created. |
| `(database "..." does not exist)` | Wrong `PGDATABASE`. |
| `(role "..." is not permitted to log in)` | The role lacks `LOGIN`. |
| `(too many connections for role "...")` | The role's `CONNECTION LIMIT` (5) is used up, for example by several copies of the MCP server or a stuck `psql`. Check `pg_stat_activity` for `application_name = 'litellm-lens'`. |
| `(sorry, too many clients already)` | The server's own `max_connections` is used up. |

Without a reason in brackets:

1. Check which settings are in play. Variables already in your shell win over `.env`, and `.env` is read only from the folder you run the command in (or `LITELLM_LENS_ENV_FILE`):

   ```sh
   env | grep -E '^(PG|LITELLM_LENS_)' | sed 's/=.*/=.../'
   ```

   A stray `PGHOST` from another project is a common cause. The generic `DATABASE_URL` is ignored: set `LITELLM_LENS_DATABASE_URL` instead.
2. Try the same settings with `psql`. With libpq variables set:

   ```sh
   psql -c 'select 1'
   ```

   With a URL:

   ```sh
   psql "$LITELLM_LENS_DATABASE_URL" -c 'select 1'
   ```

   `psql` shows the real reason: a wrong password, `no pg_hba.conf entry`, a TLS error or a timeout.
3. If the server is remote, check the network path: VPN, security group, firewall, `pg_hba.conf`.
4. If you connect through PgBouncer, see [PgBouncer](#pgbouncer).
5. If the connection is just slow, raise `LITELLM_LENS_CONNECT_TIMEOUT` (seconds, default 10).

## `query failed: permission denied for table ...`

The login lacks a grant. Run Part B of [`sql/readonly_role.sql`](../sql/readonly_role.sql) as the table owner, then Part C as the login to check.

- `permission denied for table LiteLLM_DailyUserSpend` or `LiteLLM_DailyTeamSpend`: the table grant is missing.
- `permission denied for table LiteLLM_UserTable`, `LiteLLM_TeamTable` or `LiteLLM_VerificationToken`: a column grant is missing. The login needs `SELECT` on `user_id, user_email`, `team_id, team_alias` and `token, key_alias`.
- `permission denied for schema ...`: the login lacks `USAGE` on the schema, or `LITELLM_LENS_SCHEMA` names the wrong schema.

## `query failed: relation "public.LiteLLM_DailyUserSpend" does not exist`

- You are connected to the wrong database. See step 1 under [cannot connect](#cannot-connect-to-the-litellm-database-check-the-network-and-the-connection-settings).
- The tables are in another schema. Set `LITELLM_LENS_SCHEMA`.
- Your LiteLLM version may not have the daily spend tables. Check in `psql` with `\dt "LiteLLM_Daily*"`, and upgrade LiteLLM if they are missing.

A `query failed: column "..." does not exist` error means your LiteLLM version has the tables but not every column the queries use. See [check your LiteLLM version](database-access.md#check-your-litellm-version).

## `query failed: canceling statement due to statement timeout`

A query took longer than the statement timeout. Raise `LITELLM_LENS_STATEMENT_TIMEOUT` (seconds, default 30). The role created by `sql/readonly_role.sql` also has its own 30-second timeout; change it with `ALTER ROLE litellm_lens_ro SET statement_timeout = '60s';`.

## Empty results, or `FAIL no usage at all in this month or last month`

`litellm-lens verify` prints `no usage recorded` for a month with no rows and carries on. It fails only when both this month and last month are empty:

```text
FAIL no usage at all in this month or last month: check the excluded keys and the schema
```

The tools then return empty lists and the dashboard shows "No data".

- **New install.** LiteLLM writes the daily tables only for requests it handled after the tables existed. If your proxy, or its database logging, is new, last month may be empty. That is fine: `verify` passes as long as one month has usage.
- **Wrong database or schema.** Check which database you are connected to.
- **Everything excluded.** If `LITELLM_LENS_EXCLUDE_API_KEYS` lists the keys your users use, their requests are left out.
- **Wrong dates.** Ranges are `[start_date, end_date)` in UTC. `end_date` is not included.
- **LiteLLM is not writing spend.** Spend tracking needs the proxy's database connection. Check the proxy logs.

## A model shows $0 or "price likely missing"

LiteLLM has no price for that model. See [models that log $0](litellm-notes.md#models-that-log-0).

## PgBouncer

PgBouncer in transaction mode rejects the startup option litellm-lens uses to set the statement timeout. The connection fails with `cannot connect to the LiteLLM database`. Set:

```sh
LITELLM_LENS_STATEMENT_TIMEOUT=0
```

## Settings error

The export prints `error: ...` and exits with status 1. Over stdio, every MCP tool call fails with the same message. `serve --transport http` reads the settings when it starts, so it stops at once with the same `error: ...` line. Examples:

- `cannot read /path/to/.env: Permission denied`: the `.env` file (or `LITELLM_LENS_ENV_FILE`) exists but the user running the command cannot read it. Under systemd, see [refresh and scheduling](refresh-and-scheduling.md#linux-systemd-timer).
- `LITELLM_LENS_SCHEMA must be a plain identifier, got '...'`
- `LITELLM_LENS_STATEMENT_TIMEOUT must be a whole number, got '...'`
- `LITELLM_LENS_PREMIUM_MODELS must look like 'Label=regex', got '...'`
- `LITELLM_LENS_REFERENCE_PRICES must look like 'Model name=input,cache_write,cache_read,output' (USD per million tokens), got '...'`: also shown for `nan`, `inf` or a negative price.

Fix the value; see [configuration](configuration.md). `--sample` reads the settings too, so a bad value fails it as well.

## Claude Code does not show the tools

- Start Claude Code in the repository folder, so it finds `.mcp.json`, and approve the `litellm-lens` project server when asked.
- Run `/mcp` to see the server's status.
- `.mcp.json` runs `.venv/bin/litellm-lens`. Create the virtual environment at `.venv` and run `pip install -e .` in it.
- The server reads settings on the first tool call and keeps them. After changing `.env`, reconnect the server from `/mcp` or restart Claude Code.

## The dashboard data is old

The page says "Data is N hours old" or the "Data is fresh" check fails after 26 hours.

- Check that the scheduler is running. See [refresh and scheduling](refresh-and-scheduling.md).
- Read `logs/refresh.log` for errors from the last run.
- If you serve a site folder, check that the new `data.json` reached the web server, and that nothing caches it. The page asks for `data.json` with `cache: 'no-store'`, but a CDN in front can still serve an old copy.

"Usage is being recorded" fails when no requests appear in the last 3 days before the export. If the export is current, LiteLLM has stopped writing spend, or nobody used the proxy.

## "No data to show" when opening `index.html` from disk

The full message is: "This page loads data.json from its own folder, and that failed (...). Run "litellm-lens export" to build a page with the data inside it."

Browsers do not let a page opened from `file://` load `data.json`. Either:

- open the single-file dashboard instead: `litellm-lens export`, then open `out/dashboard.html`, or
- serve the folder over HTTP:

  ```sh
  python3 -m http.server --directory out/site 8080
  ```

  and open `http://127.0.0.1:8080/`.

"The data block could not be read" means the JSON inside a single-file page is broken, usually from a manual edit. Export it again.

## "The dashboard could not be drawn"

The status line at the top of the page shows this, with the error under it, when the page loaded the data but failed while drawing it. That usually means the data does not have the shape in the [data contract](data-contract.md), for example a `data.json` written by another tool or edited by hand. Export it again with `litellm-lens export`. If it still happens with a fresh export, open an issue with the error text (not the data).

## The Ask box is unavailable

Read the note under the box:

- **"Asking Claude works when this page is opened on claude.ai."** The box works only in a claude.ai artifact. See [deployment](deployment.md#claudeai-artifact).
- **"Asking Claude isn't available in this view."** The view does not offer the capability. Open the artifact itself on claude.ai.
- **"Asking Claude is turned off for this page."** You declined permission. Allow it from the page's permissions.
- **"Claude isn't available for this account."** The viewer's claude.ai account cannot use the capability. Another viewer, or an account with access, can ask.
- **"Asking Claude isn't available on this version of the page."** The artifact was published without the `sample` capability. Republish it with the create prompt, or with `capabilities` = `{"sample": {}}`.

Messages under an answer:

- **"Too many questions right now, or your Claude usage limit was reached."** Wait and try again.
- **"Your session has expired. Sign in again, then ask."** Sign in to claude.ai again.
- **"The data is too large to send with this question."** The data document is too big for one request. This can happen with very many users or keys.
- **"The answer was cut short. Ask for less at a time."** The answer hit its length limit.

## HTTP MCP server returns `421 Invalid Host header` or `403 Invalid Origin header`

The HTTP server always checks two headers against DNS rebinding, whatever address it listens on (including `0.0.0.0` in Docker):

- `Host` must be in `LITELLM_LENS_ALLOWED_HOSTS`. By default that is `127.0.0.1`, `localhost` or `[::1]`, each with any port. A reverse proxy that forwards the public host name gets `421 Invalid Host header`.
- `Origin`, if present, must be in `LITELLM_LENS_ALLOWED_ORIGINS`. By default that is `http://` on one of those hosts. A request with any other `Origin`, for example from a browser-based client, gets `403 Invalid Origin header`.

Fixes:

- Behind a reverse proxy, set the public host name, comma-separated, for example `LITELLM_LENS_ALLOWED_HOSTS=mcp.example.com,mcp.example.com:*`. Add `LITELLM_LENS_ALLOWED_ORIGINS=https://mcp.example.com` if browsers call it. Or make the proxy send the upstream address (`127.0.0.1:8000`) as `Host`.
- Setting either variable replaces the localhost default. If direct calls on the machine now get `421`, add `127.0.0.1:*,localhost:*` to the list.
- Restart the server after the change: it reads its settings when it starts.

See [deployment](deployment.md#host-and-origin-checks).
