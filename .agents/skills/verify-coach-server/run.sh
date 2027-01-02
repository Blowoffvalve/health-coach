#!/bin/bash
# Verify-run manager for the coach server. Keeps one run's server, port, database and
# token under a single run directory, so proof runs are isolated and clean to tear down.
#
#   run.sh start [rundir]   launch the server (rundir created if not given); prints URL
#   run.sh pair  <rundir>   pair a test phone and agree as its owner; stores the app token in <rundir>/token
#   run.sh doctor <rundir>  read-only health check of the run
#   run.sh stop  <rundir>   kill the server this run started, remove the run directory
#
# The run directory is throwaway. Evidence belongs in reports/verify/<name>, never here.
set -eu

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)   # the repo
SERVER="$ROOT/server"

free_port() {
	python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}

json_field() { # json_field <file-with-json> <key> : prints the top-level field
	python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$1" "$2"
}

wait_for_log() { # wait_for_log <file> <pattern> <timeout-s>
	local file=$1 pattern=$2 timeout=${3:-15} waited=0
	while ! grep -q "$pattern" "$file"; do
		if ! kill -0 "$(cat "$(dirname "$file")/server.pid")" 2>/dev/null; then
			echo "server exited early; log so far:" >&2; cat "$file" >&2; return 1
		fi
		[ "$waited" -ge "$timeout" ] && { echo "timed out waiting for '$pattern' in $file" >&2; return 1; }
		sleep 1; waited=$((waited + 1))
	done
}

cmd=${1:-}; [ $# -gt 0 ] && shift

case "$cmd" in
start)
	RUN=${1:-$(mktemp -d "${TMPDIR:-/tmp}/coach-verify.XXXXXX")}
	mkdir -p "$RUN"
	port=$(free_port)
	echo "$port" > "$RUN/port"
	(
		cd "$SERVER"
		env COACH_PORT="$port" COACH_DB="$RUN/coach.db" \
			python3 -m coach serve > "$RUN/server.log" 2>&1 &
		echo $! > "$RUN/server.pid"
	)
	wait_for_log "$RUN/server.log" "coach listening on 127.0.0.1:$port" || exit 1
	echo "http://127.0.0.1:$port" > "$RUN/url"
	echo "run dir: $RUN"
	echo "url:     http://127.0.0.1:$port"
	;;
pair)
	RUN=$1; [ -f "$RUN/url" ] || { echo "no server in $RUN (run.sh start first)" >&2; exit 1; }
	url=$(cat "$RUN/url")
	code=$(cd "$SERVER" && COACH_DB="$RUN/coach.db" python3 -m coach pair-code | awk '{print $3}')
	echo "$code" > "$RUN/pairing-code"
	curl -s -X POST "$url/pair" -H "Content-Type: application/json" \
		-d "{\"code\": \"$code\"}" > "$RUN/pair.json"
	python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$RUN/pair.json" 2>/dev/null \
		|| { echo "pairing failed:" >&2; cat "$RUN/pair.json" >&2; exit 1; }
	json_field "$RUN/pair.json" token > "$RUN/token"
	chmod 600 "$RUN/token"
	# The server stores nothing until the owner agrees (428), so agree to everything, as the app's first screens do.
	python3 - "$url" "$RUN/token" <<'PY'
import json, sys, urllib.request
url, token = sys.argv[1], open(sys.argv[2]).read().strip()
def call(body=None):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(f"{url}/consent", body and json.dumps(body).encode(), headers), timeout=20) as answer:
        return json.load(answer)
asked = call()
call({"answers": [{"about": q["about"], "agreed": True, "version": q["version"]} for q in asked["questions"]],
      "present": "Amara", "people": asked["people"]})
PY
	echo "consent: agreed to everything"
	echo "token:   $(cat "$RUN/token")"
	;;
doctor)
	RUN=$1; [ -f "$RUN/url" ] || { echo "no server in $RUN" >&2; exit 1; }
	url=$(cat "$RUN/url"); port=$(cat "$RUN/port")
	fail=0
	if kill -0 "$(cat "$RUN/server.pid")" 2>/dev/null; then echo "process: up"; else echo "process: DEAD"; fail=1; fi
	if lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | grep -q " $(cat "$RUN/server.pid") "; then
		echo "port $port: owned by our process"
	else echo "port $port: NOT owned by our process"; fail=1; fi
	code=$(curl -s -o /dev/null -w '%{http_code}' "$url/status")
	[ "$code" = 401 ] && echo "unauthenticated GET /status: 401 (auth on)" || { echo "unauthenticated GET /status: $code (want 401)"; fail=1; }
	if [ -f "$RUN/token" ]; then
		curl -s "$url/status" -H "Authorization: Bearer $(cat "$RUN/token")" > "$RUN/status.json"
		echo "status with token: $(json_field "$RUN/status.json" revision) revision, $(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["types"]))' "$RUN/status.json") sample types"
	fi
	[ "$fail" = 0 ] || exit 1
	;;
stop)
	RUN=$1; [ -d "$RUN" ] || { echo "no such run dir: $RUN" >&2; exit 1; }
	if [ -f "$RUN/server.pid" ]; then
		pid=$(cat "$RUN/server.pid")
		kill "$pid" 2>/dev/null || true
		for _ in 1 2 3 4 5; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
	fi
	rm -rf "$RUN"
	echo "stopped and removed $RUN (evidence under reports/verify/ is untouched)"
	;;
*)
	echo "usage: run.sh start [rundir] | pair <rundir> | doctor <rundir> | stop <rundir>" >&2
	exit 2
	;;
esac
