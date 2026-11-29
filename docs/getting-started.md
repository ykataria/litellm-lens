# Getting started

This guide takes you from a fresh clone to a dashboard of your own LiteLLM spend, and to asking Claude Code about it.

## What you need

- Python 3.10 or later.
- For your own data: a LiteLLM proxy that logs spend to Postgres, and a way to reach that database. Its schema must have the daily spend tables with the columns listed in [database access](database-access.md#check-your-litellm-version).
- For the MCP tools: Claude Code or another MCP client.

## 1. Install

Check your Python version first:

```sh
python3 --version
```

It must be 3.10 or later. The `python3` that comes with macOS is 3.9, and with it `pip install -e .` fails with a misleading "setup.py not found" error. Install a newer Python (for example `brew install python@3.12`) and create the virtual environment with it by name:

```sh
git clone https://github.com/ykataria/litellm-lens.git
cd litellm-lens
python3.12 -m venv .venv          # or python3, if it is 3.10 or later
. .venv/bin/activate
pip install -U pip
pip install -e .
```

Keep the virtual environment at `.venv` in the repository root. The Claude Code configuration in `.mcp.json` expects it there.

Check the install:

```sh
litellm-lens --version
```

## 2. Try it with sample data

No database needed:

```sh
litellm-lens export --sample
```

This writes `out/dashboard.html`. Open it in your browser:

```sh
open out/dashboard.html        # macOS
xdg-open out/dashboard.html    # Linux
```

Every name and number in the sample is invented, and the page says so. The dates follow today's date, so the sample always looks current. See [the dashboard](dashboard.md) for what each section means.

## 3. Create a read-only database login

Ask whoever runs your LiteLLM database to run [`sql/readonly_role.sql`](../sql/readonly_role.sql). It creates a login, `litellm_lens_ro`, that can read the daily spend tables and the ID and name columns of the user, team and key tables, and nothing else.

You can use an existing login instead, but a dedicated read-only one is safer. Details: [database access](database-access.md).

## 4. Point litellm-lens at the database

```sh
cp .env.example .env
chmod 600 .env
```

Edit `.env` and fill in the `PG*` lines:

```sh
PGHOST=db.example.internal
PGPORT=5432
PGDATABASE=litellm
PGUSER=litellm_lens_ro
PGSSLMODE=require
```

Put the password in `~/.pgpass` rather than in `.env`:

```sh
echo 'db.example.internal:5432:litellm:litellm_lens_ro:REPLACE_ME' >> ~/.pgpass
chmod 600 ~/.pgpass
```

`PGSSLMODE=require` encrypts the connection. Keep it (or use `verify-full`) for any database that is not on this machine; only a database on this machine can do without.

If your shell already sets `PGHOST` or other `PG*` variables, they win over `.env`. The generic `DATABASE_URL` is ignored. litellm-lens reads `.env` from the folder you run it in, not from parent folders. See [configuration](configuration.md#where-settings-come-from).

## 5. Verify

```sh
litellm-lens verify
```

You should see the tool list, this month's and last month's totals, the top users, teams and models, and finally:

```text
OK: every tool answered for both months.
```

If not, see [troubleshooting](troubleshooting.md).

## 6. Build your dashboard

```sh
litellm-lens export
```

Open `out/dashboard.html`. The file contains your real spend data and staff emails. `out/` is git-ignored; share the file only with people who should see it.

## 7. Ask Claude Code

Start Claude Code in the repository folder:

```sh
claude
```

Claude Code finds `.mcp.json` and asks whether to use the `litellm-lens` project server. Approve it. Run `/mcp` to check it is connected, then ask, for example:

- "What did we spend last month, by team?"
- "Which models are missing a price this month?"
- "Who has the lowest cache-read share on Claude models this month?"

The tools are described in [MCP tools](mcp-tools.md).

## Next steps

- Keep the dashboard current with an hourly job: [refresh and scheduling](refresh-and-scheduling.md).
- Host it for your team, run the MCP server on a server, or publish to claude.ai: [deployment](deployment.md).
- Change model groups or reference prices: [configuration](configuration.md).
