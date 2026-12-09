#!/bin/sh
# Runs the coach server on the NAS. Run on the Mac, from anywhere:
#
#   server/nas.sh deploy   run the tests, copy the server to the NAS, (re)build and start it
#   server/nas.sh check    is it up, reachable over Tailscale only, and set to come back after a reboot?
#   server/nas.sh pair     print a one-time pairing code for the phone
#   server/nas.sh logs     last 50 log lines
#
# Logs in as you (NAS=user@your-nas by default); sudo only where needed, so expect a password prompt or two.
# Lives in /srv/appdata/coach on the NAS (dataset tank/appdata); the database is in its data/ folder.
set -eu

NAS=${NAS:-user@your-nas}
DIR=/srv/appdata/coach
TS_IP=100.x.y.z # the NAS on Tailscale
LAN_IP=192.168.x.y # the NAS on Ethernet
cd "$(dirname "$0")"

# One SSH connection for the whole command, so the login password is asked once.
CONTROL="$HOME/.ssh/coach-nas-%C"
SSH_OPTS="-o ControlMaster=auto -o ControlPath=$CONTROL -o ControlPersist=60"
nas() { ssh $SSH_OPTS -t "$NAS" "$@"; }
# Plain docker if you are in the docker group, else sudo. (Past `ssh -t … 'sudo …'` once gave a bare root
# shell instead of running the command: if a lone `#` prompt appears, type exit and try again.)
DOCKER='$(docker info >/dev/null 2>&1 && echo docker || echo "sudo docker")'

case "${1:-}" in
deploy)
    echo "== Tests"
    python3 -m unittest discover -s tests -t . -q
    echo "== Folder $DIR on the NAS"
    nas "sudo install -d -o \"\$(id -un)\" -g \"\$(id -gn)\" $DIR $DIR/data"
    echo "== Copy"
    # data/ and .env stay as they are on the NAS; --delete only removes old code.
    rsync -a --delete -e "ssh $SSH_OPTS" \
        --exclude __pycache__ --exclude /data/ --exclude /.env --exclude /tests/ --exclude /nas.sh \
        ./ "$NAS:$DIR/"
    echo "== Build and start"
    nas "cd $DIR && { [ -f .env ] || echo \"COACH_HOST=\$(tailscale ip -4)\" > .env; } && echo \"\$(cat .env)\" \
        && $DOCKER compose up -d --build && sleep 3 && $DOCKER compose logs --tail 5 coach"
    echo "Next: server/nas.sh check"
    ;;
check)
    echo "== From this Mac over Tailscale (expect 401: up, and refusing requests without a token)"
    curl -s -o /dev/null -w '%{http_code}' --max-time 10 "http://$TS_IP:8765/today" || printf ' (no answer)'
    echo
    echo "== On the NAS"
    nas "cd $DIR && $DOCKER compose ps --format '{{.Name}} {{.Status}}' \
        && echo \"docker starts at boot: \$(systemctl is-enabled docker)\" \
        && echo \"restart policy: \$($DOCKER inspect -f '{{.HostConfig.RestartPolicy.Name}}' \$($DOCKER compose ps -q coach))\" \
        && printf 'LAN address %s:8765 (expect refused): ' $LAN_IP \
        && { timeout 5 bash -c '</dev/tcp/$LAN_IP/8765' 2>/dev/null && echo 'OPEN: fix this' || echo refused; }"
    ;;
pair)
    nas "cd $DIR && $DOCKER compose exec coach python -m coach pair-code"
    ;;
logs)
    nas "cd $DIR && $DOCKER compose logs --tail 50 coach"
    ;;
*)
    sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
