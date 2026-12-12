#!/usr/bin/env bash
# Installs the LED grid as a systemd service that runs as you (not root).
# Run it on the Pi, as your normal user, from anywhere:
#     bash deploy/install-service.sh
# It asks for sudo to write two files:
#     /etc/udev/rules.d/99-pio.rules        lets the gpio group use /dev/pio0
#     /etc/systemd/system/ledgrid.service   starts the daemon on boot
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(id -un)"

if [ "$USER_NAME" = "root" ]; then
    echo "Run this as your normal user, without sudo." >&2
    exit 1
fi
if [ ! -x "$DIR/.venv/bin/ledgrid" ]; then
    echo "$DIR/.venv/bin/ledgrid is missing. Install first: see 'Setup on the Pi' in the README." >&2
    exit 1
fi
if [ ! -f "$DIR/config.toml" ] || [ ! -f "$DIR/.env" ]; then
    echo "config.toml or .env is missing in $DIR. Copy the example files and fill them in." >&2
    exit 1
fi

echo 'SUBSYSTEM=="*-pio", GROUP="gpio", MODE="0660"' | sudo tee /etc/udev/rules.d/99-pio.rules >/dev/null
sudo udevadm control --reload-rules
sudo udevadm trigger
sudo usermod -aG gpio "$USER_NAME"

sudo tee /etc/systemd/system/ledgrid.service >/dev/null <<EOF
[Unit]
Description=LED Grid display
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/ledgrid run
Restart=on-failure
RestartSec=5
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable ledgrid.service
sudo systemctl restart ledgrid.service
echo "Installed. Watch it with:  journalctl -u ledgrid -f"
