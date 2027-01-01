#!/usr/bin/env bash
# Makes the key Coach is signed with (#111), once: ~/.config/coach/app-signing.jks, its password, and the lineage, in which the key before
# it (the Android debug key, which Google Play refuses) vouches for it. Phones with the old key take an update that carries the lineage.
# Back up all three and ~/.android/debug.keystore, never in git: without them phones take no more updates.
#
#   android/make-signing-key.sh <folder of Android's build tools>
set -euo pipefail
umask 077
apksigner=${1:?usage: android/make-signing-key.sh <folder of Android\'s build tools>}/apksigner
folder=$HOME/.config/coach
for file in app-signing.jks app-signing.password app-signing.lineage; do
    [ ! -e "$folder/$file" ] || { echo "make-signing-key.sh: $folder/$file is there already; nothing was changed" >&2; exit 1; }
done
mkdir -p "$folder"
new=$(mktemp -d "$folder/new-key.XXXXXX")
trap 'rm -rf "$new"' EXIT
openssl rand -hex 24 > "$new/app-signing.password"
keytool -genkeypair -keystore "$new/app-signing.jks" -alias coach -keyalg RSA -keysize 4096 -validity 18250 \
    -dname "CN=Coach" -storepass:file "$new/app-signing.password"
"$apksigner" rotate --out "$new/app-signing.lineage" \
    --old-signer --ks "$HOME/.android/debug.keystore" --ks-key-alias androiddebugkey --ks-pass pass:android \
    --new-signer --ks "$new/app-signing.jks" --ks-key-alias coach --ks-pass "file:$new/app-signing.password"
mv "$new"/app-signing.* "$folder/"
echo "Made $folder/app-signing.jks, .password and .lineage"
