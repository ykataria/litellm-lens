# Architecture

litellm-lens is a small Python package with two outputs from the same queries: an MCP server for questions, and a static dashboard for reading.

```mermaid
flowchart LR
    proxy["LiteLLM proxy"] -->|writes daily aggregates| db[("Postgres<br/>LiteLLM_DailyUserSpend<br/>LiteLLM_DailyTeamSpend")]

    subgraph pkg["litellm-lens"]
        server["MCP server<br/>litellm-lens serve"]
        export["Export<br/>litellm-lens export"]
    end

    db -->|read-only role, SELECT only| pkg

    server -->|stdio| local["Local MCP clients<br/>such as Claude Code"]
    server -->|streamable HTTP, behind an authenticating proxy| remote["Remote MCP clients"]
    export -->|single file| file["out/dashboard.html"]
    export -->|site folder| site["index.html + data.json"]
    site --> web["Web server or bucket<br/>behind SSO"]
    site -.->|optional, published from a Claude session| artifact["Private claude.ai artifact"]
```

## Flow

1. The LiteLLM proxy writes one row per day, user or team, API key and model into its daily spend tables.
2. litellm-lens connects as a read-only role and runs fixed `SELECT` queries over those tables, joining names from the user, team and key tables.
3. The **MCP server** returns the rows to a client as tool results.
4. The **export** runs the same queries with one row per day and group, over the current month and the `LITELLM_LENS_HISTORY_MONTHS` months before it (3 by default), in one read-only snapshot. It cleans the rows, adds a `(no team)` row per day so the team view adds up, and writes them into the dashboard page, or into `data.json` beside it. The page totals whatever date range the viewer picks.
5. A scheduled job (`scripts/refresh.sh` or the Docker Compose loop) repeats the export, by default hourly. Optionally, `refresh.sh` copies the site to a web server folder. See [refresh and scheduling](refresh-and-scheduling.md).
6. Publishing to a claude.ai artifact is separate: a Claude session does it, by hand or from a `/loop` or desktop scheduled task, following the prompts in [`deploy/claude/`](../deploy/claude/). Scheduled jobs cannot publish.

Nothing leaves the machine unless you choose to copy or publish the output.

## Modules

All code is in [`src/litellm_lens/`](../src/litellm_lens/).

| Module | What it does |
|---|---|
| [`cli.py`](../src/litellm_lens/cli.py) | The `litellm-lens` command: `serve`, `export` and `verify`. |
| [`config.py`](../src/litellm_lens/config.py) | Loads `.env`, reads environment variables and validates them into a frozen `Settings` object. Defines the model groups and reference prices. |
| [`db.py`](../src/litellm_lens/db.py) | Opens read-only connections with a statement timeout, at most 4 at once. Runs one query on its own connection, or several in one `REPEATABLE READ` snapshot. Turns driver errors into `DatabaseError` messages without the host or password. |
| [`queries.py`](../src/litellm_lens/queries.py) | The SQL. Validates dates and model patterns, picks grouping columns from a fixed list, and binds every value as a parameter. Groups users, teams and keys by id as well as name, and tells apart names that repeat. |
| [`server.py`](../src/litellm_lens/server.py) | The MCP server with the three tools: `spend_summary`, `daily_spend` and `zero_cost_models`. |
| [`export.py`](../src/litellm_lens/export.py) | Builds the dashboard data, cleans rows, and writes the single file, the site folder or both, each file atomically (a temporary file, then a rename). |
| [`sample.py`](../src/litellm_lens/sample.py) | Invented data in the same shape, for `export --sample`. Every view adds up because it is built from one fact table. |
| [`verify.py`](../src/litellm_lens/verify.py) | Starts the MCP server over stdio, as a client would, and calls every tool. |
| [`dashboard.html`](../src/litellm_lens/dashboard.html) | The page template: one HTML fragment with inline CSS and JavaScript and an empty data block. |

The repository also has:

| Path | What it is |
|---|---|
| [`sql/readonly_role.sql`](../sql/readonly_role.sql) | Creates the read-only login. See [database access](database-access.md). |
| [`.env.example`](../.env.example) | Template for `.env`. |
| [`.mcp.json`](../.mcp.json) | Registers the MCP server for Claude Code in this folder. |
| [`scripts/refresh.sh`](../scripts/refresh.sh) | The refresh script that schedulers run. |
| [`deploy/`](../deploy/) | launchd, systemd, cron and Docker Compose files, and the claude.ai artifact prompts in `deploy/claude/`. |

## Design choices

- **Daily aggregates, not raw logs.** No prompt or response content is ever read, and the data survives LiteLLM's log retention. See [database access](database-access.md#why-the-daily-tables-and-not-litellm_lenslogs).
- **No free-form SQL.** The tools accept dates, a grouping from a fixed list and a regex that becomes a bound parameter. The only name that comes from settings is the schema, and it must be a plain identifier.
- **One snapshot per export, one connection per tool call.** An export runs its 15 or so queries on one connection in one read-only `REPEATABLE READ` transaction, so all views add up even while LiteLLM writes. Each MCP tool call opens its own connection, at most 4 at once, which stays under the role's limit of 5.
- **Settings are read once per process.** The MCP server caches them, so restart it after changing `.env`.
- **A static page.** The dashboard has no server side. All the work happens in the browser from the embedded or adjacent JSON, so you can host it anywhere or open it from disk.
- **The page inserts text, never HTML.** Names from the database are set with `textContent`, so a user email or key alias cannot inject markup.
- **The data contract is versioned** (`version: 1`). See [data contract](data-contract.md).
