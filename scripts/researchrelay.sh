#!/usr/bin/env bash
# Start, stop, restart, run in the foreground, or check the local ResearchRelay service (macOS/Linux).
# Usage: scripts/researchrelay.sh {start|stop|restart|status|run} [port]
# Env:   RESEARCHRELAY_ENV (conda/mamba env name, default "researchrelay")
set -euo pipefail

action="${1:-}"
port="${2:-8000}"
env_name="${RESEARCHRELAY_ENV:-researchrelay}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log="$root/.runtime/serve.log"

pids() {
  { lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null || true
    pgrep -f "researchrelay serve.*--port $port( |$)" 2>/dev/null || true
  } | sort -u
}

# The command that runs `researchrelay serve`: the active environment first, then mamba or conda.
launcher() {
  if command -v researchrelay >/dev/null 2>&1; then echo "researchrelay"
  elif command -v mamba >/dev/null 2>&1; then echo "mamba run -n $env_name researchrelay"
  elif command -v conda >/dev/null 2>&1; then echo "conda run --no-capture-output -n $env_name researchrelay"
  else echo "No researchrelay, mamba or conda found on PATH; activate the environment first." >&2; exit 1
  fi
}

stop_service() {
  local found
  found="$(pids)"
  if [ -z "$found" ]; then echo "ResearchRelay is not running on port $port."; return 0; fi
  # shellcheck disable=SC2086
  kill $found 2>/dev/null || true
  for _ in $(seq 1 20); do [ -z "$(pids)" ] && break; sleep 0.5; done
  if [ -n "$(pids)" ]; then
    # shellcheck disable=SC2046
    kill -9 $(pids) 2>/dev/null || true
  fi
  echo "Stopped ResearchRelay on port $port."
}

start_service() {
  if [ -n "$(pids)" ]; then echo "Already running on port $port (PIDs: $(pids | tr '\n' ' '))."; return 0; fi
  local command
  command="$(launcher)"
  mkdir -p "$root/.runtime"
  cd "$root"
  # shellcheck disable=SC2086
  nohup $command serve --port "$port" >"$log" 2>&1 &
  for _ in $(seq 1 30); do
    if curl -fs -o /dev/null "http://127.0.0.1:$port/api/health"; then
      echo "ResearchRelay running at http://127.0.0.1:$port/ (log: $log)"; return 0
    fi
    sleep 1
  done
  echo "Did not become ready; see $log" >&2; exit 1
}

# Used by the VS Code task: stop a stale background service, then serve in this terminal.
# Closing the terminal ends the service.
run_foreground() {
  local command
  command="$(launcher)"
  stop_service
  cd "$root"
  trap stop_service EXIT
  # shellcheck disable=SC2086
  $command serve --port "$port"
}

case "$action" in
  start)   start_service ;;
  stop)    stop_service ;;
  restart) stop_service; start_service ;;
  run)     run_foreground ;;
  status)
    if [ -n "$(pids)" ]; then echo "Running on port $port (PIDs: $(pids | tr '\n' ' '))."; else echo "Not running on port $port."; fi ;;
  *) echo "Usage: $0 {start|stop|restart|status|run} [port]" >&2; exit 2 ;;
esac
