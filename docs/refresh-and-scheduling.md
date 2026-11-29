# Refresh and scheduling

The dashboard shows the data from the moment you exported it. To keep it current, run the export on a schedule. Hourly is the default everywhere in this repository.

By default a refresh stays on your machine: it rewrites files under `out/` and nothing else. Copying to a web server is opt-in, and publishing to claude.ai runs inside a Claude session (see [publishing on a schedule](#publishing-on-a-schedule)).

## The refresh script

[`scripts/refresh.sh`](../scripts/refresh.sh) runs one refresh. Every scheduler below calls it.

```sh
scripts/refresh.sh [--sample]
```

| Option | Effect |
|---|---|
| (none) | Export from the database. |
| `--sample` | Use invented sample data. Good for testing the schedule before you connect a database. |

Each run:

1. Changes to the repository root, so the CLI finds `.env` there. Schedulers need no database variables of their own.
2. Takes a lock (`out/.refresh.lock`), so two runs never overlap. If another run holds it, this run logs "another refresh is running" and exits with status 0, so the scheduler does not report a failure. A lock older than 2 hours is treated as left over from a crashed run and removed.
3. Runs one export (`litellm-lens export --out out/dashboard.html --site out/site`). It reads the database once, in one read-only snapshot, and writes both `out/dashboard.html` (the single-file dashboard) and `out/site/index.html` with `out/site/data.json`. Each file is written to a temporary file and renamed into place.
4. If `LITELLM_LENS_SITE_DIR` is set, copies the site folder there. It copies into a temporary folder inside the destination, then moves each file into place, so a web server never serves a half-written file. Only the destination folder needs to be writable, not its parent; the script creates the folder if it can.

Each step is logged with a UTC timestamp to `logs/refresh.log`, and to standard output. The log is rotated at 1 MB, keeping one old copy (`refresh.log.1`). The run stops at the first failed step and logs `FAILED: <step>`.

| Variable | Default | Purpose |
|---|---|---|
| `LITELLM_LENS_BIN` | `<repo>/.venv/bin/litellm-lens` | The CLI to run. |
| `LITELLM_LENS_LOG_DIR` | `<repo>/logs` | Where `refresh.log` goes. |
| `LITELLM_LENS_SITE_DIR` | not set | A folder to copy the site to, such as a web server's document root. |

The script reads these three from its process environment only, **not** from `.env`: `.env` is read by the `litellm-lens` command, not by the script. Set them in the scheduler, as each section below shows, or before the command:

```sh
LITELLM_LENS_SITE_DIR=/var/www/spend scripts/refresh.sh
```

Try it once by hand before you schedule it:

```sh
scripts/refresh.sh --sample
tail logs/refresh.log
```

## Choose a scheduler

| Platform | Use | File |
|---|---|---|
| macOS | launchd (recommended on a Mac) | [`deploy/launchd/io.github.ykataria.litellm-lens.refresh.plist`](../deploy/launchd/io.github.ykataria.litellm-lens.refresh.plist) |
| Linux server | systemd timer | [`deploy/systemd/litellm-lens-refresh.service`](../deploy/systemd/litellm-lens-refresh.service) and [`.timer`](../deploy/systemd/litellm-lens-refresh.timer) |
| Any Unix | cron | [`deploy/cron/crontab.example`](../deploy/cron/crontab.example) |
| Docker | a loop in a container | [`deploy/docker-compose.yml`](../deploy/docker-compose.yml) |

Each file has its install steps in a comment at the top. The summaries below follow them.

### macOS: launchd

The LaunchAgent runs `scripts/refresh.sh` every hour (`StartInterval` 3600) and once when it is loaded.

1. Edit the plist. Replace `/ABSOLUTE/PATH/TO/litellm-lens` and `USERNAME`. launchd does not expand `~` or `$HOME`.
2. Create the log folder. launchd will not start the job without it:

   ```sh
   mkdir -p /ABSOLUTE/PATH/TO/litellm-lens/logs
   ```

3. Install and load it:

   ```sh
   cp deploy/launchd/io.github.ykataria.litellm-lens.refresh.plist ~/Library/LaunchAgents/
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.github.ykataria.litellm-lens.refresh.plist
   ```

4. Run it now, and check its status:

   ```sh
   launchctl kickstart -k gui/$(id -u)/io.github.ykataria.litellm-lens.refresh
   launchctl print gui/$(id -u)/io.github.ykataria.litellm-lens.refresh
   ```

The script logs to `logs/refresh.log`. Anything else goes to `logs/launchd.out.log` and `logs/launchd.err.log`.

To copy the site to a web server folder, add `LITELLM_LENS_SITE_DIR` to the plist's `EnvironmentVariables` (the plist has this entry commented out), then unload and load it again:

```xml
<key>EnvironmentVariables</key>
<dict>
  <key>PATH</key>
  <string>/usr/local/bin:/opt/homebrew/bin:/Users/USERNAME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  <key>LITELLM_LENS_SITE_DIR</key>
  <string>/ABSOLUTE/PATH/TO/web/folder</string>
</dict>
```

To change the interval, edit `StartInterval` (seconds), then unload and load again.

To uninstall:

```sh
launchctl bootout gui/$(id -u)/io.github.ykataria.litellm-lens.refresh
rm ~/Library/LaunchAgents/io.github.ykataria.litellm-lens.refresh.plist
```

If the repository is under `~/Documents`, `~/Desktop` or `~/Downloads`, macOS privacy controls may block the job. Keep the repository elsewhere, or give `/bin/bash` Full Disk Access.

### Linux: systemd timer

`litellm-lens-refresh.timer` starts `litellm-lens-refresh.service` every hour (`OnCalendar=hourly`). `Persistent=true` catches up on a run missed while the machine was off. The service runs `scripts/refresh.sh` as a `litellm-lens` system user and applies basic hardening.

The service takes its settings from a separate file, `/etc/litellm-lens.env`, owned by root with mode 600. systemd reads it as root through `EnvironmentFile=` and passes the values in as environment variables, which win over any `.env`. The unit also sets `LITELLM_LENS_ENV_FILE=/dev/null`, so no `.env` file is loaded at all. That keeps your own `.env` in the repository private to you: the service user never needs to read it, and if it tried and could not, the run would stop with `error: cannot read ...`.

Keep the repository somewhere the service user can enter and read, such as `/opt/litellm-lens`. A home directory usually does not work, because other users cannot enter it.

1. Clone the repository to `/opt` and install it there (as in [getting started](getting-started.md#1-install)), then replace `/ABSOLUTE/PATH/TO/litellm-lens` in both unit files with that path.
2. Create the user and the writable folders:

   ```sh
   sudo useradd --system --home-dir /ABSOLUTE/PATH/TO/litellm-lens --shell /usr/sbin/nologin litellm-lens
   sudo mkdir -p /ABSOLUTE/PATH/TO/litellm-lens/out /ABSOLUTE/PATH/TO/litellm-lens/logs
   sudo chown -R litellm-lens: /ABSOLUTE/PATH/TO/litellm-lens/out /ABSOLUTE/PATH/TO/litellm-lens/logs
   ```

3. Create the settings file, readable by root only. Use the same lines as in `.env.example`, with the password as `PGPASSWORD` (the service user has no `~/.pgpass`):

   ```sh
   sudo install -m 600 -o root -g root /dev/null /etc/litellm-lens.env
   sudoedit /etc/litellm-lens.env
   ```

4. Install and start the timer:

   ```sh
   sudo cp deploy/systemd/litellm-lens-refresh.service deploy/systemd/litellm-lens-refresh.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now litellm-lens-refresh.timer
   sudo systemctl start litellm-lens-refresh.service    # run once now
   ```

5. Check it:

   ```sh
   systemctl list-timers litellm-lens-refresh.timer
   journalctl -u litellm-lens-refresh.service
   ```

To copy the site to a web server folder, uncomment `Environment=LITELLM_LENS_SITE_DIR=...` in the service. Adding it to `/etc/litellm-lens.env` works too, because systemd passes that file in as environment variables; a `.env` file does not, because the script reads its variables from its own environment. The `litellm-lens` user must be able to write to that folder; the folder's parent does not need to be writable. For another interval, change `OnCalendar`, for example `OnCalendar=*-*-* 00/2:00:00` for every 2 hours.

After you edit a unit file, run `sudo systemctl daemon-reload`. A change to `/etc/litellm-lens.env` applies from the next refresh run; the MCP service needs a restart.

### cron

```sh
mkdir -p /ABSOLUTE/PATH/TO/litellm-lens/logs
crontab -e
```

Paste the line from [`deploy/cron/crontab.example`](../deploy/cron/crontab.example), with your path:

```text
PATH=/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin
0 * * * * /bin/bash /ABSOLUTE/PATH/TO/litellm-lens/scripts/refresh.sh >> /ABSOLUTE/PATH/TO/litellm-lens/logs/cron.log 2>&1
```

Create the `logs` folder first, or cron cannot open the redirect and the job never runs. `cron.log` only catches output from before the script's own logging starts. To copy the site to a web server folder, put `LITELLM_LENS_SITE_DIR=/var/www/spend` before `/bin/bash` on the line, as the commented example in the file shows.

On macOS, prefer launchd. cron there may need Full Disk Access for folders such as `~/Documents`.

### Docker

The `refresh` service in `deploy/docker-compose.yml` runs `litellm-lens export --site /app/out/site` in a loop, sleeping `REFRESH_SECONDS` (default 3600) between runs. It writes to the named volume `spend-out` and gets its database settings from the repository's `.env`, which Compose passes in as environment variables. It does not use `refresh.sh`, so there is no lock, no `refresh.log` and no single-file dashboard; failures are printed to the container log.

```sh
docker compose -f deploy/docker-compose.yml up -d --build refresh
docker compose -f deploy/docker-compose.yml logs -f refresh
```

Copy the site out of the volume:

```sh
mkdir -p out/site
docker compose -f deploy/docker-compose.yml cp refresh:/app/out/site/. out/site/
```

`out/` is git-ignored. Do not copy the site to a folder that is committed: it holds real spend data.

Or mount a host folder instead of the volume, for example `../out:/app/out`, and make it writable by uid 10001 (`sudo chown -R 10001 out` on Linux) or set `user:` in the service. See [deployment](deployment.md#docker) for more.

## Without the script

If you only want the single file and nothing else, schedule the CLI directly:

```text
0 * * * * cd /ABSOLUTE/PATH/TO/litellm-lens && .venv/bin/litellm-lens export >> logs/cron.log 2>&1
```

## Publishing on a schedule

Claude Code's Artifact tool is not available to headless runs (`claude -p`, the Agent SDK, GitHub Actions), so launchd, cron and systemd cannot publish to claude.ai. Run the refresh inside Claude instead, with the steps in [`deploy/claude/refresh-artifact.md`](../deploy/claude/refresh-artifact.md). Create the artifact first: see [claude.ai artifact](deployment.md#claudeai-artifact).

| Option | Runs | Needs |
|---|---|---|
| `/loop` in Claude Code | On your machine, every interval you choose | An open, idle Claude Code session in the repository root. Loops stop when the session ends and expire after 30 days. |
| Scheduled task in the Claude desktop app | On your machine | The app open and the computer awake. Each run is a new session, so it reads the artifact once before publishing (the prompt says so). |

With Claude Code open in the repository root:

```text
/loop 1h Follow the steps in deploy/claude/refresh-artifact.md
```

The first scheduled publish asks you to approve it. You can keep launchd or cron running as well, for the local file and the web folder.

### Experimental: launchd opens a Claude session (macOS)

If you want publishing without keeping a session or the desktop app open, `scripts/claude-refresh.sh` does it from launchd:

1. It opens a Terminal window in the background and starts an interactive `claude` session (Haiku by default) in the repository root, with the steps above as its first prompt.
2. The export command, reading files, the Artifact tool and creating a marker file (`out/artifact/.published` or `.failed`) are pre-approved. MCP servers are not loaded. The session runs in auto mode, because an artifact publish asks for approval even when the tool is allowed, and auto mode is the only mode that can answer without a person (`dontAsk` refuses it). Auto mode's checks may also allow other harmless commands Claude decides to run.
3. A watchdog ends the session when the marker appears, or after `LITELLM_LENS_CLAUDE_TIMEOUT` seconds (default 600), and writes the result to `logs/claude-refresh.log`. A run is skipped while the previous session is still open.

Run it once by hand first, and accept Claude's folder-trust prompt in the window it opens:

```bash
scripts/claude-refresh.sh
tail logs/claude-refresh.log   # ... published (litellm-lens-refresh-...)
```

Then install [`deploy/launchd/io.github.ykataria.litellm-lens.claude-refresh.plist`](../deploy/launchd/io.github.ykataria.litellm-lens.claude-refresh.plist) (steps are in the file). Set `LITELLM_LENS_CLAUDE_CONFIG_DIR` there if the account that owns the artifact is not your default `claude` login.

Limits:
- It needs the Mac awake and someone logged in, with `claude` signed in. Runs missed while asleep happen once on wake.
- A Terminal window appears for about a minute each hour. It closes on its own if Terminal's profile setting "When the shell exits" is "Close if the shell exited cleanly".
- Each run uses a small number of tokens.
- It relies on how interactive Claude Code sessions behave today, which may change. If a run fails, `claude --resume <session name from the log>` shows what happened.

## Check that it works

- `logs/refresh.log` ends with `refresh done` after each run.
- The dashboard's "Data as of" time moves forward, and the "Data is fresh" check passes. It fails when the data is more than 26 hours old.
