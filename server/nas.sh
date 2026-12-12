#!/bin/sh
# Runs the coach server on your NAS. Run on the Mac, from anywhere:
#
#   server/nas.sh deploy   run the tests, copy the server to the NAS, (re)build and start it
#   server/nas.sh check    is it up, reachable over Tailscale only, and set to come back after a reboot?
#   server/nas.sh pair     print a one-time pairing code for the phone
#   server/nas.sh notify-test  send a test notification to the phone
#   server/nas.sh set-key  store the OpenRouter API key in the NAS's .env (typed hidden) and restart
#   server/nas.sh set-calendar NAME  store a calendar's private iCal feed URL (typed hidden) as CALENDAR_NAME, restart;
#                                    an empty URL removes the calendar
#   server/nas.sh logs     last 50 log lines
#
# Logs in as NAS (user@host); sudo only where needed, so expect a password prompt or two.
# NAS, TS_IP and LAN_IP come from the environment or server/nas.env (untracked; copy nas.env.example).
# Lives in /srv/appdata/coach on the NAS (dataset tank/appdata); the database is in its data/ folder.
set -eu

DIR=/srv/appdata/coach
cd "$(dirname "$0")"

# Variables already set in the environment win over nas.env.
ENV_NAS=${NAS-} ENV_TS_IP=${TS_IP-} ENV_LAN_IP=${LAN_IP-}
if [ -f nas.env ]; then . ./nas.env; fi
NAS=${ENV_NAS:-${NAS-}} TS_IP=${ENV_TS_IP:-${TS_IP-}} LAN_IP=${ENV_LAN_IP:-${LAN_IP-}}
for var in NAS TS_IP LAN_IP; do
    eval "[ -n \"\${$var}\" ]" || {
        echo "nas.sh: $var is not set. Copy server/nas.env.example to server/nas.env and fill it in, or export $var." >&2
        exit 2
    }
done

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
        --exclude __pycache__ --exclude /data/ --exclude /.env --exclude /tests/ --exclude /nas.sh --exclude "/nas.env*" \
        ./ "$NAS:$DIR/"
    echo "== Build and start"
    # .env is printed with the API key and the calendar feed URLs masked.
    nas "cd $DIR && { [ -f .env ] || echo \"COACH_HOST=\$(tailscale ip -4)\" > .env; } \
        && chmod 600 .env && sed -e 's/^OPENROUTER_API_KEY=.*/OPENROUTER_API_KEY=(set)/' \
            -e 's/^\(CALENDAR_[A-Z0-9_]*\)=.*/\1=(set)/' .env \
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
set-key)
    # Read without echo, and sent over SSH's stdin so it never appears in a command line or the terminal.
    printf 'OpenRouter API key (input hidden): '
    stty -echo; read -r key; stty echo; echo
    [ -n "$key" ] || { echo "nas.sh: no key given" >&2; exit 2; }
    printf 'OPENROUTER_API_KEY=%s\n' "$key" | ssh $SSH_OPTS "$NAS" \
        "cd $DIR && umask 077 && { grep -v '^OPENROUTER_API_KEY=' .env || true; cat; } > .env.new && mv .env.new .env"
    unset key
    echo "== Restart with the key"
    nas "cd $DIR && $DOCKER compose up -d --force-recreate && sleep 3 && $DOCKER compose logs --tail 5 coach"
    ;;
set-calendar)
    # NAME becomes CALENDAR_<NAME>: work, personal. The URL is a secret, so it is read and sent like the API key.
    name=$(printf '%s' "${2:-}" | tr '[:lower:]' '[:upper:]')
    printf '%s' "$name" | grep -Eq '^[A-Z0-9_]{1,30}$' || { echo "nas.sh: give a calendar name: set-calendar work" >&2; exit 2; }
    printf 'Feed URL for %s (input hidden; empty removes it): ' "$2"
    stty -echo; read -r url; stty echo; echo
    case "$url" in ''|https://*) ;; *) echo "nas.sh: the feed URL must start with https://" >&2; exit 2 ;; esac
    { [ -z "$url" ] || printf 'CALENDAR_%s=%s\n' "$name" "$url"; } | ssh $SSH_OPTS "$NAS" \
        "cd $DIR && umask 077 && { grep -v '^CALENDAR_$name=' .env || true; cat; } > .env.new && mv .env.new .env"
    unset url
    echo "== Restart with the calendars"
    nas "cd $DIR && $DOCKER compose up -d --force-recreate && sleep 3 && $DOCKER compose logs --tail 5 coach"
    ;;
pair)
    nas "cd $DIR && $DOCKER compose exec coach python -m coach pair-code"
    ;;
notify-test)
    nas "cd $DIR && $DOCKER compose exec coach python -m coach notify-test"
    ;;
logs)
    nas "cd $DIR && $DOCKER compose logs --tail 50 coach"
    ;;
*)
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
