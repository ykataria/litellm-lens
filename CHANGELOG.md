# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Date range picker on the dashboard: presets (this month, last month, 7, 30 and 90 days, all) and From/To dates. Every card follows the range and compares it with the period just before it (the previous month for a month).
- `LITELLM_LENS_HISTORY_MONTHS` (default 3, up to 24): how many months before the current one the dashboard export covers.
- `spend_by_day` query: spend per UTC day and user, team, key, model or provider.
- `spend_by_day_user_model` query and an optional `user_model_daily` array in the dashboard data: spend per UTC day, user and model. Each user keeps their top 10 models per month by spend (then tokens); the rest are grouped as `(other models)`. Older data files without it still render.
- Dashboard breakdown: a Models column on the Users tab (spend-weighted model mix), a model filter, and expandable rows (a user's models on Users, a model's users on Models) with Expand all / Collapse all.
- Summary insights: Users (active users, average and median spend, top-3 share), Movers (biggest user and model changes against the comparison period) and Rhythm (peak day, weekday against weekend). Models and Savings name the top flagship users and how many users use the savings models.
- Suggestions: Review flagship defaults (one person at 60% or more flagship), cold cache writes, failed requests, and unattributed spend. Use flagship less names the top flagship users.
- The Ask box gets the top 40 user-and-model pairs, and an example question about flagship spend by user.

### Changed

- Dashboard data is now version 2: one row per day for every grouping (`daily.<grouping>`) and per-user premium traffic (`premium_daily_by_user`), over the history range. `summary`, `premium_by_user` and `zero_cost_models` are gone; the page totals any range itself. A version 1 `data.json` shows an error asking for a new export.
- The dashboard opens on This month (the last 30 days when the data holds no day of the current month). Status checks look at the last 30 days.
- The Ask box sends Claude totals for the selected range and its comparison, not the whole data file.
- Daily chart model series and colours are now assigned dynamically for the selected date range (up to 10 named colours, showing all active models when 10 or fewer are present) instead of statically across the full history, so newly enabled models are not grouped into `Other` behind retired models.

## [0.1.0] - 2026-11-29

Initial release.

### Added

- Read-only MCP server (`litellm-lens serve`) over stdio or streamable HTTP, with three tools: `spend_summary`, `daily_spend` and `zero_cost_models`. Tools carry read-only annotations, the server reports the package version, and at most 4 tool calls hold a database connection at once.
- HTTP transport with `Host` and `Origin` checks against DNS rebinding, always on and localhost-only by default; `LITELLM_LENS_ALLOWED_HOSTS` and `LITELLM_LENS_ALLOWED_ORIGINS` allow a reverse proxy's host name.
- Self-contained HTML dashboard (`litellm-lens export`), as one file (`--out`), as a site folder with `index.html` and `data.json` (`--site`), or both from one database pass. It shows status checks, a summary with insights and suggestions, KPI tiles, a daily chart by model, a breakdown by user, team, model, key and provider, and prompt caching by model.
- Every export reads the database in one read-only `REPEATABLE READ` snapshot, so all views add up, and writes the dashboard files (`--out`, `--site`) atomically.
- Users, teams and keys grouped by ID as well as name, with a short ID suffix when two share a name; a `(no team)` row so team totals match the other views; requests with no tokens or cost folded into one `(no tokens or cost)` row.
- An Ask box on the dashboard that uses the claude.ai artifact `sample` capability when the page is opened on claude.ai, and marks the data as untrusted text for Claude.
- `--fragment` output for claude.ai artifacts and `--sample` data for trying the dashboard without a database.
- `litellm-lens verify`, which calls every tool against the database through a real MCP client session.
- Configuration through environment variables and a `.env` file in the working folder (or `LITELLM_LENS_ENV_FILE`), with libpq connection defaults (the generic `DATABASE_URL` is ignored), excluded API keys (LiteLLM health checks by default), timeouts, model groups and reference prices.
- `sql/readonly_role.sql` for a read-only database login with column-level grants.
- `scripts/refresh.sh` and scheduler files for launchd, cron, systemd and Docker Compose.
- Prompts in `deploy/claude/` to create a private claude.ai artifact and refresh it from a Claude Code `/loop` or a desktop scheduled task.
- Experimental `scripts/claude-refresh.sh` and a launchd job that publish the artifact hourly on macOS by opening a Claude Code session in Terminal.
- A Dockerfile.
- CI for tests on Python 3.10 to 3.13, PostgreSQL integration tests, `shellcheck`, a refresh smoke test and a Docker build; Dependabot, issue and pull request templates, and a code of conduct.
