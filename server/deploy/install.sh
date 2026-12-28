#!/bin/bash
# Installs the coach server's deploy-from-GitHub timer on the NAS or the public server. Run with sudo, as the account that owns
# /srv/appdata/coach; from the Mac, `server/nas.sh install-deploy` copies this folder over and runs it.
#
#   sudo bash install.sh <health-url>   an address of the server that answers 401: http://<tailscale-ip>:8765/today,
#                                       or on the public server https://<domain>/today, so HTTPS has to work too
#
# Installs /usr/local/bin/coach-deploy, /etc/coach-deploy.conf and coach-deploy.{service,timer}, starts the timer,
# then runs one deploy and shows how it went. Run it again to pick up changes to coach-deploy.
set -euo pipefail

HEALTH_URL=${1:?usage: sudo bash install.sh <health-url>}
case "$HEALTH_URL" in http://*|https://*) ;; *) echo "install.sh: $HEALTH_URL isn't a URL" >&2; exit 2 ;; esac
RUN_AS=${SUDO_USER:?run with sudo from the account that owns /srv/appdata/coach}
HERE=$(cd "$(dirname "$0")" && pwd)

[ "$(id -u)" = 0 ] || { echo "install.sh: run with sudo" >&2; exit 2; }
for cmd in curl python3 rsync tar docker; do
    command -v "$cmd" > /dev/null || { echo "install.sh: $cmd is missing" >&2; exit 2; }
done
docker compose version > /dev/null || { echo "install.sh: docker compose is missing" >&2; exit 2; }
getent group docker > /dev/null || { echo "install.sh: there is no docker group" >&2; exit 2; }

install -m 755 "$HERE/coach-deploy" /usr/local/bin/coach-deploy
cat > /etc/coach-deploy.conf <<EOF
# Read by /usr/local/bin/coach-deploy. Written by install.sh; run it again rather than editing by hand.
REPO=Blowoffvalve/health-coach
BRANCH=main
CHECK=server-tests
APP_DIR=/srv/appdata/coach
STATE_DIR=/srv/appdata/coach-deploy
HEALTH_URL=$HEALTH_URL
EOF
chmod 644 /etc/coach-deploy.conf
# Readable by everyone (nas-report shows status); holds code and commit ids only, never .env or data.
install -d -o "$RUN_AS" -g "$(id -gn "$RUN_AS")" -m 755 /srv/appdata/coach-deploy

cat > /etc/systemd/system/coach-deploy.service <<EOF
[Unit]
Description=Deploy the coach server from GitHub
After=network-online.target docker.service tailscaled.service
Wants=network-online.target

[Service]
Type=oneshot
User=$RUN_AS
# Docker for this service only: $RUN_AS itself stays out of the docker group.
SupplementaryGroups=docker
ExecStart=/usr/local/bin/coach-deploy
NoNewPrivileges=yes
PrivateTmp=yes
TimeoutStartSec=25min
EOF

cat > /etc/systemd/system/coach-deploy.timer <<EOF
[Unit]
Description=Deploy the coach server from GitHub every 2 minutes

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now coach-deploy.timer
echo "== One deploy now"
systemctl start coach-deploy.service || true
journalctl -u coach-deploy.service -n 10 --no-pager
echo "== Status: $(cat /srv/appdata/coach-deploy/status 2>/dev/null || echo 'none yet')"
systemctl list-timers coach-deploy.timer --no-pager
