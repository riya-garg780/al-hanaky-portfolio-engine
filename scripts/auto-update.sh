#!/usr/bin/env bash
# Keeps a running deployment (e.g. a Codespace) in step with GitHub:
# every INTERVAL seconds it checks origin/main and, when there are new commits,
# pulls them and rebuilds/restarts the services. Log: auto-update.log
#
#   Start:  bash scripts/auto-update.sh --background
#   Status: tail -n 20 auto-update.log
#   Stop:   bash scripts/auto-update.sh --stop
cd "$(dirname "$0")/.." || exit 1
INTERVAL="${AUTO_UPDATE_INTERVAL:-60}"
BRANCH="${AUTO_UPDATE_BRANCH:-main}"
PIDFILE=".auto-update.pid"
LOG="auto-update.log"

running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

case "${1:-}" in
  --stop)
    if running; then kill "$(cat "$PIDFILE")" && rm -f "$PIDFILE" && echo "Auto-update stopped."; else echo "Auto-update is not running."; fi
    exit 0 ;;
  --background)
    if running; then echo "Auto-update is already running (pid $(cat "$PIDFILE")). Log: $LOG"; exit 0; fi
    setsid nohup bash "$0" >>"$LOG" 2>&1 < /dev/null &
    sleep 1; echo "Auto-update started: checks GitHub every ${INTERVAL}s. Log: $LOG"; exit 0 ;;
esac

if running && [ "$(cat "$PIDFILE")" != "$$" ]; then echo "Already running."; exit 0; fi
echo $$ > "$PIDFILE"
trap 'rm -f "$PIDFILE"' EXIT
log() { echo "$(date -u '+%Y-%m-%d %H:%M:%S') $*"; }
log "auto-update watching origin/$BRANCH every ${INTERVAL}s"

while true; do
  if git fetch -q origin "$BRANCH" 2>/dev/null; then
    local_rev=$(git rev-parse HEAD); remote_rev=$(git rev-parse "origin/$BRANCH")
    if [ "$local_rev" != "$remote_rev" ]; then
      log "new version $(git log -1 --format='%h %s' "origin/$BRANCH")"
      if git merge --ff-only -q "origin/$BRANCH"; then
        [ -f .env ] || cp .env.demo .env
        log "rebuilding and restarting services…"
        if docker compose up -d --build --remove-orphans; then
          log "update applied — refresh the browser in a minute"
        else
          log "ERROR: rebuild failed; the previous version may still be running (see lines above)"
        fi
      else
        log "ERROR: cannot fast-forward (files were edited in this copy). Run: git status"
      fi
    fi
  else
    log "warning: could not reach GitHub; will retry"
  fi
  sleep "$INTERVAL"
done
