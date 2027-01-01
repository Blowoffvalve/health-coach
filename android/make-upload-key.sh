#!/usr/bin/env bash
# Makes the key that signs uploads to Google Play (#111), once: ~/.config/coach/play-upload.jks and its password beside it.
# Back both up, never in git. If they are lost, the Play Console can be asked to accept a new upload key.
set -euo pipefail
umask 077
folder=$HOME/.config/coach
[ ! -e "$folder/play-upload.jks" ] || { echo "make-upload-key.sh: there already is one; nothing was changed" >&2; exit 1; }
mkdir -p "$folder"
openssl rand -hex 24 > "$folder/play-upload.password"
keytool -genkeypair -keystore "$folder/play-upload.jks" -alias upload -keyalg RSA -keysize 4096 -validity 10950 \
    -dname "CN=Coach upload" -storepass:file "$folder/play-upload.password"
echo "Made $folder/play-upload.jks"
