# Database access

litellm-lens reads LiteLLM's Postgres database and never writes to it. This page covers which tables it reads, how to give it a login that can only do that, and how to connect safely from a laptop or a server.

## What it reads

| Table | Columns | Why |
|---|---|---|
| `LiteLLM_DailyUserSpend` | `date`, `user_id`, `api_key`, `model`, `custom_llm_provider`, `spend`, `prompt_tokens`, `completion_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `api_requests` | Spend, tokens and requests per day, user, API key and model. |
| `LiteLLM_DailyTeamSpend` | `date`, `team_id`, `api_key`, `model`, `spend`, `prompt_tokens`, `completion_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `api_requests` | The same per team. |
| `LiteLLM_UserTable` | `user_id`, `user_email` | To show users by email. LiteLLM user IDs are often UUIDs. |
| `LiteLLM_TeamTable` | `team_id`, `team_alias` | To show teams by name. |
| `LiteLLM_VerificationToken` | `token`, `key_alias` | To show API keys by alias. |

The role grants `SELECT` on the whole of the two daily tables, which hold only counts and costs, and only the listed columns of the other three.

### Check your LiteLLM version

litellm-lens needs a LiteLLM version whose Postgres schema has `LiteLLM_DailyUserSpend` and `LiteLLM_DailyTeamSpend` with the columns above. To check, run these two queries in `psql` against the LiteLLM database (add your schema name if it is not `public`). Each returns no rows when every column exists, and fails with `column "..." does not exist` or `relation "..." does not exist` otherwise:

```sql
SELECT date, user_id, api_key, model, custom_llm_provider, spend, prompt_tokens, completion_tokens, cache_read_input_tokens, cache_creation_input_tokens, api_requests FROM "LiteLLM_DailyUserSpend" LIMIT 0;
SELECT date, team_id, api_key, model, spend, prompt_tokens, completion_tokens, cache_read_input_tokens, cache_creation_input_tokens, api_requests FROM "LiteLLM_DailyTeamSpend" LIMIT 0;
```

If they fail, upgrade LiteLLM. `litellm-lens verify` runs the real queries and fails the same way.

### Why the daily tables and not `LiteLLM_SpendLogs`

- **No content.** The daily tables hold counts and costs only. `LiteLLM_SpendLogs` can hold prompts, responses and request metadata.
- **They last.** LiteLLM can purge `LiteLLM_SpendLogs` after `maximum_spend_logs_retention_period`. The daily aggregates are not purged by that setting, so last month's numbers stay complete.
- **They are small.** One row per day, user or team, key and model, so queries are fast.

## Read-only, enforced three ways

1. **Role grants.** A dedicated login that can only `SELECT` the tables and columns above. This is the real boundary.
2. **Read-only transactions and a statement timeout.** Every connection is set read-only, and each query runs with a statement timeout (30 seconds by default). An export runs all its queries in one read-only `REPEATABLE READ` transaction, so every view sees the same data even while LiteLLM keeps writing.
3. **No free-form SQL.** The MCP tools take dates, a grouping from a fixed list and an optional model regex. Every value is a bound parameter. There is no tool that runs SQL you supply.

## Create the read-only role

[`sql/readonly_role.sql`](../sql/readonly_role.sql) creates a login called `litellm_lens_ro`.

1. Open the file and replace `<litellm database>`. If the LiteLLM tables are not in the `public` schema, replace `public` throughout and set `LITELLM_LENS_SCHEMA`.
2. Connect to the LiteLLM database and run **Part A1** as a role that can create roles (`CREATEROLE`), such as your admin user. It creates the login without a password, with:
   - `default_transaction_read_only = on`,
   - `statement_timeout = '30s'`,
   - `CONNECTION LIMIT 5`.
3. In the same `psql` session, set the password with `psql`'s `\password` command. It prompts for the password and sends it hashed, so it never appears in your shell history, the `psql` history or the server log:

   ```text
   \password litellm_lens_ro
   ```

   Generate a password with, for example, `openssl rand -base64 32`.
4. Run **Part A2** as the owner of the database and of the schema, or a superuser. `GRANT CONNECT ON DATABASE` and `GRANT USAGE ON SCHEMA` need the owner (or a role the owner gave the right to grant); `CREATEROLE` alone is not enough. On many setups the user LiteLLM connects as owns both.
5. Run **Part B** as the owner of the LiteLLM tables (usually the user LiteLLM connects as) or a superuser. It grants:
   - `SELECT` on the two daily tables,
   - column-level `SELECT` on the ID and name columns of the user, team and key tables.
6. Connect **as `litellm_lens_ro`** and run **Part C**. Expect `t, t, t, f, f, f`: the login can read the daily tables and user emails, and cannot read password hashes, key metadata or `LiteLLM_SpendLogs`.

For example, open `psql` as the admin for Part A1 and `\password`:

```sh
psql "host=db.example.internal dbname=litellm user=admin sslmode=require"
```

If the admin does not own the database, schema and tables, connect again as the owner (for example the LiteLLM user) for Parts A2 and B.

Then check Part C as the new login:

```sh
psql "host=db.example.internal dbname=litellm user=litellm_lens_ro sslmode=require"
```

Do not run the whole file in one session. Part C only means something when you are connected as `litellm_lens_ro`.

The file also has commented-out statements to rotate the password and to remove the role and every grant.

### Rotate the password

As a role with `CREATEROLE`, in `psql`:

```text
\password litellm_lens_ro
```

Then update wherever the password lives (`~/.pgpass`, the secret store) before the next scheduled run. Rotate when someone with access leaves, and on your usual schedule.

## Connect

litellm-lens uses libpq, so every standard way of connecting works. It picks the first of:

1. `LITELLM_LENS_DATABASE_URL`
2. The libpq environment: `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSSLMODE`, `PGSERVICE` with `pg_service.conf`, and `~/.pgpass`.

It loads `.env` from the current folder first, but real environment variables win. A `PGHOST` already in your shell for another project takes precedence over `.env`. The generic `DATABASE_URL` is ignored, because it usually belongs to another application. See [configuration](configuration.md#where-settings-come-from) to check.

### Option A: libpq variables in `.env`

```sh
PGHOST=db.example.internal
PGPORT=5432
PGDATABASE=litellm
PGUSER=litellm_lens_ro
PGSSLMODE=require
```

Keep the password out of the file and in `~/.pgpass` (next section).

### Option B: one URL

```sh
LITELLM_LENS_DATABASE_URL=postgresql://litellm_lens_ro@db.example.internal:5432/litellm?sslmode=require
```

If you put a password in the URL, URL-encode special characters (`@` becomes `%40`, `/` becomes `%2F`, and so on).

### Option C: a service file

`~/.pg_service.conf`:

```ini
[litellm-lens]
host=db.example.internal
port=5432
dbname=litellm
user=litellm_lens_ro
sslmode=verify-full
sslrootcert=/etc/ssl/certs/db-ca.pem
```

Then set only `PGSERVICE=litellm-lens`.

### Where to keep the password

Prefer, in order:

1. **A secrets manager** on a server, injected as `PGPASSWORD` at run time (see [connecting from a server](#connecting-from-a-server)).
2. **`~/.pgpass`** on a workstation. One line per database, and the file must be private:

   ```sh
   echo 'db.example.internal:5432:litellm:litellm_lens_ro:REPLACE_ME' >> ~/.pgpass
   chmod 600 ~/.pgpass
   ```

3. **`PGPASSWORD` in `.env`**, with `chmod 600 .env`. Acceptable for a quick start.

Avoid exporting the password in your shell profile, where every program you run can read it.

### Encrypt the connection

For any database that is not on your own machine, use TLS:

| `PGSSLMODE` | What it does |
|---|---|
| `require` | Encrypts, but does not check the server's certificate. The minimum for a remote database. |
| `verify-full` | Encrypts and checks the certificate and host name. Use it when you have the CA certificate (`PGSSLROOTCERT`). |

`.env.example` ships with `PGSSLMODE=require`. Keep it, or move up to `verify-full`, for any database that is not on this machine. `disable` and `prefer` (libpq's default, which falls back to an unencrypted connection if the server allows it) only suit a database on this machine. Managed Postgres services publish their CA bundle, which you can point `PGSSLROOTCERT` at.

### Check the connection

```sh
litellm-lens verify
```

This calls every MCP tool against your database for this month and last month and prints a short report. If it fails, see [troubleshooting](troubleshooting.md).

## Connecting from a server

When the export or the MCP server runs on a server:

- **Network path.** Run it in the same VPC or private subnet as the database. Allow only that host in the database's security group, firewall or `pg_hba.conf`. Do not expose the database publicly to reach it.
- **Secrets.** Store the password in your platform's secret store (for example AWS Secrets Manager, GCP Secret Manager, Azure Key Vault, Kubernetes Secrets or Docker secrets) and inject it as `PGPASSWORD` or `LITELLM_LENS_DATABASE_URL`. Do not bake it into an image or commit it.
- **TLS.** Use `PGSSLMODE=verify-full` with the provider's CA bundle.
- **One login per deployment.** Give each deployment its own read-only role, so you can revoke one without breaking the others.

### Optional: cloud IAM database authentication

Some managed databases accept short-lived tokens instead of a password, for example AWS RDS IAM authentication. litellm-lens has no built-in support. You wire it up by setting `PGPASSWORD` to a fresh token before each run.

A sketch for AWS RDS:

```sh
# Once, as an admin: let the role log in with IAM.
#   GRANT rds_iam TO litellm_lens_ro;

export PGHOST=db.example.internal PGPORT=5432 PGDATABASE=litellm PGUSER=litellm_lens_ro PGSSLMODE=require
export PGPASSWORD="$(aws rds generate-db-auth-token \
  --hostname "$PGHOST" --port "$PGPORT" --username "$PGUSER" --region us-east-1)"
litellm-lens export --site out/site
```

Tokens expire after a short time (15 minutes on RDS). An export opens one connection at the start, and the MCP server opens a new connection for every tool call. This suits scheduled exports, which generate a token at the start of each run. It does not suit a long-running MCP server, which would keep using an expired token.

## PgBouncer and other poolers

litellm-lens sends the statement timeout as a connection startup option. PgBouncer in transaction mode rejects startup options, and the connection fails with `cannot connect to the LiteLLM database: ...`.

Behind such a pooler, turn the option off:

```sh
LITELLM_LENS_STATEMENT_TIMEOUT=0
```

If PgBouncer logs in to Postgres as `litellm_lens_ro`, the `statement_timeout` that `sql/readonly_role.sql` sets on the role still applies.

## Load on the database

Each export runs about 15 small `SELECT` queries over the daily tables, one after another on one connection, inside one read-only `REPEATABLE READ` snapshot. `scripts/refresh.sh` runs one export per refresh, which writes both the single file and the site folder. Hourly refreshes are a light load for a typical LiteLLM database.

The MCP server runs one query per tool call, each on its own connection. When a client calls several tools at once, it opens at most 4 connections and makes the rest wait. The role allows 5 (`CONNECTION LIMIT 5`), which leaves one for an export or a `psql` check. If you run more than one copy of the server, or exports while it is busy, with the same login, you can hit the limit: the error then says `(too many connections for role ...)`.
