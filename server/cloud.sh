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
#   server/cloud.sh publish-app [--trial]  test, build and sign the Android app from this commit of main, and publish it:
#                          every paired phone installs it by itself (the server must be deployed first), and a GitHub
#                          Release has it for first installs. --trial: only the admin's phone, and a draft Release
#   server/cloud.sh release-app <version>  give a build on trial to every phone, and make its GitHub Release public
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

# The app's GitHub Release for version $code, tagged v$code. On trial it is a draft, which only the repo's owner sees.
GITHUB_REPO=${GITHUB_REPO:-Blowoffvalve/health-coach}
# Prints none, or "draft" or "public" and coach.apk once that is uploaded.
github_state() {
    if found=$(gh release view "v$code" -R "$GITHUB_REPO" --json isDraft,assets \
        --jq '[(if .isDraft then "draft" else "public" end), (.assets[] | select(.state == "uploaded") | .name)] | join(" ")' 2>&1); then
        echo "$found"
    else
        case "$found" in *"release not found"*) echo none ;; *) echo "$found" >&2; return 1 ;; esac
    fi
}
github_public() {
    gh release edit "v$code" -R "$GITHUB_REPO" --draft=false --latest || return 1
    # Older drafts are trials that will never be released: the server has dropped them too.
    for old in $(gh release list -R "$GITHUB_REPO" --limit 100 --json tagName,isDraft --jq '.[] | select(.isDraft) | .tagName' \
        | sed -n 's/^v\([0-9][0-9]*\)$/\1/p'); do
        [ "$old" -ge "$code" ] || gh release delete "v$old" -R "$GITHUB_REPO" --yes || true
    done
}
# Each step can be repeated: a public Release is complete, as it is made public last.
release_to_github() {
    state=$(github_state) || return 1
    case "$state" in
        public*) return 0 ;;
        none) gh release create "v$code" -R "$GITHUB_REPO" --draft --target "$commit" --title "Coach $name ($code)" --notes-file - <<NOTES || return 1
The Coach app for Android, version $name ($code), built from commit $commit.

[How to install it](https://github.com/$GITHUB_REPO#install-the-app). Later versions come from your coach server by themselves.

- SHA-256 of \`coach.apk\`: \`$sha256\`
- SHA-256 of the signing certificate: \`$signer\`
NOTES
            ;;
    esac
    gh release upload "v$code" "$apk" -R "$GITHUB_REPO" --clobber || return 1
    if [ -n "$trial" ]; then echo "A draft until server/cloud.sh release-app $code"; else github_public; fi
}

# What a new .env starts with; run on the server. Later deploys leave the file alone.
# HOSTING_USD: the server and its backups, about 7 euros a month with tax.
NEW_ENV="printf '%s\n' COACH_URL=https://$DOMAIN HOSTING_USD=8 COMPOSE_FILE=compose.yaml:compose.public.yaml"

case "${1:-}" in
setup)
    ssh "root@$DOMAIN" 'f=$(mktemp) && cat > "$f" && bash "$f" < /dev/null; e=$?; rm -f "$f"; exit $e' < deploy/setup-cloud.sh
    ;;
deploy)
    echo "== Tests"
    python3 -m unittest discover -s tests -t . -q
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
publish-app)
    trial=${2-}
    case "$trial" in ''|--trial) ;; *) echo "cloud.sh: unknown option $trial" >&2; exit 2 ;; esac
    android=$(cd ../android && pwd)
    property() { sed -n "s/^$1=//p" "$android/local.properties" 2>/dev/null; }
    # Everything that could stop the GitHub half is checked before phones get anything.
    gh auth status --hostname github.com >/dev/null 2>&1 || { echo "cloud.sh: gh isn't installed or signed in to GitHub (gh auth login)" >&2; exit 2; }
    # New files in android/ too: Gradle would build them in.
    [ -z "$(git status --porcelain --untracked-files=no; git status --porcelain -- ../android)" ] || {
        echo "cloud.sh: there are uncommitted changes; the app is only published from a commit on main" >&2; exit 2; }
    git fetch -q origin main
    git merge-base --is-ancestor HEAD origin/main || {
        echo "cloud.sh: $(git rev-parse --short HEAD) isn't on main on GitHub; the app is only published from there" >&2; exit 2; }
    commit=$(git rev-parse HEAD)
    # The build being published, until both places have it. A new build would be a new version, so a run that broke off is
    # finished with this one. about: the commit and option, the version code and name, and the key's fingerprint.
    pending=$android/coach/build/to-publish
    if [ "$(sed -n 1p "$pending/about" 2>/dev/null)" = "$commit $trial" ]; then
        echo "== Going on with the build that wasn't published everywhere"
    else
        echo "== App tests and release build of $(git rev-parse --short HEAD)"
        rm -rf "$pending"
        "$android/build.sh" -q :coach:testDebugUnitTest :coach:assembleRelease
        out=$android/coach/build/outputs/apk/release
        apk=$out/coach-release.apk
        version=$(python3 -c 'import json, sys; e = json.load(open(sys.argv[1]))["elements"][0]; print(e["versionCode"], e["versionName"])' \
            "$out/output-metadata.json")
        apksigner=$(ls "$(property sdk.dir)"/build-tools/*/apksigner | sort -V | tail -1)
        "$android/sign-release.sh" "$apksigner" "$apk"
        signer=$("$apksigner" verify --print-certs "$apk" | sed -n 's/.*certificate SHA-256 digest: *//p' | sort -u)
        printf '%s' "$signer" | grep -Eqx '[0-9a-f]{64}' || { echo "cloud.sh: can't tell which key signed $apk" >&2; exit 1; }
        mkdir -p "$pending"
        cp "$apk" "$pending/coach.apk"
        printf '%s\n' "$commit $trial" "$version" "$signer" > "$pending/about.new"
        mv "$pending/about.new" "$pending/about"
    fi
    apk=$pending/coach.apk
    version=$(sed -n 2p "$pending/about") signer=$(sed -n 3p "$pending/about")
    code=${version%% *} name=${version#* }
    sha256=$(shasum -a 256 "$apk" | cut -d' ' -f1)
    # Anyone can download it from GitHub.
    python3 "$android/find-addresses.py" "$apk" "$android/local.properties" "$DOMAIN" || {
        echo "cloud.sh: nothing was published" >&2; exit 1; }
    again="Run the same command again to finish with this build, or delete $pending first to make a new one."
    echo "== Upload version $version, signed with key $signer"
    # The server compares it with the build already published, and deletes the upload if it refuses.
    { rsync -e "ssh $SSH_OPTS" "$apk" "$LOGIN:$DIR/data/app-upload.apk" && echo "== Publish" \
        && on_server "cd $DIR && $DOCKER compose exec coach python -m coach publish-app /data/app-upload.apk $version $sha256 $signer $trial"; } || {
        echo "cloud.sh: the upload to the coach server failed, so GitHub didn't get it either. $again" >&2; exit 1; }
    echo "== GitHub Release v$code"
    release_to_github || {
        echo "cloud.sh: the coach server has version $code, but the upload to GitHub failed. $again" >&2; exit 1; }
    rm -rf "$pending"
    ;;
release-app)
    version=${2:?usage: server/cloud.sh release-app <version code>}
    case "$version" in *[!0-9]*) echo "cloud.sh: not a version code: $version" >&2; exit 2 ;; esac
    on_server "cd $DIR && $DOCKER compose exec coach python -m coach release-app $version"
    # publish-app --trial left it on GitHub as a draft.
    code=$version
    state=$(github_state) || state=unknown
    case "$state" in
        none) echo "cloud.sh: version $code has no GitHub Release (it was built before the app was published there)" >&2 ;;
        "draft coach.apk") github_public || state=unknown ;;
        draft) echo "cloud.sh: every phone gets version $code, but its draft on GitHub has no APK: run publish-app --trial again on its commit, then this" >&2
            exit 1 ;;
        public*) ;;
        *) state=unknown ;;
    esac
    [ "$state" != unknown ] || {
        echo "cloud.sh: every phone gets version $code, but its GitHub Release couldn't be made public. Run the same command again." >&2; exit 1; }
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
    sed -n '2,29p' "$(basename "$0")" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
