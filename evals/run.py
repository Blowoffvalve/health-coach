#!/usr/bin/env python3
"""Asks the version on main and the one in this checkout about the same meals, and says what got better or worse.

    evals/run.py --set-key         once: store the evals' own OpenRouter key (typed hidden)
    evals/run.py                   every case, 3 answers each from both versions
    evals/run.py --runs 5 CASE     only these cases
    evals/run.py --alone           only this checkout's version
    evals/run.py --model NAME      this checkout with another model, against main as it is

Exits 1 if a check that blocks failed. A run of every case on committed code is recorded, so its PR can be opened
(.claude/hooks/eval-check.py). It calls a paid service, with a key that has its own monthly limit.
"""
import argparse
import getpass
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import yaml
except ImportError:
    # Started by a Python without it: start again with the one that has it. Once only.
    if __name__ != "__main__" or os.environ.get("COACH_PYTHON"):
        raise
    os.environ["COACH_PYTHON"] = "1"
    launcher = str(Path(__file__).resolve().parent.parent / "python.sh")
    os.execv(launcher, [launcher, *sys.argv])

import scoring
from ask import job

HERE = Path(__file__).resolve().parent
TOP = HERE.parent
CASES = HERE / "meal-estimates"
KEY = Path.home() / ".config/coach/evals-key"
MOST_A_MONTH = 10  # US dollars: what was approved for evals
FEWEST_RUNS = 3  # for a run that counts
UNLIKELY = 0.05  # a difference is called better or worse only if chance alone would give it less often than this
MORE = 3  # times as many further answers, for a meal the two versions seem to differ on

_spec = importlib.util.spec_from_file_location("eval_check", TOP / ".claude/hooks/eval-check.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def git(*args, raw=False):
    out = subprocess.run(["git", "-C", str(TOP), *args], capture_output=True, check=True).stdout
    return out if raw else out.decode().strip()


def spending(key: str) -> dict:
    """What OpenRouter says about the key: its `limit` and `usage_monthly`, in dollars."""
    sys.path.insert(0, str(TOP / "server"))
    from coach.openrouter import OpenRouter
    return OpenRouter(key)._ask("/key")["data"]


def refuse(about: dict) -> str | None:
    """Why this key may not be used, or None if it may. The server's own key has no such limit."""
    limit = about.get("limit")
    if limit is None or limit > MOST_A_MONTH:
        return f"This key's limit is {'missing' if limit is None else f'${limit}'}. Give it one of ${MOST_A_MONTH} a month at OpenRouter."
    if about.get("limit_reset") != "monthly":
        return "This key's limit isn't per month. Set it to reset monthly at OpenRouter."
    return None


def set_key() -> None:
    key = getpass.getpass("OpenRouter key for the evals (input hidden): ").strip()
    if not key:
        sys.exit("Nothing given.")
    if why := refuse(spending(key)):
        sys.exit(why)
    KEY.parent.mkdir(parents=True, exist_ok=True)
    KEY.unlink(missing_ok=True)
    with os.fdopen(os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(key + "\n")
    print("Stored.")


def checks_on_main() -> scoring.Checks:
    """The checks as main has them, so that a change can't loosen them for itself; this checkout's before main has any."""
    try:
        text = git("show", "origin/main:evals/checks.yaml")
    except subprocess.CalledProcessError:
        text = (HERE / "checks.yaml").read_text()
    if text.strip() != (HERE / "checks.yaml").read_text().strip():
        print("evals/checks.yaml differs from main's. This run uses main's; yours counts once it is merged.\n")
    return scoring.Checks(yaml.safe_load(text))


def ask(server: Path, key: str, model: str | None, cases: dict, runs: int) -> tuple[str, dict]:
    """The model this version uses, and its answers to each case, by name."""
    jobs = [(name, job(case, CASES / name)) for name, case in cases.items() for _ in range(runs)]
    done = subprocess.run([sys.executable, str(HERE / "ask.py"), str(server)], capture_output=True, text=True,
                          input=json.dumps({"key": key, "model": model, "jobs": [j for _, j in jobs]}))
    if done.returncode:
        sys.exit(f"Asking the version in {server} failed:\n{done.stderr[-2000:].replace(key, '(key)')}")
    said = json.loads(done.stdout)
    answers = {name: [] for name in cases}
    for (name, _), a in zip(jobs, said["answers"]):
        answers[name].append(scoring.Answer([tuple(i) for i in a["items"]], a["whole"], a["error"], a["replies"]))
    return said["model"], answers


class Version:
    """One version's answers, scored."""

    def __init__(self, model: str, answers: dict, cases: dict, checks: scoring.Checks):
        self.model, self.answers = model, answers
        self.problems = {n: scoring.score_runs(cases[n]["expected"], answers[n], checks) for n in cases}
        # Apart, because they go wrong differently: a photo says little about how much food there is.
        self.calories = {kind: scoring.calories([(cases[n], answers[n]) for n in cases if bool(cases[n].get("photo")) == has_photo])
                         for kind, has_photo in (("photos", True), ("words only", False))}
        self.blocking = [(n, p.text) for n in cases for found in self.problems[n] for p in found if checks.levels[p.check] == "block"]

    def counts(self, name: str) -> tuple[int, int]:
        """How many answers were right, and of how many."""
        return sum(not p for p in self.problems[name]), len(self.problems[name])

    def right(self, name: str) -> str:
        return "{}/{}".format(*self.counts(name))

    def wrong(self, name: str) -> int:
        return sum(len(p) for p in self.problems[name])

    @property
    def all_right(self) -> str:
        found = [p for case in self.problems.values() for p in case]
        return f"{sum(not p for p in found)} of {len(found)} answers right"


def compare(ask_old, ask_new, cases: dict, runs: int, checks: scoring.Checks) -> tuple[Version, Version]:
    """Both versions, asked at the same time: `ask_old` and `ask_new` give a model and its answers to (cases, runs). The same
    code can get 1 of 3 right and then 3 of 3, so what seems to differ is asked MORE times before it is reported."""
    with ThreadPoolExecutor(2) as pool:
        both = lambda which, n: [f.result() for f in [pool.submit(ask, which, n) for ask in (ask_old, ask_new)]]
        versions = both(cases, runs)
        old, new = (Version(model, answers, cases, checks) for model, answers in versions)
        differ = {n: case for n, case in cases.items() if scoring.cost(old.problems[n]) != scoring.cost(new.problems[n])}
        if differ:
            for (_, answers), (_, further) in zip(versions, both(differ, runs * MORE)):
                for name in differ:
                    answers[name] += further[name]
    old, new = (Version(model, answers, cases, checks) for model, answers in versions)
    return old, new


def report(cases: dict, new: Version, old: Version | None) -> str:
    """The comparison, in Markdown for the PR. Real replies stay out of it."""
    lines = []
    if old:
        change = {n: scoring.cost(new.problems[n]) - scoring.cost(old.problems[n]) for n in cases}
        clear = {n for n in cases if scoring.chance(*new.counts(n), *old.counts(n)) < UNLIKELY}
        for title, names in (("Worse", [n for n in cases if change[n] > 0 and n in clear]),
                             ("Better", [n for n in cases if change[n] < 0 and n in clear]),
                             ("Different, but it could be chance", [n for n in cases if change[n] and n not in clear])):
            lines.append(f"**{title}: {len(names) or 'none'}**")
            lines += [f"- `{n}`: {old.right(n)} right on main, {new.right(n)} now (things wrong: {old.wrong(n)}, now {new.wrong(n)})" for n in names]
            lines.append("")
        lines += ["| | main | this change |", "|---|---|---|", f"| Model | {old.model} | {new.model} |",
                  f"| Right | {old.all_right} | {new.all_right} |"]
        both = {kind: (old.calories[kind], new.calories[kind]) for kind in new.calories if old.calories[kind] and new.calories[kind]}
        lines += [f"| Calories, {kind} | {was} | {now} |" for kind, (was, now) in both.items()]
        was, now = (sum(pair[i].under for pair in both.values()) for i in (0, 1))
        if now > was:
            lines += ["", f"**Worse on calories: {now} meals came out under, {was} on main.**"]
    else:
        lines += [f"{new.model}: {new.all_right}", *(f"Calories, {kind}: {found}" for kind, found in new.calories.items() if found)]
    lines += ["", f"**Blocked by {len(new.blocking)}:**" if new.blocking else "Nothing blocks."]
    lines += [f"- `{name}`: {text}" for name, text in new.blocking]
    return "\n".join(lines)


def details(cases: dict, version: Version) -> None:
    for name in cases:
        wholes = [a.whole for a in version.answers[name] if a.whole is not None]
        print(f"{version.right(name)}  {name}" + (f"  (whole dish: {', '.join(map(str, wholes))} kcal)" if wholes else ""))
        for a, problems in zip(version.answers[name], version.problems[name]):
            if problems:
                print(f"       {'; '.join(p.text for p in problems)}")
                # The answer, then (for a share) the whole dish it was compared with.
                print("".join(f"         said: {reply}\n" for reply in a.replies), end="")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="*", metavar="CASE", help="case folder names (default: all)")
    parser.add_argument("--runs", type=int, default=FEWEST_RUNS)
    parser.add_argument("--alone", action="store_true")
    parser.add_argument("--model")
    parser.add_argument("--set-key", action="store_true")
    args = parser.parse_args()
    if os.environ.get("COACH_FACTORY"):
        sys.exit("The factory doesn't run the evals: they call a paid service.")
    if args.set_key:
        set_key()
        return 0
    if args.runs < 1:
        parser.error("--runs must be 1 or more")
    everything = sorted(p.parent.name for p in CASES.glob("*/case.json"))
    if unknown := set(args.cases) - set(everything):
        parser.error(f"no such case: {', '.join(sorted(unknown))}")
    if not KEY.exists():
        sys.exit("No key yet. Run: python3 evals/run.py --set-key")
    key = KEY.read_text().strip()
    about = spending(key)
    if why := refuse(about):
        sys.exit(why)
    git("fetch", "-q", "origin", "main")
    checks = checks_on_main()
    cases = {n: json.loads((CASES / n / "case.json").read_text()) for n in args.cases or everything}
    old, sent = None, gate.sent_now(TOP)
    with tempfile.TemporaryDirectory() as folder:
        if not args.alone:
            tarfile.open(fileobj=io.BytesIO(git("archive", "origin/main", "server/coach", raw=True))).extractall(folder, filter="data")
            old, new = compare(lambda which, n: ask(Path(folder) / "server", key, None, which, n),
                               lambda which, n: ask(TOP / "server", key, args.model, which, n), cases, args.runs, checks)
        else:
            new = Version(*ask(TOP / "server", key, args.model, cases, args.runs), cases, checks)
    details(cases, new)
    said = report(cases, new, old)
    if old and old.model == new.model and sent == gate.sent(TOP, "origin/main"):
        said = f"Both versions have the same {gate.SENT} and model, so what differs is most likely chance.\n\n{said}"
    print(f"\n{said}\n\nSpent this month before this run: ${about.get('usage_monthly') or 0:.2f} of ${about['limit']}")
    if new.blocking:
        return 1
    if old and not args.cases and not args.model and args.runs >= FEWEST_RUNS:
        print(gate.record(TOP, sent, said))
    else:
        print("Not recorded for a PR: that takes every case, both versions, 3 runs and no --model.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
