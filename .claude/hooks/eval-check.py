#!/usr/bin/env python3
"""No PR that changes what the AI is asked is opened or merged before the evals have run on it (evals/README.md).

    eval-check.py hook          PreToolUse hook (.claude/settings.json): exit 2 stops the command
    eval-check.py comment PR    puts the recorded comparison for this checkout's commit on the PR, which merging needs
    eval-check.py needed        for the factory, whose PRs a hook doesn't see: exit 3 if this checkout's commit changes what
                                the AI is asked and has no run, 0 if not

A run belongs to the code by content, not to a commit, as in app-check.py. evals/run.py records it. This catches
forgetting; it can't stop someone who writes a record by hand.
"""
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

# The prompts, the model and what goes with them. The facts for the morning summary are chosen in engine.py (#223).
SENT = "server/coach/openrouter.py"

_spec = importlib.util.spec_from_file_location("app_check", Path(__file__).with_name("app-check.py"))
app_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app_check)
git = app_check.git


def folder(at) -> Path:
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", at=at)) / "eval-checks"


def sent(at, ref="HEAD") -> str:
    return git("rev-parse", f"{ref}:{SENT}", at=at)[:16]


def sent_now(at) -> str:
    """The same for the file as it is on disk, which is what a run asks with."""
    return git("hash-object", SENT, at=at)[:16]


def changes_it(at, ref) -> bool:
    return bool(git("diff", "--name-only", f"origin/main...{ref}", "--", SENT, at=at))


def mark(code: str) -> str:
    """What a comment with the comparison ends in, so the hook can find it."""
    return f"<!-- evals {code} -->"


def record(at, code: str, said: str) -> str:
    """Keeps a run's comparison for the code it asked with; what to tell the person who ran it."""
    if code != sent(at):
        return f"Not recorded: {SENT} isn't committed as it was run."
    folder(at).mkdir(exist_ok=True)
    (folder(at) / f"{code}.json").write_text(json.dumps({"said": said, "at": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    return "Recorded. Once the PR is open: .claude/hooks/eval-check.py comment PR"


def hook():
    asked = json.load(sys.stdin)
    command = asked.get("tool_input", {}).get("command", "")
    try:
        about = app_check.target(command, asked["cwd"])
        if about is None:
            return
        at, ref = about
        git("fetch", "-q", "origin", "main", at=at)
        if not changes_it(at, ref):
            return
        code = sent(at, ref)
        found = app_check.COMMAND.search(command)
        if not (folder(at) / f"{code}.json").exists():
            why = (f"This PR changes {SENT}, and the evals haven't passed on it. Commit first, then run python3 evals/run.py in "
                   f"{git('rev-parse', '--show-toplevel', at=at)}. If a check blocks, fix that. Don't write the record yourself.")
        elif found[1] != "create" and not on_pr(at, ref, code):
            why = "The evals ran, but the comparison isn't on the PR yet: .claude/hooks/eval-check.py comment PR"
        else:
            return
    except Exception as e:
        why = f"Couldn't tell whether the evals ran on this PR: {e}"
    print(why, file=sys.stderr)
    sys.exit(2)


def gh(*args, at):
    out = subprocess.run(["gh", *args], cwd=at, capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise RuntimeError(f"gh {args[0]} {args[1]}: {out.stderr.strip()[-300:]}")
    return out.stdout


def on_pr(at, ref, code: str) -> bool:
    head = git("rev-parse", ref, at=at)
    prs = json.loads(gh("pr", "list", "--limit", "100", "--json", "headRefOid,comments", at=at))
    return any(mark(code) in c["body"] for pr in prs if pr["headRefOid"] == head for c in pr["comments"])


def comment(pr: str):
    code = sent(".")
    file = folder(".") / f"{code}.json"
    if not file.exists():
        sys.exit("The evals haven't passed on this commit's code: python3 evals/run.py")
    print(gh("pr", "comment", pr, "--body", f"## Evals\n\n{json.loads(file.read_text())['said']}\n\n{mark(code)}", at="."), end="")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "hook":
        hook()
    elif what == "comment" and len(sys.argv) == 3:
        comment(sys.argv[2])
    elif what == "needed":
        if changes_it(".", "HEAD") and not (folder(".") / f"{sent('.')}.json").exists():
            sys.exit(3)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
