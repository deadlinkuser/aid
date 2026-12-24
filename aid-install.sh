#!/usr/bin/env bash
set -euo pipefail

APP_NAME="aid"
IMAGE="ghcr.io/deadlinkuser/aid:latest"
INSTALL_DIR="$HOME/containers/$APP_NAME"
DATA_DIR="$INSTALL_DIR/data"
BACKUP_DIR="$HOME/backups/$APP_NAME"
PORT="8480"

mkdir -p "$INSTALL_DIR" "$DATA_DIR" "$BACKUP_DIR"

backup_data() {
  local stamp
  stamp="$(date +%Y%m%d-%H%M%S)"
  tar -czf "$BACKUP_DIR/${APP_NAME}-backup-${stamp}.tar.gz" -C "$INSTALL_DIR" data
  echo "[AID] Backup saved to $BACKUP_DIR/${APP_NAME}-backup-${stamp}.tar.gz"
}

if [[ "${1:-}" == "--backup" ]]; then
  backup_data
  exit 0
fi

if [[ "${1:-}" == "--uninstall" ]]; then
  backup_data
  systemctl --user stop "${APP_NAME}.service" "${APP_NAME}-upgrade.path" 2>/dev/null || true
  systemctl --user disable "${APP_NAME}.service" "${APP_NAME}-upgrade.path" 2>/dev/null || true
  podman rm -f "$APP_NAME" 2>/dev/null || true
  echo "[AID] Stopped and removed container. Data preserved in $DATA_DIR."
  exit 0
fi

if [[ "${1:-}" == "--upgrade" ]]; then
  backup_data
  podman pull "$IMAGE" || true
  systemctl --user restart "${APP_NAME}.service"
  echo "[AID] Upgrade complete!"
  exit 0
fi

echo "=== AID (All Inclusive Dashboard) Setup ==="
read -r -p "Allow other devices on your home Wi-Fi/network to open this dashboard? (y/N): " LAN_CHOICE
BIND_ADDR="127.0.0.1"
ENV_ARGS=""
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
SOCK_MOUNT=""
if [[ -S "$USER_SOCK" ]]; then
  SOCK_MOUNT="-v ${USER_SOCK}:/run/podman/podman.sock:Z"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/Containerfile" ]]; then
  podman build -t "$IMAGE" "$SCRIPT_DIR"
else
  podman pull "$IMAGE"
fi

mkdir -p "$HOME/.config/systemd/user"
cat << UNIT > "$HOME/.config/systemd/user/${APP_NAME}.service"
[Unit]
Description=AID — All Inclusive Dashboard
After=network-online.target podman.socket

[Service]
Restart=always
RestartSec=3
ExecStartPre=-/usr/bin/podman rm -f ${APP_NAME}
ExecStart=/usr/bin/podman run --rm --name ${APP_NAME} \
  --label io.containers.autoupdate=registry \
  -p ${BIND_ADDR}:${PORT}:8480 \
  -v ${DATA_DIR}:/data:Z \
  -v ${HOME}/containers:/host-containers:Z \
  ${SOCK_MOUNT} \
  ${IMAGE}
ExecStop=/usr/bin/podman stop -t 10 ${APP_NAME}

[Install]
WantedBy=default.target
UNIT

cat << PATHUNIT > "$HOME/.config/systemd/user/${APP_NAME}-upgrade.path"
[Unit]
Description=Watch for AID 1-Click Dashboard Upgrade Trigger

[Path]
PathExists=${DATA_DIR}/.upgrade_requested

[Install]
WantedBy=default.target
PATHUNIT

cat << UPGUNIT > "$HOME/.config/systemd/user/${APP_NAME}-upgrade.service"
[Unit]
Description=Run AID Dashboard Upgrade

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'rm -f "${DATA_DIR}/.upgrade_requested" && "${INSTALL_DIR}/aid-install.sh" --upgrade'
UPGUNIT

cp "$0" "$INSTALL_DIR/aid-install.sh"
chmod +x "$INSTALL_DIR/aid-install.sh"

cat << CTRLPATH > "$HOME/.config/systemd/user/${APP_NAME}-control.path"
[Unit]
Description=Watch for AID Start/Stop Container Requests

[Path]
PathExists=${DATA_DIR}/.control_requested

[Install]
WantedBy=default.target
CTRLPATH

cat << CTRLSVC > "$HOME/.config/systemd/user/${APP_NAME}-control.service"
[Unit]
Description=Execute AID Start/Stop Container Request

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'if [ -f "${DATA_DIR}/.control_requested" ]; then ExecStart=/bin/bash -c 'if [ -f "${DATA_DIR}/.control_requested" ]; then REQ=\$(cat "${DATA_DIR}/.control_requested"); rm -f "${DATA_DIR}/.control_requested"; ACT="\${REQ%%:*}"; SVC="\${REQ##*:}"; case "\$ACT:\$SVC" in start:abr|start:ave|start:avf|start:jellyfin|stop:abr|stop:ave|stop:avf|stop:jellyfin|restart:abr|restart:ave|restart:avf|restart:jellyfin) systemctl --user "\$ACT" "\${SVC}.service" ;; esac; fi'

cat << THRPATH > "$HOME/.config/systemd/user/${APP_NAME}-throttle.path"
[Unit]
Description=Watch for AID Quiet Mode Throttle Requests

[Path]
PathExists=${DATA_DIR}/.throttle_requested

[Install]
WantedBy=default.target
THRPATH

cat << THRSVC > "$HOME/.config/systemd/user/${APP_NAME}-throttle.service"
[Unit]
Description=Apply AID Quiet Mode Resource Limits

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'if [ -f "${DATA_DIR}/.throttle_requested" ]; then MODE=$(cat "${DATA_DIR}/.throttle_requested"); rm -f "${DATA_DIR}/.throttle_requested"; for c in abr ave avf jellyfin; do if podman container exists "$c" 2>/dev/null; then if [ "$MODE" = "quiet" ]; then podman update --cpus=1.0 --memory=1536m "$c" 2>/dev/null || true; else podman update --cpus=0 --memory=0 "$c" 2>/dev/null || true; fi; fi; done; fi'
THRSVC

systemctl --user daemon-reload
systemctl --user enable --now "${APP_NAME}.service" "${APP_NAME}-upgrade.path" "${APP_NAME}-control.path" "${APP_NAME}-throttle.path"
loginctl enable-linger "$USER" 2>/dev/null || true
echo ""
echo "[AID] Ready! Open in your browser on port ${PORT}"
