#!/usr/bin/env bash
# Install the ArtFrame agent and a full-screen player on a Raspberry Pi (Raspberry Pi OS Bookworm, desktop).
#
# Run from a checkout of this repository on the Pi:
#   sudo ARTFRAME_API=https://api.example.com ARTFRAME_BOOTSTRAP_TOKEN=... deploy/pi/install.sh
# Optional: ARTFRAME_DEVICE_SN (default AF-<cpu serial>), KIOSK_USER (default: the desktop user, uid 1000),
#           ARTFRAME_CACHE_MB (default 2048).
# Uninstall:  sudo deploy/pi/install.sh --uninstall
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PREFIX=/opt/artframe-agent
STATE=/var/lib/artframe
CONF=/etc/artframe/agent.env
KIOSK_USER="${KIOSK_USER:-$(getent passwd 1000 | cut -d: -f1)}"
KIOSK_HOME="$(getent passwd "$KIOSK_USER" | cut -d: -f6)"

if [ "${1:-}" = "--uninstall" ]; then
  systemctl disable --now artframe-agent.service 2>/dev/null || true
  rm -f /etc/systemd/system/artframe-agent.service "$KIOSK_HOME/.config/autostart/artframe-kiosk.desktop"
  systemctl daemon-reload
  rm -rf "$PREFIX"
  echo "removed the agent and kiosk. Kept $STATE (credentials, cache) and $CONF; delete them to forget this frame."
  exit 0
fi

: "${ARTFRAME_API:?set ARTFRAME_API (the API domain), e.g. https://api.example.com}"
: "${ARTFRAME_BOOTSTRAP_TOKEN:?set ARTFRAME_BOOTSTRAP_TOKEN (from the server's deploy/.env)}"
case "$ARTFRAME_API" in https://*) ;; http://127.0.0.1*|http://localhost*) ;; *) echo "ARTFRAME_API must use https:// (or localhost for testing)"; exit 1;; esac
SERIAL="$(awk '/^Serial/ {print $3}' /proc/cpuinfo 2>/dev/null | tail -c 9 | tr 'a-f' 'A-F')"
SN="${ARTFRAME_DEVICE_SN:-AF-${SERIAL:-$(hostname | tr -cd 'A-Za-z0-9-' | cut -c1-20)}}"
[[ "$SN" =~ ^[A-Za-z0-9-]{3,64}$ ]] || { echo "invalid device serial: $SN"; exit 1; }

echo "[1/5] packages"
apt-get update -qq
apt-get install -y -qq python3-venv ca-certificates curl unclutter >/dev/null
BROWSER="$(command -v chromium-browser || command -v chromium || true)"
if [ -z "$BROWSER" ]; then apt-get install -y -qq chromium >/dev/null; BROWSER="$(command -v chromium)"; fi

echo "[2/5] agent -> $PREFIX"
id artframe >/dev/null 2>&1 || useradd --system --home "$STATE" --shell /usr/sbin/nologin artframe
install -d -o artframe -g artframe -m 700 "$STATE"
install -d -m 755 "$PREFIX"
install -m 644 "$REPO/apps/device-agent/agent.py" "$REPO/apps/device-agent/player.html" "$REPO/apps/device-agent/requirements.txt" "$PREFIX/"
python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install -q --upgrade pip
"$PREFIX/venv/bin/pip" install -q -r "$PREFIX/requirements.txt"

echo "[3/5] configuration -> $CONF"
install -d -m 755 /etc/artframe
umask 077
cat > "$CONF" <<CONF
ARTFRAME_API=$ARTFRAME_API
ARTFRAME_BOOTSTRAP_TOKEN=$ARTFRAME_BOOTSTRAP_TOKEN
ARTFRAME_DEVICE_SN=$SN
ARTFRAME_CACHE_MB=${ARTFRAME_CACHE_MB:-2048}
CONF
chown root:artframe "$CONF"; chmod 640 "$CONF"
umask 022

echo "[4/5] service artframe-agent"
cat > /etc/systemd/system/artframe-agent.service <<UNIT
[Unit]
Description=ArtFrame device agent
Wants=network-online.target
After=network-online.target

[Service]
User=artframe
Group=artframe
EnvironmentFile=$CONF
ExecStart=$PREFIX/venv/bin/python $PREFIX/agent.py --api \${ARTFRAME_API} --sn \${ARTFRAME_DEVICE_SN} --runtime $STATE --host 127.0.0.1 --port 8080
Restart=always
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$STATE
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now artframe-agent.service

echo "[5/5] kiosk for $KIOSK_USER"
install -d -o "$KIOSK_USER" -g "$KIOSK_USER" "$KIOSK_HOME/.config/autostart"
cat > "$KIOSK_HOME/.config/autostart/artframe-kiosk.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=ArtFrame player
Exec=sh -c 'until curl -fs http://127.0.0.1:8080/status >/dev/null; do sleep 2; done; exec $BROWSER --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble --check-for-update-interval=31536000 --autoplay-policy=no-user-gesture-required --incognito http://127.0.0.1:8080'
X-GNOME-Autostart-enabled=true
DESKTOP
chown "$KIOSK_USER:$KIOSK_USER" "$KIOSK_HOME/.config/autostart/artframe-kiosk.desktop"
command -v raspi-config >/dev/null && raspi-config nonint do_blanking 1 || true   # keep the screen on

sleep 3
echo
echo "Installed. Device serial: $SN"
echo "Pairing code (also shown on screen after reboot):"
curl -fs http://127.0.0.1:8080/status | python3 -c "import json,sys; print('  ', json.load(sys.stdin).get('pair_code') or '(waiting for the server; see: journalctl -u artframe-agent -f)')" || true
echo "Reboot to start the full-screen player:  sudo reboot"
