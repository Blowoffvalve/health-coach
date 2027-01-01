#!/usr/bin/env python3
"""No PR that changes what the app shows is opened or merged before someone has looked at the screens.

    app-check.py hook                       PreToolUse hook (.claude/settings.json): exit 2 stops the command
    app-check.py record SCREEN ... --saw "what the pictures show"
                                            the app-verifier agent's pass, for the commit checked out here
    app-check.py status                     whether this checkout's commit has one
    app-check.py needed [--base REF]        for the factory, whose PRs a hook doesn't see: exit 3 if this checkout's commit
                                            changes what the app shows and has no pass, 0 if not. REF: what the PR goes into

A pass belongs to the app's code, by content, not to a commit: a change to the docs keeps it, one to a screen doesn't.
Passes are in the git folder that every worktree shares, because a session often starts in another checkout than the one
it works in. This catches forgetting. It can't stop someone who writes a pass without looking.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# What the app shows: its own code, and the server's pages inside it.
SHOWN = re.compile(r"android/(coach/src/main/|coach/build\.gradle\.kts$)|server/coach/(web|\w+_pages)\.py$")
SIZES = ("normal", "large")


def git(*args, at):
    out = subprocess.run(["git", "-C", str(at), *args], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise RuntimeError(f"git {args[0]}: {out.stderr.strip()[-300:]}")
    return out.stdout.strip()


def fingerprint(at, ref="HEAD"):
    files = [line for line in git("ls-tree", "-r", ref, at=at).splitlines() if SHOWN.match(line.split("\t")[1])]
    return hashlib.sha256("\n".join(files).encode()).hexdigest()[:16]


def passes(at):
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", at=at)) / "app-checks"


def changed(at, ref, base="origin/main"):
    """The files of the app's look that [ref] changes from main, or from the branch it is built on."""
    return [f for f in git("diff", "--name-only", f"{base}...{ref}", at=at).splitlines() if SHOWN.match(f)]


# ---- The hook

COMMAND = re.compile(r"\bgh\s+pr\s+(create|merge)\b([^\n;&|]*)|\btask\s+(merge|release)\b([^\n;&|]*)")


def target(command, cwd):
    """The checkout and commit a command is about, or None if it neither opens nor merges a PR."""
    found = COMMAND.search(command)
    if not found:
        return None
    at = Path(cwd)
    for went in re.finditer(r"(?:^|[;&|(\n])\s*cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|)]+)", command[:found.start()]):
        at = at / os.path.expanduser(went[1].strip("\"'"))
    rest = found[2] if found[1] else found[4]
    if found[1] == "create":
        head = re.search(r"(?:--head|-H)[ =]\"?([^\s\"]+)", rest)
        if not head:
            return at, "HEAD"
        branch = head[1].split(":")[-1]
        try:
            return at, git("rev-parse", "--verify", "-q", branch, at=at)
        except RuntimeError:
            return at, f"origin/{branch}"
    number = re.search(r"PR=[\"']?#?(\d+)" if found[3] else r"(?:^|\s|/)(\d+)(?=\s|$)", rest)
    asked = subprocess.run(["gh", "pr", "view", *([number[1]] if number else []), "--json", "number,headRefOid"], cwd=at,
                           capture_output=True, text=True, timeout=30)
    if asked.returncode:
        raise RuntimeError(f"gh pr view: {asked.stderr.strip()[-300:]}")
    pr = json.loads(asked.stdout)
    git("fetch", "-q", "origin", f"pull/{pr['number']}/head", at=at)
    return at, pr["headRefOid"]


def hook():
    said = json.load(sys.stdin)
    try:
        about = target(said.get("tool_input", {}).get("command", ""), said["cwd"])
        if about is None:
            return
        at, ref = about
        git("fetch", "-q", "origin", "main", at=at)
        files = changed(at, ref)
        if not files or (passes(at) / f"{fingerprint(at, ref)}.json").exists():
            return
        top = git("rev-parse", "--show-toplevel", at=at)
        why = (f"This PR changes what the app shows ({', '.join(files[:5])}{' and more' if len(files) > 5 else ''}), and nobody has "
               f"looked at these screens yet. Commit first, then start the app-verifier agent on {top}: name the screens that "
               "changed, and don't tell it that they are fine. If it finds something, fix that, commit and have it check again. "
               "Don't write the pass yourself.")
    except Exception as e:
        why = f"Couldn't tell whether this PR's screens were checked: {e}"
    print(why, file=sys.stderr)
    sys.exit(2)


# ---- The pass

def record(screens, saw):
    top = Path(git("rev-parse", "--show-toplevel", at="."))
    loose = [line[3:] for line in git("status", "--porcelain", "-uall", at=top).splitlines() if SHOWN.match(line[3:])]
    if loose:
        sys.exit(f"Not recorded: not committed yet, so it isn't what the PR has: {', '.join(loose)}")
    now = fingerprint(top)
    results = {size: json.loads(f.read_text()) if (f := top / f"reports/verify/app/.results-{size}.json").exists() else {} for size in SIZES}
    for screen in {"home", *screens}:
        for size in SIZES:
            got = results[size].get(screen)
            if got is None or got["code"] != now:
                sys.exit(f"Not recorded: {screen} at {size} text hasn't been captured with this code (app.py sweep or shot)")
            if not got["ok"]:
                sys.exit(f"Not recorded: {screen} at {size} text failed its checks")
    folder = passes(top)
    folder.mkdir(exist_ok=True)
    (folder / f"{now}.json").write_text(json.dumps({"screens": sorted({"home", *screens}), "saw": saw, "commit": git("rev-parse", "HEAD", at=top),
                                                    "at": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    print(f"Recorded: {', '.join(sorted({'home', *screens}))}, for app code {now}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("hook")
    commands.add_parser("status")
    commands.add_parser("needed").add_argument("--base", default="origin/main")
    one = commands.add_parser("record")
    one.add_argument("screens", nargs="+")
    one.add_argument("--saw", required=True)
    a = parser.parse_args()
    if a.command == "hook":
        hook()
    elif a.command == "record":
        record(a.screens, a.saw)
    elif a.command == "needed":
        files = changed(".", "HEAD", a.base)
        found = passes(".") / f"{fingerprint('.')}.json"
        if files and not found.exists():
            print("\n".join(files))
            sys.exit(3)
        print(", ".join(json.loads(found.read_text())["screens"]) if files else "")
    else:
        found = passes(".") / f"{fingerprint('.')}.json"
        print(found.read_text() if found.exists() else "No pass for this app code")


if __name__ == "__main__":
    main()
