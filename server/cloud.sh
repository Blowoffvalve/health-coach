#!/bin/sh
# Runs the coach server on your public server. Run on the Mac, from anywhere:
#
#   server/cloud.sh setup    prepare a new machine (once, as root)
#   server/cloud.sh deploy   run the tests, copy the code to the server, (re)build and start it (by hand: merging to
#                          main deploys by itself once install-deploy has run)
#   server/cloud.sh install-deploy  install or update the server's deploy-from-GitHub timer (server/deploy/ as on main)
#   server/cloud.sh set-ntfy  send a phone message through ntfy at every deploy (topic typed hidden), then a test one
#   server/cloud.sh check    is it up, reachable only the way it should be, and set to come back after a reboot?
#   server/cloud.sh pair     print a one-time pairing code for the phone
#   server/cloud.sh pair-readonly  a one-time code for a token that can only read (for Claude on the Mac)
#   server/cloud.sh admin-link  a one-time sign-in link for the admin page (it also asks for an authenticator code)
#   server/cloud.sh reset-authenticator  lost authenticator: signs the admin out everywhere, prints a link to set up a new one
#   server/cloud.sh set-admin-ntfy  the admin's own ntfy topic (typed hidden), for sign-in requests, running costs and the
#                          app's signing key, then a test message
#   server/cloud.sh notify-test  send a test notification to the phone
#   server/cloud.sh set-key  store the OpenRouter API key in the server's .env (typed hidden) and restart
#   server/cloud.sh set-openai-key  the same for the OpenAI API key, which writes down what owners say
#   server/cloud.sh set-github-token  store the GitHub token bug reports are filed with (typed hidden) and restart
#   server/cloud.sh copy-db <file>  a copy of the running database on the Mac (health data: keep it out of the repo)
#   server/cloud.sh report   how deploys go, how fresh the admin's data is, which prompts went out (no readings)
#   server/cloud.sh logs     last 50 log lines
#
# Logs in as coach@DOMAIN; sudo only where needed. DOMAIN comes from the environment or server/cloud.env (untracked; copy
# cloud.env.example). Lives in /srv/appdata/coach on the server; the database is in its data/ folder.
set -eu

DIR=/srv/appdata/coach
cd "$(dirname "$0")"

# A DOMAIN already set in the environment wins over cloud.env.
ENV_DOMAIN=${DOMAIN-}
if [ -f cloud.env ]; then . ./cloud.env; fi
DOMAIN=${ENV_DOMAIN:-${DOMAIN-}}
[ -n "$DOMAIN" ] || {
    echo "cloud.sh: DOMAIN is not set. Copy server/cloud.env.example to server/cloud.env and fill it in, or export DOMAIN." >&2
    exit 2
}
LOGIN=coach@$DOMAIN
HEALTH_URL=https://$DOMAIN/today
SERVICES='coach caddy'

# One SSH connection for the whole command, so the login password is asked once.
CONTROL="$HOME/.ssh/coach-%C"
SSH_OPTS="-o ControlMaster=auto -o ControlPath=$CONTROL -o ControlPersist=60"
on_server() { ssh $SSH_OPTS -t "$LOGIN" "$@"; }
# Plain docker if you are in the docker group, else sudo. (Past `ssh -t … 'sudo …'` once gave a bare root
# shell instead of running the command: if a lone `#` prompt appears, type exit and try again.)
DOCKER='$(docker info >/dev/null 2>&1 && echo docker || echo "sudo docker")'

# What a new .env starts with; run on the server. Later deploys leave the file alone.
# HOSTING_USD: the server and its backups, about 7 euros a month with tax.
NEW_ENV="printf '%s\n' COACH_URL=https://$DOMAIN HOSTING_USD=8 COMPOSE_FILE=compose.yaml:compose.public.yaml"

case "${1:-}" in
setup)
    ssh "root@$DOMAIN" 'f=$(mktemp) && cat > "$f" && bash "$f" < /dev/null; e=$?; rm -f "$f"; exit $e' < deploy/setup-cloud.sh
    ;;
deploy)
    echo "== Tests"
    ../python.sh -m unittest discover -s tests -t . -q
    echo "== Folder $DIR on the server"
    on_server "sudo install -d -o \"\$(id -un)\" -g \"\$(id -gn)\" $DIR $DIR/data"
    echo "== Copy"
    # data/ and .env stay as they are on the server; --delete only removes old code.
    rsync -a --delete -e "ssh $SSH_OPTS" \
        --exclude __pycache__ --exclude /data/ --exclude /.env --exclude /tests/ \
        --exclude /cloud.sh --exclude "/cloud.env*" \
        --exclude /deploy/ --exclude /REVISION ./ "$LOGIN:$DIR/"
    # What GET /status names as running: this commit, +dirty with uncommitted changes in server/.
    revision="local:$(git rev-parse --short HEAD)$(git diff --quiet HEAD -- . || echo +dirty)"
    on_server "echo $revision > $DIR/REVISION"
    echo "== Build and start"
    # .env is printed with its secrets masked.
    on_server "cd $DIR && { [ -f .env ] || $NEW_ENV > .env; } \
        && chmod 600 .env && sed -e 's/^\(OPEN[A-Z]*_API_KEY\)=.*/\1=(set)/' -e 's/^GITHUB_TOKEN=.*/GITHUB_TOKEN=(set)/' \
            -e 's/^\(SIGN_IN_NTFY_[A-Z]*\)=.*/\1=(set)/' -e 's/^\(ADMIN_NTFY_[A-Z]*\)=.*/\1=(set)/' .env \
        && $DOCKER compose up -d --build && sleep 3 && $DOCKER compose logs --tail 5 $SERVICES"
    echo "Next: server/cloud.sh check"
    ;;
install-deploy)
    # Always main's deploy script as GitHub has it, never this checkout's: a branch checked out here could
    # otherwise install an older or unmerged script.
    git fetch -q origin main
    echo "== server/deploy from origin/main ($(git rev-parse --short origin/main))"
    git diff --quiet origin/main -- deploy || echo "   (this checkout's server/deploy differs; installing main's)"
    src=$(mktemp -d)
    trap 'rm -rf "$src"' EXIT
    git -C "$(git rev-parse --show-toplevel)" archive origin/main:server/deploy | tar -xf - -C "$src"
    rsync -a --delete -e "ssh $SSH_OPTS" "$src/" "$LOGIN:coach-deploy-install/"
    echo "== Install (sudo)"
    on_server "sudo bash coach-deploy-install/install.sh $HEALTH_URL && rm -rf coach-deploy-install"
    ;;
set-ntfy)
    # The topic is as good as a password (anyone who knows it reads the messages): typed hidden, sent over SSH's
    # stdin, stored mode 600 for the deploy service only.
    stty -echo
    printf 'ntfy topic URL, e.g. https://ntfy.sh/<topic> (input hidden): '; read -r url; echo
    printf 'Access token, or Enter for none (input hidden): '; read -r token; echo
    stty echo
    printf '%s' "$url" | grep -Eq "^https?://[^[:space:]'\"\\\\]+$" || { echo "cloud.sh: that isn't a URL" >&2; exit 2; }
    printf '%s' "$token" | grep -Eq '^[A-Za-z0-9_-]*$' || { echo "cloud.sh: a token has only letters, digits, _ and -" >&2; exit 2; }
    on_server "grep -q notify-test /usr/local/bin/coach-deploy" 2>/dev/null \
        || { echo "cloud.sh: the deploy timer is missing or old: run server/cloud.sh install-deploy first" >&2; exit 2; }
    printf "NTFY_URL='%s'\nNTFY_TOKEN='%s'\n" "$url" "$token" | ssh $SSH_OPTS "$LOGIN" \
        "umask 077 && cat > /srv/appdata/coach-deploy/ntfy.new && mv /srv/appdata/coach-deploy/ntfy.new /srv/appdata/coach-deploy/ntfy"
    unset url token
    echo "== Test message"
    on_server "/usr/local/bin/coach-deploy notify-test" && echo "Sent: check your phone."
    ;;
set-admin-ntfy)
    # The server would lose the topic it uses now while its code doesn't know this one.
    ssh -n $SSH_OPTS "$LOGIN" "grep -q ADMIN_NTFY_URL $DIR/coach/__main__.py" \
        || { echo "cloud.sh: the server can't be reached, or its code is older than this command: deploy it first" >&2; exit 2; }
    # Typed hidden and sent over SSH's stdin, as in set-ntfy. HTTPS only: whoever sees the topic can read it, and a redirect from
    # HTTP would lose the messages.
    stty -echo
    printf "The admin's own ntfy topic URL, e.g. https://ntfy.sh/<topic> (input hidden): "; read -r url; echo
    printf 'Access token, or Enter for none (input hidden): '; read -r token; echo
    stty echo
    printf '%s\n' "$url" | grep -Eq '^https://[A-Za-z0-9.:-]+/[A-Za-z0-9_/-]+$' \
        || { echo "cloud.sh: that isn't the https:// address of a topic" >&2; exit 2; }
    printf '%s\n' "$token" | grep -Eq '^[A-Za-z0-9_-]*$' || { echo "cloud.sh: a token has only letters, digits, _ and -" >&2; exit 2; }
    # SIGN_IN_NTFY_*: the deploys' topic, which these messages went to before.
    printf 'ADMIN_NTFY_URL=%s\nADMIN_NTFY_TOKEN=%s\n' "$url" "$token" | ssh $SSH_OPTS "$LOGIN" \
        "cd $DIR && umask 077 && { grep -v -e '^ADMIN_NTFY_' -e '^SIGN_IN_NTFY_' .env || true; cat; } > .env.new && mv .env.new .env"
    unset url token
    echo "== Restart with it"
    on_server "cd $DIR && $DOCKER compose up -d --force-recreate && sleep 3 && $DOCKER compose logs --tail 5 coach"
    echo "== Test message: \"Someone is asking to sign in.\" (nobody is)"
    on_server "cd $DIR && $DOCKER compose exec coach python -m coach ask-test" && echo "Check your phone."
    ;;
check)
    code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$1" || true; }
    echo "HTTPS (expect 401: up, and refusing requests without a token): $(code "$HEALTH_URL")"
    echo "Plain HTTP (expect 308: sent to HTTPS): $(code "http://$DOMAIN/today")"
    echo "Past the proxy, port 8765 (expect 000: no answer): $(code "http://$DOMAIN:8765/today")"
    on_server "cd $DIR && $DOCKER compose ps --format '{{.Name}} {{.Status}}' \
        && echo \"docker starts at boot: \$(systemctl is-enabled docker)\" \
        && echo \"deploys from GitHub: \$(systemctl is-active coach-deploy.timer)\" \
        && sudo ufw status"
    ;;
set-key|set-openai-key|set-github-token)
    # Read without echo, and sent over SSH's stdin so it never appears in a command line or the terminal.
    if [ "$1" = set-key ]; then name=OPENROUTER_API_KEY what='OpenRouter API key'
    elif [ "$1" = set-openai-key ]; then name=OPENAI_API_KEY what='OpenAI API key'
    else name=GITHUB_TOKEN what='GitHub token (fine-grained, Issues read and write on the repo only)'; fi
    printf '%s (input hidden): ' "$what"
    stty -echo; read -r key; stty echo; echo
    [ -n "$key" ] || { echo "cloud.sh: nothing given" >&2; exit 2; }
    printf '%s=%s\n' "$name" "$key" | ssh $SSH_OPTS "$LOGIN" \
        "cd $DIR && umask 077 && { grep -v '^$name=' .env || true; cat; } > .env.new && mv .env.new .env"
    unset key
    echo "== Restart with it"
    on_server "cd $DIR && $DOCKER compose up -d --force-recreate && sleep 3 && $DOCKER compose logs --tail 5 coach"
    ;;
pair)
    on_server "cd $DIR && $DOCKER compose exec coach python -m coach pair-code"
    ;;
pair-readonly)
    on_server "cd $DIR && $DOCKER compose exec coach python -m coach pair-code --read-only"
    ;;
admin-link|reset-authenticator)
    on_server "cd $DIR && $DOCKER compose exec coach python -m coach $1"
    ;;
notify-test)
    on_server "cd $DIR && $DOCKER compose exec coach python -m coach notify-test"
    ;;
copy-db)
    # A consistent copy, made by SQLite whether or not the server runs, then removed from the server.
    to=${2:?usage: server/cloud.sh copy-db <file>}
    case "$to" in /*) ;; *) to="$OLDPWD/$to" ;; esac
    trap 'on_server "cd $DIR && $DOCKER compose run --rm --no-deps -T coach rm -f /data/copy-for-mac.db"' EXIT  # also if the copy fails
    on_server "cd $DIR && $DOCKER compose run --rm --no-deps -T coach python -c \"import os, sqlite3; p = '/data/copy-for-mac.db'; os.path.exists(p) and os.remove(p); sqlite3.connect('/data/coach.db').execute('VACUUM INTO ?', (p,)); os.chmod(p, 0o644)\""
    (umask 077 && rsync -e "ssh $SSH_OPTS" "$LOGIN:$DIR/data/copy-for-mac.db" "$to")
    chmod 600 "$to"
    echo "Copied to $to"
    ;;
report)
    on_server "cd /srv/appdata/coach-deploy && echo \"last deploy: \$(cat status 2>/dev/null)\"; echo \"failed: \$(cat failed 2>/dev/null || echo none)\"; \
        echo \"deploy timer: \$(systemctl is-active coach-deploy.timer)\"; cd $DIR && $DOCKER compose exec coach python -m coach report"
    ;;
logs)
    on_server "cd $DIR && $DOCKER compose logs --tail 50 $SERVICES"
    ;;
*)
    sed -n '2,25p' "$(basename "$0")" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
