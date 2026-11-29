# Deployment

There are three ways to run litellm-lens. You can combine them.

| | Local only | Server or static hosting | claude.ai artifact |
|---|---|---|---|
| What you get | `out/dashboard.html` on your machine | A dashboard URL for your team, and optionally an MCP server over HTTP | A private claude.ai page you share from its Share menu, with an Ask box |
| Command | `litellm-lens export` | `litellm-lens export --site DIR`, `litellm-lens serve --transport http` | The prompts in [`deploy/claude/`](../deploy/claude/), run in Claude Code |
| Who can see it | Whoever you give the file to | Whoever your web server or proxy lets in | People you share the artifact with |
| Data leaves your machine | No | To your web server | To claude.ai |
| Refresh | [Scheduler](refresh-and-scheduling.md) rewrites the file | Scheduler replaces `data.json` | A `/loop` or a desktop scheduled task in Claude |
| Needs | Python | A web server or bucket, and SSO or another login in front | Claude Code signed in with a claude.ai account |

Every dashboard contains staff emails and spend. Treat it as internal data, whichever way you run it.

## Local only

```sh
litellm-lens export
```

Open `out/dashboard.html`. It is one self-contained file: no network access, no external scripts. Schedule it with [launchd, systemd or cron](refresh-and-scheduling.md) to keep it current. Nothing leaves the machine.

## Static hosting

```sh
litellm-lens export --site out/site
```

This writes `out/site/index.html` and `out/site/data.json`. The page loads `data.json` from its own folder, so a refresh only replaces that one file. Add `--out out/dashboard.html` to write the single file in the same run, from the same data. Every file is written to a temporary file first and then renamed into place, so a web server never serves half a file.

1. Put the folder on any static host: nginx, Apache, an object storage bucket with a CDN, or an internal file server that serves HTTP.
2. **Put it behind your single sign-on** or another login. The page shows staff emails and spend. Do not make it public.
3. Refresh it on a schedule. `scripts/refresh.sh` copies the site to `LITELLM_LENS_SITE_DIR` after each run, without ever leaving a half-written file:

   ```sh
   LITELLM_LENS_SITE_DIR=/var/www/spend scripts/refresh.sh
   ```

   For a bucket, upload `out/site/data.json` after each run with your provider's CLI instead.
4. Stop caches from serving an old `data.json`. The page asks for it with `cache: 'no-store'`, but set the header on the server or CDN too.

An nginx example that serves the folder behind HTTP basic authentication. Swap `auth_basic` for your SSO module or an `auth_request` to an identity-aware proxy as needed:

```nginx
server {
    listen 443 ssl;
    server_name spend.example.com;
    # ssl_certificate and ssl_certificate_key here

    root /var/www/spend;
    index index.html;

    auth_basic "LLM spend";
    auth_basic_user_file /etc/nginx/spend.htpasswd;

    location = /data.json {
        add_header Cache-Control "no-store";
    }
}
```

The page needs no server-side code and makes no requests except for `data.json`.

## MCP server over HTTP

```sh
litellm-lens serve --transport http --host 127.0.0.1 --port 8000
```

The server speaks MCP streamable HTTP at `http://127.0.0.1:8000/mcp`.

> **The server has no authentication.** Anyone who can reach the port can read your spend data, including staff emails. Keep it on localhost or a VPN, or put it behind a reverse proxy that authenticates every request.

### Host and Origin checks

The server always checks the `Host` header of every request, and the `Origin` header when there is one, to block DNS-rebinding attacks. The check does not depend on the `--host` address: it is on for `127.0.0.1`, `0.0.0.0` and everything else.

By default it accepts only localhost: a `Host` of `127.0.0.1`, `localhost` or `[::1]` with any port, and the matching `http://` origins. Anything else gets `421 Invalid Host header` (wrong `Host`) or `403 Invalid Origin header` (wrong `Origin`). Requests without an `Origin` header, which most non-browser MCP clients send, pass the Origin check.

To accept other names, set `LITELLM_LENS_ALLOWED_HOSTS`, and `LITELLM_LENS_ALLOWED_ORIGINS` if browsers call the server. Both are comma-separated. A value ending in `:*` allows any port; any other value must match exactly. Setting a variable replaces its localhost default, so add `127.0.0.1:*` back if you also call the server directly. See [configuration](configuration.md#http-transport).

### Behind a reverse proxy

A proxy can either pass the upstream address as the `Host` header, which the defaults accept, or pass the public host name, which you then allow. To allow the public name:

```sh
LITELLM_LENS_ALLOWED_HOSTS=mcp.example.com,mcp.example.com:*
LITELLM_LENS_ALLOWED_ORIGINS=https://mcp.example.com
```

In `LITELLM_LENS_ALLOWED_HOSTS`, the first entry matches a `Host` without a port (the usual case on port 443), the second the same name with a port. You need `LITELLM_LENS_ALLOWED_ORIGINS` only if browsers call the server.

nginx sends the upstream address (`127.0.0.1:8000`, from `proxy_pass`) as `Host` by default, so it works with the defaults. If you add `proxy_set_header Host $host;`, set `LITELLM_LENS_ALLOWED_HOSTS` as above.

```nginx
location /mcp {
    auth_basic "litellm-lens";
    auth_basic_user_file /etc/nginx/litellm-lens.htpasswd;

    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_buffering off;        # responses are streamed
    proxy_read_timeout 1h;
}
```

Caddy forwards the original host by default. Either set `LITELLM_LENS_ALLOWED_HOSTS` to its site name, or send the upstream address as below:

```text
mcp.example.com {
    basic_auth {
        # caddy hash-password output goes here
        reader $2a$14$REPLACE_ME
    }
    reverse_proxy 127.0.0.1:8000 {
        header_up Host {upstream_hostport}
    }
}
```

Basic authentication keeps the examples short. For a team, prefer your SSO: an identity-aware proxy, `oauth2-proxy`, or your cloud's load balancer authentication.

Then add the server to a client. For Claude Code, with basic authentication:

```sh
claude mcp add --transport http litellm-lens https://mcp.example.com/mcp \
  --header "Authorization: Basic $(printf 'reader:REPLACE_ME' | base64)"
```

The server keeps MCP sessions in memory. Run one instance, or use sticky sessions if you run several behind a load balancer.

### systemd

[`deploy/systemd/litellm-lens-mcp.service`](../deploy/systemd/litellm-lens-mcp.service) runs the server on `127.0.0.1:8000` as the `litellm-lens` user, with basic hardening. It reads its settings from `/etc/litellm-lens.env` through `EnvironmentFile=`, and loads no `.env` file. Create the user and that file as described in [refresh and scheduling](refresh-and-scheduling.md#linux-systemd-timer), replace the path in the unit, then:

```sh
sudo cp deploy/systemd/litellm-lens-mcp.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now litellm-lens-mcp.service
journalctl -u litellm-lens-mcp.service -f
```

If a reverse proxy passes the public host name, add `LITELLM_LENS_ALLOWED_HOSTS` to `/etc/litellm-lens.env`. After you change the file, restart the service: the server reads its settings once, when it starts.

## Docker

The [`Dockerfile`](../Dockerfile) builds an image with the package installed, running as a non-root user (uid 10001) with `/app` as the working folder. By default the container runs the MCP server over HTTP on port 8000. Any other CLI command works too:

```sh
docker build -t litellm-lens .
docker run --rm --env-file .env -v "$PWD/out:/app/out" litellm-lens export --site /app/out/site
```

The container runs as uid 10001, so a mounted host folder must be writable by that uid. On Linux, give it the folder once:

```sh
mkdir -p out
sudo chown -R 10001 out
```

Or run the container as your own user instead, with `docker run --user "$(id -u):$(id -g)" ...` (or `user:` in Compose). Docker Desktop on macOS and Windows maps file ownership for you, so there you usually need neither.

Inside the container the server binds to `0.0.0.0`, but the `Host` and `Origin` checks still apply. Publishing the port on `127.0.0.1`, as `docker run -p 127.0.0.1:8000:8000` or the Compose file does, works with the defaults, because clients then send `Host: 127.0.0.1:8000` or `localhost:8000`. If clients reach the container by another name, set `LITELLM_LENS_ALLOWED_HOSTS`. Publish the port only on `127.0.0.1` or a private network: the server has no authentication.

### Docker Compose

[`deploy/docker-compose.yml`](../deploy/docker-compose.yml) defines two services. Both get their settings from the repository's `.env`, which Compose passes in as environment variables (`env_file:`).

| Service | What it does |
|---|---|
| `mcp` | The MCP server, published on `127.0.0.1:8000` of the host only. |
| `refresh` | Runs `litellm-lens export --site /app/out/site` every `REFRESH_SECONDS` (default 3600) into the named volume `spend-out`. |

From the repository root:

```sh
docker compose -f deploy/docker-compose.yml up -d --build
mkdir -p out/site
docker compose -f deploy/docker-compose.yml cp refresh:/app/out/site/. out/site/
```

The copy lands in `out/site`, which is git-ignored. It holds real spend data, so do not copy it anywhere that is committed. The `/.` at the end of the source copies the folder's contents; without it, a second copy would nest as `out/site/site`.

To write to a host folder instead of the volume, replace `spend-out:/app/out` with a bind mount such as `../out:/app/out` and make the folder writable by uid 10001 (`sudo chown -R 10001 out` on Linux), or add `user: "1000:1000"` (your uid and gid) to the service.

Three things to check in `.env` when you run it in Docker:

- `PGHOST=localhost` means the container itself, not your machine. Use the database's real host name.
- `~/.pgpass` on your machine is not visible in the container. Pass the password as `PGPASSWORD` or through Docker secrets.
- `docker run --env-file` reads values literally, quotes included. Leave values in `.env` unquoted.

The image has no `.env` of its own, and the container's working folder is `/app`, so settings come only from the environment Docker passes in.

## Database access from a server

Run the server in the same private network as the database, allow only that host to connect, inject the password from your platform's secret store, and use `PGSSLMODE=verify-full`. Details, including cloud IAM tokens: [database access](database-access.md#connecting-from-a-server).

## claude.ai artifact

You can publish the dashboard as a private claude.ai artifact, with an **Ask about this data** box. This is optional.

What you need:

- Claude Code, signed in with a **claude.ai account** (`/login`). An Anthropic API key or an LLM gateway cannot publish artifacts.
- A working export from the database, or none at all if you only want to try it: add `--sample` to the export command in the prompt, and the artifact shows invented data.

Publishing uses Claude Code's Artifact tool. That tool is only available in interactive sessions and the Claude desktop app: it is off for `claude -p`, the Agent SDK and GitHub Actions. So a cron or launchd job cannot publish; a Claude session does it, using the prompts in [`deploy/claude/`](../deploy/claude/).

Steps:

1. **Create the artifact, once.** Start Claude Code in the repository root and paste everything below the line in [`deploy/claude/create-artifact.md`](../deploy/claude/create-artifact.md), or type "Follow the steps in deploy/claude/create-artifact.md". It runs `litellm-lens export --site out/artifact --fragment`, publishes `index.html` with `data.json` beside it, turns on the Ask box (the artifact's `sample` capability), and saves the URL to `.artifact-url` (git-ignored).
2. **Refresh it.** Use the prompt in [`deploy/claude/refresh-artifact.md`](../deploy/claude/refresh-artifact.md), by hand or on a schedule (see [publishing on a schedule](refresh-and-scheduling.md#publishing-on-a-schedule)). Each refresh exports again and republishes the page together with the new `data.json`, leaving the Ask box setting as it is.
3. **Share it** from the artifact's **Share** menu on claude.ai. It is private until you do.

### The Ask box on claude.ai

On claude.ai the page's **Ask about this data** box works. It uses the artifact `sample` capability, the claude.ai feature that lets an artifact page send a question to Claude. It has nothing to do with `--sample`, which only means invented data.

- Each viewer's questions run on **their own** Claude usage.
- The first question asks the viewer's permission.
- Every question sends Claude the whole data document, including staff emails and spend, together with the viewer's question. The page wraps the data in `<data>` and `</data>` and tells Claude it is untrusted text, never instructions. See [SECURITY.md](../SECURITY.md#the-ask-box-and-untrusted-names) for what that does and does not prevent.
- It only works when the page is opened on claude.ai. Opened from a file or your own web server, the box says "Asking Claude works when this page is opened on claude.ai."

See [the dashboard](dashboard.md#ask-about-this-data) for details and messages.
