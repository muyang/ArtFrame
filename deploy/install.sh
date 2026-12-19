#!/usr/bin/env bash
# ArtFrame with Docker, for a public site: PostgreSQL, the API, the buyer website, the content console and Caddy (HTTPS).
# Run on the server, from the repository. It needs three DNS names under one domain that already point at this server.
#
#   bash deploy/install.sh --domain www.example.com --console-domain console.example.com --api-domain api.example.com
#       Writes deploy/.env with random secrets (an existing deploy/.env is kept as it is), builds the images,
#       starts everything and waits for the API. Without the three options it asks for the names.
#       --install-docker   on Linux, first install Docker Engine with Docker's own script (needs root)
#       --open-signup      let buyers create accounts from the start (otherwise switch it on in Website admin > Settings)
#   bash deploy/install.sh update     rebuild and restart after `git pull` (back up first: deploy/backup.sh)
#   bash deploy/install.sh status     container state and API readiness
#   bash deploy/install.sh logs [service]
#   bash deploy/install.sh stop       stop the containers; data stays in the Docker volumes
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_FILE=deploy/.env
COMPOSE=(docker compose -f deploy/compose.yaml --env-file "$ENV_FILE")

say()  { printf '\033[1m[artframe]\033[0m %s\n' "$*"; }
fail() { printf '\033[31m[artframe] %s\033[0m\n' "$*" >&2; exit 1; }
secret() { od -An -N20 -tx1 /dev/urandom | tr -d ' \n'; }          # 40 hex characters
setting() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1; }

need_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    [ "${INSTALL_DOCKER:-0}" = 1 ] || fail "Docker is not installed. Install Docker Engine 24+ with the Compose plugin (https://docs.docker.com/engine/install/), or run this again with --install-docker on Linux."
    [ "$(uname -s)" = Linux ] || fail "--install-docker works on Linux only. On macOS or Windows install Docker Desktop."
    [ "$(id -u)" = 0 ] || fail "--install-docker needs root: run with sudo."
    say "Installing Docker Engine with Docker's installation script (https://get.docker.com)…"
    curl -fsSL https://get.docker.com -o /tmp/get-docker.sh && sh /tmp/get-docker.sh && rm -f /tmp/get-docker.sh
  fi
  docker compose version >/dev/null 2>&1 || fail "The Docker Compose plugin (v2) is missing: https://docs.docker.com/compose/install/"
  docker info >/dev/null 2>&1 || fail "Docker is installed but not reachable. Start it, or run this as a user allowed to use Docker (sudo, or the docker group)."
}

ask() {   # ask <prompt> <variable>: keeps a value given on the command line
  local current="${!2:-}"
  [ -n "$current" ] && return 0
  [ -t 0 ] || fail "Missing $1. Give it on the command line (see: bash deploy/install.sh --help)."
  read -r -p "$1: " current
  printf -v "$2" '%s' "$current"
}

check_name() {
  printf '%s' "$1" | grep -Eq '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$' || fail "\"$1\" is not a DNS name like www.example.com (no https://, no path, lower case)."
}

write_env() {
  ask "Buyer website name, e.g. www.example.com" DOMAIN
  ask "Content console name, e.g. console.example.com" CONSOLE_DOMAIN
  ask "API name, e.g. api.example.com" API_DOMAIN
  check_name "$DOMAIN"; check_name "$CONSOLE_DOMAIN"; check_name "$API_DOMAIN"
  [ "$DOMAIN" != "$CONSOLE_DOMAIN" ] && [ "$DOMAIN" != "$API_DOMAIN" ] && [ "$CONSOLE_DOMAIN" != "$API_DOMAIN" ] || fail "The three names must be different."
  umask 077
  cat > "$ENV_FILE" <<ENV
# Written by deploy/install.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ). Keep this file private and backed up.
ARTFRAME_DOMAIN=$DOMAIN
ARTFRAME_CONSOLE_DOMAIN=$CONSOLE_DOMAIN
ARTFRAME_API_DOMAIN=$API_DOMAIN
POSTGRES_PASSWORD=$(secret)
# Shared secret given to frames when they are installed.
ARTFRAME_BOOTSTRAP_TOKEN=$(secret)
# Needed once, in the browser, to create the first owner account.
ARTFRAME_SETUP_TOKEN=$(secret)
ARTFRAME_METRICS_TOKEN=$(secret)
ARTFRAME_OPEN_SIGNUP=${OPEN_SIGNUP:-0}
ARTFRAME_COMMERCE_SANDBOX=0
ARTFRAME_ARTIST_SIGNUP=0
# AI services are set in Website admin > AI services. Keys given here are only the fallback.
# ARTFRAME_OPENAI_API_KEY=
# ARTFRAME_VIDEO_API_KEY=
ARTFRAME_VERSION=local
ENV
  chmod 600 "$ENV_FILE"
  say "Wrote $ENV_FILE with new random secrets."
}

wait_ready() {
  local waited=0
  say "Waiting for the API…"
  until "${COMPOSE[@]}" exec -T api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health',timeout=4).status==200 else 1)" >/dev/null 2>&1; do
    waited=$((waited + 3))
    if [ "$waited" -ge 180 ]; then
      "${COMPOSE[@]}" logs --tail 40 api >&2 || true
      fail "The API did not become ready in 3 minutes. Its last log lines are above; it refuses to start on unsafe settings and says which."
    fi
    sleep 3
  done
}

up() {
  say "Building images and starting containers (the first build takes several minutes)…"
  "${COMPOSE[@]}" up -d --build
  wait_ready
}

cmd_install() {
  DOMAIN="" CONSOLE_DOMAIN="" API_DOMAIN="" OPEN_SIGNUP=0 INSTALL_DOCKER=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --domain) DOMAIN="${2:-}"; shift;;
      --console-domain) CONSOLE_DOMAIN="${2:-}"; shift;;
      --api-domain) API_DOMAIN="${2:-}"; shift;;
      --open-signup) OPEN_SIGNUP=1;;
      --install-docker) INSTALL_DOCKER=1;;
      *) fail "Unknown option: $1";;
    esac
    shift
  done
  need_docker
  if [ -f "$ENV_FILE" ]; then
    say "Keeping the existing $ENV_FILE (delete it yourself to start over; its secrets protect the existing data)."
  else
    write_env
  fi
  up
  local site console api
  site="$(setting ARTFRAME_DOMAIN)"; console="$(setting ARTFRAME_CONSOLE_DOMAIN)"; api="$(setting ARTFRAME_API_DOMAIN)"
  say "ArtFrame is running."
  cat <<DONE
  Buyer website     https://$site
  Content console   https://$console
  API               https://$api

  Next:
  1. Open https://$console and create the first owner account. It asks for the setup token:
       grep ARTFRAME_SETUP_TOKEN $ENV_FILE
  2. In Website admin: check products and prices, open sign-up when the store opens, and connect the
     image and video models under AI services.
  3. Frames are installed with the API address https://$api and ARTFRAME_BOOTSTRAP_TOKEN from $ENV_FILE.
  4. Schedule backups:  deploy/backup.sh /var/backups/artframe   (see docs/deployment.md)

  HTTPS certificates are issued on first visit; this needs the three names to resolve to this server
  and ports 80 and 443 to be open.
DONE
}

need_env() { [ -f "$ENV_FILE" ] || fail "$ENV_FILE not found: run bash deploy/install.sh first."; }

command="${1:-install}"
case "$command" in -h|--help) shift;; --*) command=install;; *) [ $# -gt 0 ] && shift;; esac
case "$command" in
  install) cmd_install "$@";;
  update)  need_docker; need_env; up; "${COMPOSE[@]}" exec -T api python -m app.migrations --status; say "Updated.";;
  status)  need_docker; need_env; "${COMPOSE[@]}" ps; wait_ready && say "The API is ready.";;
  logs)    need_docker; need_env; "${COMPOSE[@]}" logs --tail 200 -f "$@";;
  stop)    need_docker; need_env; "${COMPOSE[@]}" down; say "Stopped. Data is kept in the Docker volumes; start again with: bash deploy/install.sh update";;
  -h|--help|help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//';;
  *) fail "Unknown command: $command (use install, update, status, logs or stop)";;
esac
