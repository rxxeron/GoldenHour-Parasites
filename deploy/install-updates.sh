#!/bin/bash
# Run once on the server, from the repository: sudo deploy/install-updates.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
owner=$(stat -c %U "$here")

cat > /etc/systemd/system/goldenhour-update.service <<UNIT
[Unit]
Description=Put the newest tested version of Golden Hour online
After=docker.service network-online.target
[Service]
Type=oneshot
User=$owner
ExecStart=/bin/bash $here/update.sh
UNIT

cat > /etc/systemd/system/goldenhour-update.timer <<UNIT
[Unit]
Description=Look for a new version of Golden Hour
[Timer]
OnBootSec=30
OnUnitInactiveSec=20
AccuracySec=1
[Install]
WantedBy=timers.target
UNIT

systemctl daemon-reload
systemctl enable --now goldenhour-update.timer
