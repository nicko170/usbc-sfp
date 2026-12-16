#!/usr/bin/env bash
# Install the viewer as a systemd service and publish it on the tailnet (never on a public interface).
#   bash tools/viewer/install.sh            # live PCB worktree (default)
#   VIEWER_SRC=main bash tools/viewer/install.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PORT="${VIEWER_PORT:-8742}"
UNIT=/etc/systemd/system/opensfp-viewer.service
SRC_ARG="--live"
[ "${VIEWER_SRC:-live}" = "main" ] && SRC_ARG=""
TS_IP="$(tailscale ip -4 | head -1)"
TS_NAME="$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"

(cd "$HERE" && { [ -d node_modules/three ] || npm ci --no-audit --no-fund; })

write_unit() {  # $1 = bind address
  cat > "$UNIT" <<UNIT
[Unit]
Description=OpenSFP-USB rev2 board viewer (tailnet only)
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$HERE
ExecStart=/usr/bin/python3 $HERE/serve.py $SRC_ARG --bind $1 --port $PORT
Environment=PYTHONUNBUFFERED=1
Environment=HOME=/root
Restart=always
RestartSec=5
Nice=10

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now opensfp-viewer.service
  systemctl restart opensfp-viewer.service
}

write_unit 127.0.0.1
if timeout 25 tailscale serve --bg --https=443 "http://127.0.0.1:$PORT" >/tmp/opensfp-viewer-ts.log 2>&1; then
  URL="https://$TS_NAME/"
else
  echo "tailscale serve (HTTPS) unavailable: $(tail -3 /tmp/opensfp-viewer-ts.log)" >&2
  echo "falling back to binding the Tailscale IP $TS_IP" >&2
  write_unit "$TS_IP"
  URL="http://$TS_NAME:$PORT/"
fi
for i in $(seq 1 30); do
  curl -fsS -o /dev/null "http://127.0.0.1:$PORT/build.json" 2>/dev/null && break
  curl -fsS -o /dev/null "http://$TS_IP:$PORT/build.json" 2>/dev/null && break
  sleep 1
done
echo "OpenSFP viewer: $URL"
