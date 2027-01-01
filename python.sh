#!/usr/bin/env bash
# Python with the packages in requirements-dev.txt: ./python.sh evals/run.py
#
# The computer's own python3 is whichever comes first in PATH, with whatever it happens to have: once Homebrew's came first for the factory,
# no app could be published. So this keeps a virtual environment outside the checkouts, which they and the factory share. Each list of
# packages has its own, so a branch that changes the list doesn't change what the others run with. Made when it is missing.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
list="$here/requirements-dev.txt"
venv="$HOME/.local/share/coach/venv-$(cksum < "$list" | cut -d' ' -f1)"

# -x follows the link to the Python it was made with, which an upgrade can take away.
if [ ! -x "$venv/bin/python" ] || [ ! -e "$venv/ready" ]; then
    command -v python3.13 > /dev/null || { echo "python.sh: Python 3.13 is missing, the version the server runs on" >&2; exit 2; }
    echo "python.sh: installing the packages in requirements-dev.txt" >&2
    mkdir -p "$(dirname "$venv")"
    # Made aside, as two may start at once; a link can be swapped in one step.
    new=$(mktemp -d "$venv.XXXXXX")
    trap 'rm -rf "$new"' EXIT
    python3.13 -m venv "$new"
    "$new/bin/python" -m pip install -q --disable-pip-version-check -r "$list" >&2
    touch "$new/ready"
    ln -sfn "$new" "$venv"
    trap - EXIT
fi
exec "$venv/bin/python" "$@"
