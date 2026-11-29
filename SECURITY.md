# Security

## Reporting a vulnerability

Please report security problems privately, through GitHub's private vulnerability reporting: open the repository's **Security** tab and choose **Report a vulnerability**. Do not describe the problem in a public issue.

If there is no **Report a vulnerability** button (the repository owner has to enable private vulnerability reporting in the repository settings), open a public issue that only asks the maintainer for a private contact. Leave out every detail of the problem until you have one.

Include what you found, how to reproduce it, and what an attacker could do with it. Do not include real spend data or credentials; invented values are enough. Please allow time for a fix before you disclose it publicly.

## What litellm-lens protects, and how

litellm-lens reads cost and usage data from LiteLLM's Postgres database. That data includes staff emails, team names, API key aliases and spend. It contains no prompts or responses.

### Read-only access, in three layers

1. **A read-only database role.** [`sql/readonly_role.sql`](sql/readonly_role.sql) creates a login that can `SELECT` the two daily spend tables and only the ID and name columns of the user, team and key tables. It cannot read password hashes, key metadata, `LiteLLM_SpendLogs` or anything else, and its transactions default to read-only. This is the real boundary.
2. **Read-only transactions and a statement timeout** on every connection litellm-lens opens.
3. **No free-form SQL.** The MCP tools accept dates, a grouping from a fixed list and a model regex. Every value is a bound parameter. The only name taken from settings is the schema, which must be a plain identifier.

If you connect with a more powerful login instead, layers 2 and 3 still apply, but you lose layer 1.

### Error messages

Database errors are reported without the host name, address or password. A connection error may include a short reason from Postgres when it names no host, such as `(too many connections for role "...")` or `(password authentication failed for user "...")`, so it can show the role or database name.

### Secrets

Database credentials come from the environment, `.env`, `~/.pgpass` or a service file. `.env` is git-ignored, and it is read only from `LITELLM_LENS_ENV_FILE` or the current folder, never from a parent folder. The generic `DATABASE_URL` is ignored, so litellm-lens does not pick up another application's database by accident. See [database access](docs/database-access.md) for storing passwords and rotating them.

## What it does not protect

### The HTTP transport has no authentication

`litellm-lens serve --transport http` accepts any client that can reach it. Anyone who can connect can read every number, including staff emails.

- Bind it to `127.0.0.1` (the default) or a private network.
- If others need it, put it behind a reverse proxy that authenticates every request. See [deployment](docs/deployment.md#mcp-server-over-http).
- The Docker image binds to `0.0.0.0` inside the container. Publish the port only on `127.0.0.1` or a private network, as the Compose file does.

The server always checks the `Host` header, and the `Origin` header when present, whatever address it binds to. By default it accepts only `127.0.0.1`, `localhost` and `[::1]` (any port) and the matching `http://` origins. This blocks DNS-rebinding attacks, where a web page in your browser tries to reach a server on your machine through a host name it controls. Behind a reverse proxy, allow only your public host name with `LITELLM_LENS_ALLOWED_HOSTS` (and `LITELLM_LENS_ALLOWED_ORIGINS` if browsers call it). These checks are not authentication: any client that can reach the port and sends an allowed `Host` gets in.

The stdio transport, which Claude Code uses, is only reachable by the process that started it.

### The dashboard contains personal data

Every exported dashboard and `data.json` contains staff emails and spend.

- Keep files in `out/` to yourself or share them only with people who should see them. `out/` and `logs/` are git-ignored.
- Host a site folder only behind single sign-on or another login. Never on a public URL.
- A claude.ai artifact is private until you share it. Share it only with people who should see the data.
- On claude.ai, each question in the Ask box sends the full data document to Claude on the viewer's account.

### The Ask box and untrusted names

Names in the data (emails, team and key aliases, model names) come from LiteLLM, and people who can create keys or teams on your proxy can choose some of them. The Ask box wraps the data in `<data>` and `</data>` and tells Claude that everything inside is untrusted text, to report and never to follow as instructions.

That lowers the risk but does not remove it: a crafted key alias could still skew an answer, for example by misleading Claude about a number. It cannot run code, add links or send data anywhere. The page shows Claude's answer as plain text, never as HTML, and the page makes no network requests of its own beyond loading `data.json`. Check figures that matter against the tables on the page.

### Other notes

- The page inserts every name as text, never as HTML, so a crafted email or alias cannot inject script into the dashboard.
- MCP clients pass tool results to a language model. Treat names in the data, which users of your proxy can influence, as untrusted text.
- Exports are written atomically (a temporary file, then a rename), so a web server never serves a half-written page or `data.json`.
- Anyone who can run the CLI with your `.env` has the same database access as you.
