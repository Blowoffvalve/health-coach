#!/usr/bin/env bash
# Runs ./gradlew <args> with a time limit, for scripted and agent builds (#30). A hung daemon then costs minutes, not
# the caller's whole timeout, and leaves thread dumps saying where it hung.
#
#   android/build.sh :coach:testDebugUnitTest :coach:assembleDebug
#   GRADLE_LIMIT=900 android/build.sh ...   # seconds; default 300 (a normal build takes well under a minute)
#
# Before building it waits for any Java process stuck mid-exit: such a process still holds Gradle's cache lock, and
# every build would wait ~60 s on it and fail. Exit code: Gradle's, or 124 on the time limit, 75 if the lock holder
# doesn't go.
set -uo pipefail
cd "$(dirname "$0")"
limit=${GRADLE_LIMIT:-300}
dumps=build/hang-dumps

# Java processes in the middle of exiting (ps state E): they show as "(java)".
exiting() { ps -axo pid=,stat=,comm= | awk '$2 ~ /E/ && $3 ~ /java/ {print $1}'; }

for _ in $(seq 30); do
    [ -z "$(exiting)" ] && break
    sleep 2
done
if [ -n "$(exiting)" ]; then
    echo "build.sh: Java process(es) $(exiting | tr '\n' ' ')stuck exiting for 60 s; they hold Gradle's cache lock." >&2
    echo "build.sh: wait for them to go (or reboot) before building." >&2
    exit 75
fi

./gradlew --console=plain "$@" &
client=$!
start=$(date +%s)
while kill -0 "$client" 2>/dev/null; do
    if [ $(( $(date +%s) - start )) -ge "$limit" ]; then
        mkdir -p "$dumps"
        stamp=$(date +%Y%m%d-%H%M%S)
        echo "build.sh: no result after ${limit} s; dumping daemon threads to android/$dumps and stopping." >&2
        for pid in $(pgrep -f 'GradleDaemon|KotlinCompileDaemon'); do
            out="$dumps/$stamp-$pid.txt"
            ps -o pid,stat,pcpu,etime,command -p "$pid" > "$out" 2>&1
            jstack "$pid" >> "$out" 2>&1 || jcmd "$pid" Thread.print >> "$out" 2>&1
            echo "build.sh:   $out" >&2
        done
        kill "$client" 2>/dev/null
        ./gradlew --stop >/dev/null 2>&1
        wait "$client" 2>/dev/null
        exit 124
    fi
    sleep 2
done
wait "$client"
