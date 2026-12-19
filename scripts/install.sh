#!/usr/bin/env bash
# ArtFrame without Docker: install, start and stop on one machine (macOS or Linux).
# For development, a demo, or a trial on a private network (for example a Tailscale address).
# It runs in development mode (SQLite, plain HTTP, test accounts on request): for a public site use deploy/install.sh.
#
#   bash scripts/install.sh                      install dependencies and build the websites
#   bash scripts/install.sh start [options]      start in the background
#       --host <address>   address other devices use to reach this machine (default 127.0.0.1)
#       --demo             create the four test accounts (member, artist, member + artist, administrator)
#       --no-agent         do not start the simulated frames
#   bash scripts/install.sh stop                 stop what `start` started
#   bash scripts/install.sh status               show whether the websites and the API answer
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
RUNTIME="$ROOT/.runtime"
LOG="$RUNTIME/install-start.log"

say()  { printf '\033[1m[artframe]\033[0m %s\n' "$*"; }
fail() { printf '\033[31m[artframe] %s\033[0m\n' "$*" >&2; exit 1; }

check_tools() {
  command -v python3 >/dev/null 2>&1 || fail "python3 is required (3.9 or newer)."
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || fail "Python 3.9 or newer is required; found $(python3 --version 2>&1)."
  python3 -c 'import venv, ensurepip' 2>/dev/null || fail "Python's venv module is missing. On Debian/Ubuntu: sudo apt install python3-venv"
  # scripts/dev.py finds Node 22+ on PATH, in ~/.nvm, or at ARTFRAME_NODE.
  NODE="$(python3 -c 'from scripts.dev import node_binary; print(node_binary())' 2>/dev/null)" \
    || fail "Node.js 22 or newer is required. Install it (https://nodejs.org or: nvm install 22), or set ARTFRAME_NODE=/path/to/node."
  export PATH="$(dirname "$NODE"):$PATH"
  command -v npm >/dev/null 2>&1 || fail "npm was not found next to $NODE."
}

host_of() {   # the --host value among the arguments, else 127.0.0.1
  local host=127.0.0.1
  while [ $# -gt 0 ]; do
    case "$1" in --host) host="${2:-}"; shift;; --host=*) host="${1#--host=}";; esac
    shift || true
  done
  printf '%s' "$host"
}

answers() { curl -fsS -o /dev/null --max-time 3 "$1" 2>/dev/null; }

cmd_install() {
  check_tools
  say "Python $(python3 -c 'import platform; print(platform.python_version())'), Node $("$NODE" --version)"
  say "Installing dependencies and building the websites (a few minutes the first time)…"
  bash scripts/setup.sh
  say "Installed. Start with:  bash scripts/install.sh start --host <this machine's address> --demo"
}

cmd_start() {
  check_tools
  [ -x apps/api/.venv/bin/python ] && [ -d apps/web/node_modules ] || fail "Not installed yet. Run: bash scripts/install.sh"
  local host; host="$(host_of "$@")"
  [ -n "$host" ] || fail "--host needs an address."
  if answers "http://$host:8000/api/health" || answers "http://$host:3000/zh"; then
    fail "Something already answers on $host (ports 3000 or 8000). If it is ArtFrame, stop it first: bash scripts/install.sh stop"
  fi
  mkdir -p "$RUNTIME"
  rm -f "$RUNTIME/stop-request"
  say "Starting (log: $LOG)…"
  nohup python3 scripts/dev.py "$@" > "$LOG" 2>&1 &
  local pid=$! waited=0
  while :; do
    kill -0 "$pid" 2>/dev/null || { tail -n 20 "$LOG" >&2; fail "ArtFrame stopped while starting. The lines above are the end of $LOG."; }
    if answers "http://$host:3000/zh" && answers "http://$host:8000/api/health"; then break; fi
    waited=$((waited + 2))
    [ "$waited" -lt 240 ] || fail "Still not answering after 4 minutes. See $LOG."
    sleep 2
  done
  say "Running."
  printf '  Buyer website     http://%s:3000\n  Content console   http://%s:3001/zh/console\n  API               http://%s:8000/docs\n' "$host" "$host" "$host"
  case " $* " in *" --demo "*) printf '  Test accounts     member@ / artist@ / duo@ / admin@artframe.test, password artframe-test-2026\n';; esac
  printf '  Stop with         bash scripts/install.sh stop\n'
}

cmd_stop() {
  check_tools
  python3 scripts/dev.py --stop
}

cmd_status() {
  local host; host="$(host_of "$@")"
  local name url all=0
  for pair in "Buyer website|http://$host:3000/zh" "Content console|http://$host:3001/zh/console" "API|http://$host:8000/api/health"; do
    name="${pair%%|*}"; url="${pair#*|}"
    if answers "$url"; then printf '  %-16s up     %s\n' "$name" "$url"; else printf '  %-16s down   %s\n' "$name" "$url"; all=1; fi
  done
  return "$all"
}

command="${1:-install}"
[ $# -gt 0 ] && shift
case "$command" in
  install) cmd_install "$@";;
  start)   cmd_start "$@";;
  stop)    cmd_stop;;
  status)  cmd_status "$@";;
  -h|--help|help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//';;
  *) fail "Unknown command: $command (use install, start, stop or status)";;
esac
