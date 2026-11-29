# Contributing

Thanks for helping. Bug reports, fixes and documentation improvements are all welcome. For a larger change, open an issue first so we can agree on the approach. Everyone taking part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md). Report security problems privately, as described in [SECURITY.md](SECURITY.md).

When you open an issue, never paste real spend data, staff emails, key aliases or credentials. Invented values, or output from `--sample`, are enough.

## Development setup

```sh
git clone https://github.com/ykataria/litellm-lens.git
cd litellm-lens
python3 --version                 # must be 3.10 or later; macOS ships 3.9
python3.12 -m venv .venv          # or python3, if it is 3.10 or later
. .venv/bin/activate
pip install -U pip
pip install -e '.[dev]'
```

This installs the package in editable mode with `pytest` and `ruff`. Python 3.10 is the oldest supported version, so avoid newer syntax. With an older Python, `pip install -e` fails with a misleading "setup.py not found" error.

You do not need a database for most work. `litellm-lens export --sample` builds the dashboard from invented data.

If you have a real `.env` in the repository, be careful: the CLI loads it. The tests do not (see below).

## Lint and format

```sh
ruff check .
ruff format .
```

The rules are in `pyproject.toml`: line length 120, target Python 3.10, rule sets `E`, `F`, `W`, `I`, `UP`, `B` and `SIM`. Run both before you open a pull request.

## Tests

```sh
pytest
```

The tests never touch a real database. A fixture removes every `PG*`, `DATABASE_URL` and `LITELLM_LENS_*` variable and points `LITELLM_LENS_ENV_FILE` at a file that does not exist, so your `.env` is ignored.

Some dashboard tests use extra tools when they are available and skip otherwise:

- `node` on `PATH`: checks the page's JavaScript syntax.
- Chrome or Chromium: renders the page headless and checks its content. Set `LITELLM_LENS_CHROME` to the browser binary if it is not found.

### Integration tests

The integration tests run every query against a real PostgreSQL, in a throwaway schema that they create and drop. They are marked `integration` and skipped unless you set `LITELLM_LENS_TEST_DATABASE_URL`:

```sh
docker run --rm -d --name pg-test -e POSTGRES_PASSWORD=postgres -p 127.0.0.1:5432:5432 postgres:16
LITELLM_LENS_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/postgres pytest -m integration
docker stop pg-test
```

**Never point `LITELLM_LENS_TEST_DATABASE_URL` at LiteLLM's database.** Use a database where you may create schemas.

To run only the fast tests:

```sh
pytest -m "not integration"
```

## Changing the dashboard

The page template is [`src/litellm_lens/dashboard.html`](src/litellm_lens/dashboard.html). It is an HTML fragment: a `<title>`, one `<style>`, the markup, one data block and one `<script>`. `export.as_document` wraps it in `<html>`, `<head>` and `<body>` by splitting at the first `</style>`, and `--fragment` writes it unwrapped for claude.ai.

Keep it self-contained:

- **No external resources.** No CDN scripts, web fonts, remote images, `@import` or remote `fetch`. The only request the page may make is for `data.json` beside it. A test checks this.
- **Exactly one data block**, `<script type="application/json" id="spend-data">`, holding `null`. The export replaces its contents.
- **Insert text, never HTML.** Use the `h()` helper or `textContent`. Names come from the database and must not be able to inject markup.
- **No real data.** Use only `@example.com` addresses and invented names, in the template and in tests. A test rejects other addresses.
- Match the existing JavaScript style (plain functions and `var`, no build step) and keep the page usable with a keyboard and readable in light and dark mode.

To try a change:

```sh
litellm-lens export --sample                     # single file
open out/dashboard.html

litellm-lens export --sample --site out/site     # site folder
python3 -m http.server --directory out/site 8080  # then open http://127.0.0.1:8080/
```

If you change what the page reads from the data, also update:

- `build_data` in [`export.py`](src/litellm_lens/export.py) and `build_sample` in [`sample.py`](src/litellm_lens/sample.py), so both produce the same shape,
- `DATA_VERSION` in `export.py`, if old data would no longer work,
- [`docs/data-contract.md`](docs/data-contract.md) and [`docs/dashboard.md`](docs/dashboard.md).

## Changing queries or tools

- Never build SQL from caller input. Grouping columns come from the whitelist in `queries.py`; values are bound parameters.
- Do not add a tool that runs free-form SQL.
- If a query needs a new table or column, add the grant to [`sql/readonly_role.sql`](sql/readonly_role.sql) and the table in [`docs/database-access.md`](docs/database-access.md).
- Update [`docs/mcp-tools.md`](docs/mcp-tools.md) and add an integration test.

## Documentation

Docs are in [`docs/`](docs/). Every statement should match the code. Use relative links, plain English and copy-pasteable commands. Use `example.com` host names and addresses only.

## Pull requests

- One change per pull request, with tests.
- `ruff check .`, `ruff format --check .` and `pytest` pass. CI runs the same checks on Python 3.10 to 3.13, the integration tests against PostgreSQL 16, `shellcheck` on `scripts/refresh.sh`, a smoke test of `scripts/refresh.sh --sample`, and a Docker build that runs a sample export.
- If you change `scripts/refresh.sh`, run `shellcheck scripts/refresh.sh` if you have it.
- Add a line under "Unreleased" in [`CHANGELOG.md`](CHANGELOG.md).
- Never commit `.env`, `out/` or `logs/`. They hold credentials and real spend data, and are git-ignored for that reason.

By contributing, you agree that your contribution is licensed under the [MIT licence](LICENSE).
