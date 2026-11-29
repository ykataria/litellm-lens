# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
