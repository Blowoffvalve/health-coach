#!/usr/bin/env bash
# Publishes the app from this commit of main on Google Play's internal testing: tests it, builds the bundle, checks it and uploads it.
# Only the admin is a tester there (ADR 0004). Taskfile.yml runs it, once the server runs the same commit.
#
# If it breaks off, run it again on the same commit: it goes on with the bundle it kept, so there is one version of a commit.
set -euo pipefail
cd "$(dirname "$0")"
stop() { echo "publish.sh: $*" >&2; exit 2; }

# New files in android/ too: Gradle would build them in.
[ -z "$(git status --porcelain --untracked-files=no; git status --porcelain -- .)" ] ||
    stop "there are uncommitted changes; the app is only published from a commit on main"
git fetch -q origin main
git merge-base --is-ancestor HEAD origin/main || stop "$(git rev-parse --short HEAD) isn't on main on GitHub; the app is only published from there"
[ -f "$HOME/.config/coach/play-upload.jks" ] || stop "the key that signs uploads is missing: restore it from the backup, or see make-upload-key.sh"
if [ -z "${DOMAIN:-}" ] && [ -f ../server/cloud.env ]; then . ../server/cloud.env; fi
[ -n "${DOMAIN:-}" ] || stop "server/cloud.env has no DOMAIN, so the bundle can't be checked for it"

commit=$(git rev-parse HEAD)
pending=coach/build/to-publish
if [ "$(cat "$pending/commit" 2>/dev/null)" = "$commit" ]; then
    echo "== Going on with the bundle that wasn't published"
else
    echo "== App tests and bundle of $(git rev-parse --short HEAD)"
    rm -rf "$pending"
    ./build.sh -q :coach:testDebugUnitTest :coach:bundleRelease
    mkdir -p "$pending"
    cp coach/build/outputs/bundle/release/coach-release.aab "$pending/coach.aab"
    python3 -c 'import json, pathlib, sys
[file] = pathlib.Path(sys.argv[1]).rglob("output-metadata.json")
print(json.loads(file.read_text())["elements"][0]["versionCode"])' coach/build/intermediates/merged_manifests/release > "$pending/coach.version"
    echo "$commit" > "$pending/commit"
fi
version=$(cat "$pending/coach.version")
# Google and every tester get it.
python3 find-addresses.py "$pending/coach.aab" local.properties "$DOMAIN" || stop "nothing was published"
echo "== Upload version $version"
../python.sh play-upload.py "$pending/coach.aab"
rm -rf "$pending"
echo "Published version $version"
