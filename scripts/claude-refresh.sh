#!/usr/bin/env bash
# Publish fresh data to the claude.ai artifact from a scheduler (macOS only, experimental).
#
# Usage: scripts/claude-refresh.sh [--foreground]
#   --foreground   run the Claude session in this terminal instead of a new Terminal window
#
# Claude Code's Artifact tool only works in an interactive session, so this opens a
# Terminal window, starts `claude` with the steps in deploy/claude/refresh-artifact.md,
# closes the session once Claude reports it is done (or after a time limit), then closes
# the window.
#
# Environment:
#   LITELLM_LENS_CLAUDE_BIN         claude to run (default: claude on PATH)
#   LITELLM_LENS_CLAUDE_CONFIG_DIR  Claude config folder of the account that owns the
#                                    artifact (sets CLAUDE_CONFIG_DIR; default: unset)
#   LITELLM_LENS_CLAUDE_MODEL       model (default haiku)
#   LITELLM_LENS_CLAUDE_TIMEOUT     seconds before the session is stopped (default 600)
#   LITELLM_LENS_LOG_DIR            where claude-refresh.log goes (default <repo>/logs)
set -euo pipefail

usage() { sed -n '4,5p' "$0" | sed 's/^# \{0,1\}//'; }

foreground=0
for arg in "$@"; do
  case "$arg" in
    --foreground) foreground=1 ;;
    -h | --help) usage; exit 0 ;;
    *) echo "unknown option: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"

log_dir="${LITELLM_LENS_LOG_DIR:-$repo/logs}"
log="$log_dir/claude-refresh.log"
mkdir -p out/artifact "$log_dir"
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >>"$log"; }

claude_bin="${LITELLM_LENS_CLAUDE_BIN:-$(command -v claude || true)}"
[[ -x "$claude_bin" ]] || { log "FAILED: claude not found (set LITELLM_LENS_CLAUDE_BIN)"; exit 1; }
[[ -s .artifact-url ]] || { log "FAILED: .artifact-url is missing; create the artifact first"; exit 1; }

# Every session started here carries this name prefix, so they can be found and stopped.
prefix="litellm-lens-refresh"
if pgrep -f "$prefix-[0-9]" >/dev/null; then
  log "a refresh session is still running; skipping this run"
  exit 0
fi

name="$prefix-$(date +%Y%m%d%H%M%S)"
timeout="${LITELLM_LENS_CLAUDE_TIMEOUT:-600}"
model="${LITELLM_LENS_CLAUDE_MODEL:-haiku}"
done_ok="out/artifact/.published"
done_err="out/artifact/.failed"
prompt="Follow the steps in deploy/claude/refresh-artifact.md. When you have finished, run \`touch $done_ok\` if the publish succeeded, or \`touch $done_err\` if any step failed. Do nothing else."

# The session script runs in Terminal, which does not inherit this environment:
# write every value into it.
session="out/claude-refresh.command"
{
  echo '#!/usr/bin/env bash'
  printf 'cd %q || exit 1\n' "$repo"
  [[ -n "${LITELLM_LENS_CLAUDE_CONFIG_DIR:-}" ]] &&
    printf 'export CLAUDE_CONFIG_DIR=%q\n' "$LITELLM_LENS_CLAUDE_CONFIG_DIR"
  # The $(...) is meant to run later, inside the session script.
  # shellcheck disable=SC2016
  printf 'log() { printf "%%s %%s\\n" "$(date -u +%%Y-%%m-%%dT%%H:%%M:%%SZ)" "$*" >>%q; }\n' "$log"
  printf 'rm -f %q %q\n' "$done_ok" "$done_err"
  printf 'log "session %s started"\n' "$name"
  # Watchdog: stop the session when Claude touches a marker, or at the time limit.
  printf '( for ((i = 0; i < %d; i += 5)); do [[ -e %q || -e %q ]] && { sleep 5; break; }; sleep 5; done\n' \
    "$timeout" "$done_ok" "$done_err"
  printf '  if [[ -e %q ]]; then log "published (%s)"; elif [[ -e %q ]]; then log "FAILED: Claude reported an error; claude --resume %s shows why"; else log "FAILED: no answer after %ss; claude --resume %s shows why"; fi\n' \
    "$done_ok" "$name" "$done_err" "$name" "$timeout" "$name"
  printf '  pkill -f %q ) &\n' "$name"
  # Pre-approve what the refresh needs. An artifact publish still asks for approval, and
  # only auto mode answers that without a person (dontAsk refuses it). MCP servers are
  # not loaded.
  printf '%q --model %q --name %q --permission-mode auto --strict-mcp-config --allowedTools %q %q %q %q %q -- %q\n' \
    "$claude_bin" "$model" "$name" "Read" \
    "Bash(.venv/bin/litellm-lens export --site out/artifact --fragment)" \
    "Bash(touch $done_ok)" "Bash(touch $done_err)" "Artifact" "$prompt"
  echo 'wait'
  if ((!foreground)); then
    # Close this Terminal window once the shell has exited (found by its tty, so other
    # windows are left alone).
    # shellcheck disable=SC2016
    echo 'nohup osascript -e "delay 2" -e "tell application \"Terminal\" to close (every window whose tty of selected tab is \"$(tty)\")" >/dev/null 2>&1 &'
  fi
  echo 'exit 0'
} >"$session"
chmod 700 "$session"

log "opening session $name"
if ((foreground)); then
  exec "$session"
fi
# -g keeps Terminal in the background; the window closes when the session ends if the
# Terminal profile's "When the shell exits" setting allows it.
open -g -a Terminal "$session"
