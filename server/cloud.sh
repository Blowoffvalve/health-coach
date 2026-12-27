#!/bin/sh
# server/nas.sh, for the public server instead of the NAS: same commands, plus `setup` for a new machine.
# Reads server/cloud.env (untracked; copy cloud.env.example). See "The public server" in server/README.md.
COACH_SERVER=cloud exec "$(dirname "$0")/nas.sh" "$@"
