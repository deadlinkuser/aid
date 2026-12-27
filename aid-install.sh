#!/usr/bin/env bash
set -euo pipefail
# [NOTE] Keep ~/aid-install.sh synced with latest main during --upgrade
if [[ "${1:-}" == "--upgrade" && -z "${AID_SELF_SYNCED:-}" ]]; then
  RAW_URL="https://raw.githubusercontent.com/deadlinkuser/aid/main/aid-install.sh"
  if curl -fsSL "$RAW_URL" -o "$HOME/aid-install.sh.tmp" 2>/dev/null && grep -q "set -euo pipefail" "$HOME/aid-install.sh.tmp"; then
    mv "$HOME/aid-install.sh.tmp" "$HOME/aid-install.sh" && chmod +x "$HOME/aid-install.sh"
    export AID_SELF_SYNCED=1
    exec "$HOME/aid-install.sh" "$@"
  fi
  rm -f "$HOME/aid-install.sh.tmp"
fi

APP_NAME="aid"
RUNTIME="podman"
IMAGE="ghcr.io/deadlinkuser/aid:latest"
INSTALL_DIR="$HOME/containers/$APP_NAME"
DATA_DIR="$INSTALL_DIR/data"
BACKUP_DIR="$HOME/backups/$APP_NAME"
JF_BACKUP_DIR="$HOME/backups/jellyfin"
QUADLET_DIR="$HOME/.config/containers/systemd"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"
PORT="8480"

mkdir -p "$INSTALL_DIR" "$DATA_DIR" "$BACKUP_DIR" "$JF_BACKUP_DIR" "$QUADLET_DIR" "$SYSTEMD_USER_DIR"

backup_data() {
  local stamp
  stamp="$(date +%Y%m%d-%H%M%S)"
  tar -czf "$BACKUP_DIR/${APP_NAME}-backup-${stamp}.tar.gz" -C "$INSTALL_DIR" data
  echo "[AID] Backup saved to $BACKUP_DIR/${APP_NAME}-backup-${stamp}.tar.gz"
}

case "${1:-}" in
  --backup)
    backup_data
    exit 0
    ;;
  --uninstall)
    backup_data
    systemctl --user stop "${APP_NAME}.service" "${APP_NAME}-upgrade.path" "${APP_NAME}-control.path" "${APP_NAME}-throttle.path" 2>/dev/null || true
    systemctl --user disable "${APP_NAME}-upgrade.path" "${APP_NAME}-control.path" "${APP_NAME}-throttle.path" 2>/dev/null || true
    rm -f "$QUADLET_DIR/${APP_NAME}.container" \
          "$SYSTEMD_USER_DIR/${APP_NAME}.service" \
          "$SYSTEMD_USER_DIR/${APP_NAME}-upgrade.path" \
          "$SYSTEMD_USER_DIR/${APP_NAME}-upgrade.service" \
          "$SYSTEMD_USER_DIR/${APP_NAME}-control.path" \
          "$SYSTEMD_USER_DIR/${APP_NAME}-control.service" \
          "$SYSTEMD_USER_DIR/${APP_NAME}-throttle.path" \
          "$SYSTEMD_USER_DIR/${APP_NAME}-throttle.service"
    systemctl --user daemon-reload
    podman rm -f "$APP_NAME" 2>/dev/null || true
    echo "[AID] Stopped and removed Quadlet & container. Data preserved in $DATA_DIR."
    exit 0
    ;;
  --upgrade)
    backup_data
    podman pull "$IMAGE" || true
    systemctl --user restart "${APP_NAME}.service"
    "$RUNTIME" image prune -f >/dev/null 2>&1 || true
    echo "[AID] Upgrade complete!"
    exit 0
    ;;
esac

for cmd in podman python3 systemctl tar; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[AID] Error: '$cmd' is missing. On Debian 13, install it with: sudo apt update && sudo apt install -y podman python3 uidmap"
    exit 1
  fi
done

echo "=== AID (All Inclusive Dashboard) Setup ==="
read -r -p "Allow other devices on your home Wi-Fi/network to open this dashboard? (y/N): " LAN_CHOICE
BIND_ADDR="127.0.0.1"

if [[ "${LAN_CHOICE,,}" == "y" ]]; then
  BIND_ADDR="0.0.0.0"
  read -r -p "Choose a dashboard username (leave blank to skip login): " WEB_USER
  if [[ -n "$WEB_USER" ]]; then
    read -r -s -p "Choose a dashboard password: " WEB_PASS
    echo ""
    python3 -c '
import hashlib, json, secrets, sys
u, p, out = sys.argv[1], sys.argv[2], sys.argv[3]
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac("sha256", p.encode("utf-8"), salt, 200_000).hex()
with open(out, "w", encoding="utf-8") as f:
    json.dump({"username": u, "salt": salt.hex(), "pw_hash": digest}, f, indent=2)
' "$WEB_USER" "$WEB_PASS" "$DATA_DIR/auth.json"
    chmod 600 "$DATA_DIR/auth.json"
  fi
fi

USER_SOCK="/run/user/$(id -u)/podman/podman.sock"
systemctl --user enable --now podman.socket 2>/dev/null || true
for _ in 1 2 3 4 5; do
  [[ -S "$USER_SOCK" ]] && break
  sleep 0.5
done

SOCK_LINE=""
if [[ -S "$USER_SOCK" ]]; then
  SOCK_LINE="Volume=${USER_SOCK}:/run/podman/podman.sock:Z"
else
  echo "[AID] Warning: podman.sock not found at ${USER_SOCK}. Container start/stop buttons may be limited."
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/Containerfile" ]]; then
  podman build -t "$IMAGE" "$SCRIPT_DIR"
else
  podman pull "$IMAGE"
fi

if [[ -f "${BASH_SOURCE[0]:-}" ]]; then
  cp "${BASH_SOURCE[0]}" "$INSTALL_DIR/aid-install.sh"
  chmod +x "$INSTALL_DIR/aid-install.sh"
fi

rm -f "$SYSTEMD_USER_DIR/${APP_NAME}.service"

cat << QUADLET > "$QUADLET_DIR/${APP_NAME}.container"
[Unit]
Description=AID — All Inclusive Dashboard
After=network-online.target podman.socket
Wants=podman.socket

[Container]
Image=${IMAGE}
ContainerName=${APP_NAME}
AutoUpdate=registry
PublishPort=${BIND_ADDR}:${PORT}:8480
Volume=${DATA_DIR}:/data:Z
Volume=${HOME}/containers:/host-containers:Z
Volume=${HOME}/backups:/host-backups:Z
Volume=${HOME}/.config/containers/systemd:/host-quadlets:Z
${SOCK_LINE}

[Service]
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
QUADLET

cat << PATHUNIT > "$SYSTEMD_USER_DIR/${APP_NAME}-upgrade.path"
[Unit]
Description=Watch for AID 1-Click Dashboard Upgrade Trigger

[Path]
PathExists=${DATA_DIR}/.upgrade_requested

[Install]
WantedBy=default.target
PATHUNIT

cat << UPGUNIT > "$SYSTEMD_USER_DIR/${APP_NAME}-upgrade.service"
[Unit]
Description=Run AID Dashboard Upgrade

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'rm -f "${DATA_DIR}/.upgrade_requested" && "${INSTALL_DIR}/aid-install.sh" --upgrade'
UPGUNIT

cat << CTRLPATH > "$SYSTEMD_USER_DIR/${APP_NAME}-control.path"
[Unit]
Description=Watch for AID Start/Stop Container Requests

[Path]
PathExists=${DATA_DIR}/.control_requested

[Install]
WantedBy=default.target
CTRLPATH

cat << 'CTRLSVC' > "$SYSTEMD_USER_DIR/${APP_NAME}-control.service"
[Unit]
Description=Execute AID Start/Stop Container Request

[Service]
Type=oneshot
Environment=DATA_DIR=%h/containers/aid/data
ExecStart=/bin/bash -c 'if [ -f "$DATA_DIR/.control_requested" ]; then REQ=$(cat "$DATA_DIR/.control_requested"); rm -f "$DATA_DIR/.control_requested"; ACT="${REQ%%:*}"; SVC="${REQ##*:}"; case "$ACT:$SVC" in start:abr|start:ave|start:avf|start:jellyfin|stop:abr|stop:ave|stop:avf|stop:jellyfin|restart:abr|restart:ave|restart:avf|restart:jellyfin) systemctl --user daemon-reload; systemctl --user "$ACT" "$SVC.service" ;; upgrade:abr|upgrade:ave|upgrade:avf) [ -x "$HOME/${SVC}-install.sh" ] && "$HOME/${SVC}-install.sh" --upgrade ;; upgrade:jellyfin) [ -x "$HOME/jellyfin-install.sh" ] && "$HOME/jellyfin-install.sh" --upgrade ;; esac; fi'
CTRLSVC

cat << THRPATH > "$SYSTEMD_USER_DIR/${APP_NAME}-throttle.path"
[Unit]
Description=Watch for AID Quiet Mode Throttle Requests

[Path]
PathExists=${DATA_DIR}/.throttle_requested

[Install]
WantedBy=default.target
THRPATH

cat << 'THRSVC' > "$SYSTEMD_USER_DIR/${APP_NAME}-throttle.service"
[Unit]
Description=Apply AID Quiet Mode Resource Limits

[Service]
Type=oneshot
Environment=DATA_DIR=%h/containers/aid/data
ExecStart=/bin/bash -c 'if [ -f "$DATA_DIR/.throttle_requested" ]; then MODE=$(cat "$DATA_DIR/.throttle_requested"); rm -f "$DATA_DIR/.throttle_requested"; for c in abr ave avf jellyfin; do if podman container exists "$c" 2>/dev/null; then if [ "$MODE" = "quiet" ]; then podman update --cpus=1.0 --memory=1536m "$c" 2>/dev/null || true; else podman update --cpus=0 --memory=0 "$c" 2>/dev/null || true; fi; fi; done; fi'
THRSVC

systemctl --user daemon-reload
systemctl --user restart "${APP_NAME}.service"
    "$RUNTIME" image prune -f >/dev/null 2>&1 || true
systemctl --user enable --now "${APP_NAME}-upgrade.path" "${APP_NAME}-control.path" "${APP_NAME}-throttle.path"
loginctl enable-linger "$USER" 2>/dev/null || true

echo ""
echo "[AID] Ready! Open in your browser at: http://localhost:${PORT}"
