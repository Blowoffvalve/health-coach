#!/usr/bin/env bash
# Signs an APK for phones: with Coach's key, and the lineage by which phones that have the app with the key before it accept this one
# (android/make-signing-key.sh). Gradle can't add a lineage. server/cloud.sh publish-app runs it.
#
#   android/sign-release.sh <apksigner> <apk>
set -euo pipefail
apksigner=${1:?} apk=${2:?}
folder=$HOME/.config/coach
for file in "$folder"/app-signing.{jks,password,lineage} "$HOME/.android/debug.keystore"; do
    [ -f "$file" ] || { echo "sign-release.sh: $file is missing: restore it from the backup, or no phone takes this build" >&2; exit 1; }
done
"$apksigner" sign --out "$apk.signed" --lineage "$folder/app-signing.lineage" \
    --ks "$HOME/.android/debug.keystore" --ks-key-alias androiddebugkey --ks-pass pass:android \
    --next-signer --ks "$folder/app-signing.jks" --ks-key-alias coach --ks-pass "file:$folder/app-signing.password" "$apk"
# Without both keys in it, phones that haven't moved yet would refuse the build.
keys=$("$apksigner" lineage --in "$apk.signed" --print-certs | grep -c 'certificate SHA-256 digest')
[ "$keys" = 2 ] || { echo "sign-release.sh: the signed APK names $keys keys, not the old one and the new one" >&2; exit 1; }
mv "$apk.signed" "$apk"
rm -f "$apk.signed.idsig"
