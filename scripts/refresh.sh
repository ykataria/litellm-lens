#!/usr/bin/env bash
# Rebuild the dashboard on a schedule (launchd, cron, systemd).
#
# Usage: scripts/refresh.sh [--sample]
#   --sample   use invented sample data (no database needed)
#
# Publishing to a claude.ai artifact is not done here: Claude Code's Artifact tool
# is not available to headless runs. See docs/refresh-and-scheduling.md.
#
# Environment:
#   LITELLM_LENS_BIN       CLI to run (default <repo>/.venv/bin/litellm-lens)
#   LITELLM_LENS_LOG_DIR   where refresh.log goes (default <repo>/logs)
#   LITELLM_LENS_SITE_DIR  if set, out/site/* is copied here for a web server
# Database settings come from the environment or <repo>/.env, as for the CLI.
set -euo pipefail

usage() { sed -n '4,8p' "$0" | sed 's/^# \{0,1\}//'; }

sample=()
for arg in "$@"; do
  case "$arg" in
    --sample) sample=(--sample) ;;
    -h | --help) usage; exit 0 ;;
    *) echo "unknown option: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

# Run from the repo root so the CLI finds .env and relative paths work under cron/launchd.
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"

bin="${LITELLM_LENS_BIN:-$repo/.venv/bin/litellm-lens}"
log_dir="${LITELLM_LENS_LOG_DIR:-$repo/logs}"
log="$log_dir/refresh.log"
lock="out/.refresh.lock"
mkdir -p out "$log_dir"

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$log"; }
fail() { log "FAILED: $*"; exit 1; }

# Run one step, sending its output to stdout and the log; stop on failure.
step() {
  local name="$1"; shift
  log "step: $name"
  local rc=0
  "$@" 2>&1 | tee -a "$log" || rc=$?
  [[ $rc -eq 0 ]] || fail "$name (exit $rc)"
}

# One run at a time. mkdir is atomic; a lock older than 2 hours is a crashed run.
if ! mkdir "$lock" 2>/dev/null; then
  if [[ -n "$(find "$lock" -maxdepth 0 -mmin +120 2>/dev/null)" ]]; then
    log "removing stale lock $lock"
    rm -rf "$lock"
    mkdir "$lock" || fail "could not take lock $lock"
  else
    log "another refresh is running ($lock exists); skipping this run"
    exit 0
  fi
fi
trap 'rm -rf "$lock"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Keep the log small: one old copy, rotated past 1 MB.
if [[ -f "$log" ]] && (($(wc -c <"$log") > 1048576)); then
  mv -f "$log" "$log.1"
fi

log "refresh start (pid $$, args: ${*:-none})"
[[ -x "$bin" ]] || fail "litellm-lens not found at $bin (set LITELLM_LENS_BIN)"

# One database pass writes both: a file to open locally and a folder to host.
step "export" "$bin" export ${sample[@]+"${sample[@]}"} --out out/dashboard.html --site out/site

# Copy to the web server's folder: write beside it, then rename each file into place,
# so the server never serves a half-written file.
if [[ -n "${LITELLM_LENS_SITE_DIR:-}" ]]; then
  # Runs inside step's pipeline, where set -e does not apply: check each command.
  # It is called indirectly, through step.
  # shellcheck disable=SC2317,SC2329
  copy_site() {
    local dest="${LITELLM_LENS_SITE_DIR%/}" tmp f
    mkdir -p "$dest" || return 1
    # Temp folder inside the destination: same filesystem (so mv is a rename) and no
    # write access needed to the parent folder.
    tmp="$(mktemp -d "$dest/.incoming.XXXXXX")" || return 1
    cp -R out/site/* "$tmp/" || { rm -rf "$tmp"; return 1; }
    for f in "$tmp"/*; do
      mv -f "$f" "$dest/" || { rm -rf "$tmp"; return 1; }
    done
    rmdir "$tmp"
    echo "copied out/site to $dest"
  }
  step "copy to $LITELLM_LENS_SITE_DIR" copy_site
fi

log "refresh done"
