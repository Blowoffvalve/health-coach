#!/usr/bin/env python3
"""The factory: takes `ready-for-agent` issues, one at a time, from the label to the running server.

    factory/factory.py status    what it would do next, and what it used today (changes nothing)
    factory/factory.py history   one line per issue it took: how it ended, rounds, time, usage
    factory/factory.py on        run it every 5 minutes while this Mac is awake
    factory/factory.py off       stop it, also in the middle of an issue; `on` picks that issue up again
    factory/factory.py tick      one round, by hand

One Claude session builds in the issue's own worktree, and a second one, which hasn't seen the first one's reasoning,
reviews. Neither may use GitHub or reach the server: only this script pushes, merges and publishes. Nothing is pushed
before the review, because the repository is public. What it may not merge by itself is in `must_ask`.
See docs/adr/0017-the-factory-merges.md and factory/README.md.
"""
import datetime as dt
import fcntl
import json
import os
import pathlib
import plistlib
import queue as queues
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

REPO = "Blowoffvalve/health-coach"
OWNER = REPO.split("/")[0]
HOME = pathlib.Path(__file__).resolve().parent.parent  # the factory's own checkout, kept at the newest main
STATE = pathlib.Path.home() / ".local/state/coach-factory"
CONFIG = pathlib.Path.home() / ".config/coach/factory.json"
AGENT = "coach.factory"
PLIST = pathlib.Path.home() / f"Library/LaunchAgents/{AGENT}.plist"

DEFAULTS = {"daily_usd": 60, "build_usd": 20, "review_usd": 5, "rounds": 3, "plan_share": 0.8}
CHECKS = ("server-tests", "app-tests")
BUILD_LIMIT, REVIEW_LIMIT, CI_LIMIT = 2 * 3600, 40 * 60, 40 * 60
PROGRESS = 300  # seconds between two lines in the log while a session is busy
MAX_STARTS = 3  # an issue that was interrupted this often goes to a person

# A change to one of these is merged by a person.
PROTECTED = (
    (r"^server/coach/(schema|upgrade|import_circle)\.py$", "the database's structure or its upgrade"),
    (r"^server/coach/(totp|access|consent|moving)\.py$", "sign-in, consent or who can see what"),
    (r"^server/coach/(openrouter|push|ntfy|github)\.py$", "what is sent to an outside service"),
    (r"^server/(deploy/|caddy/|Dockerfile|cloud\.|nas\.)", "how the server is deployed"),
    (r"^(\.github/|factory/|Taskfile\.yml|\.gitignore|\.claude/|CLAUDE\.md)", "the checks and scripts the factory relies on"),
    (r"^android/(build\.sh|gradle|.*\.gradle\.kts|gradle\.properties)", "the app's build or its dependencies"),
    (r"^android/.*AndroidManifest\.xml$", "the app's permissions"),
    (r"^design/wireframes/", "a wireframe"),
)
# Existing lines that guard access. Adding such lines is normal for a new page; changing or removing one isn't.
GUARDS = re.compile(r"sign_in|signed_in|token|cookie|session|authenticat|consent|agreed|access\.|is_admin|can_change|role", re.I)

NEVER = ["Bash(gh *)", "Bash(git push *)", "Bash(git remote *)", "Bash(ssh *)", "Bash(scp *)", "Bash(adb *)",
         "Bash(python3 evals/run.py *)", "Bash(evals/run.py *)", "Bash(server/cloud.sh *)", "Bash(server/nas.sh *)", "Bash(task merge *)", "Bash(task publish *)",
         "Bash(task release *)", "Bash(task install *)", "Read(~/.config/coach/**)", "Read(~/.ssh/**)",
         "Read(~/.android/**)"]
READ_ONLY = ["Edit", "Write", "NotebookEdit", "Agent"]
PRIVATE_FILES = ("profile.md", "docs/*.md", "docs/agents/health-analysis.md", "data/**", ".scratch/**", "server/cloud.env")

TEXTS = {"type": "array", "items": {"type": "string"}}
BUILT = {"type": "object", "additionalProperties": False,
         "required": ["outcome", "reason", "pr_title", "pr_body", "device_checks"],
         "properties": {"outcome": {"enum": ["done", "needs_human"]}, "reason": {"type": "string"},
                        "pr_title": {"type": "string"}, "pr_body": {"type": "string"}, "device_checks": TEXTS}}
REVIEWED = {"type": "object", "additionalProperties": False, "required": ["verdict", "problems", "must_ask"],
            "properties": {"verdict": {"enum": ["pass", "fix"]}, "problems": TEXTS, "must_ask": TEXTS}}


class NeedsPerson(Exception):
    """This issue can't go on without a person."""


class Halt(Exception):
    """Something is wrong beyond this issue: the factory stops until a person turns it on again."""


class Later(Exception):
    """Nothing is wrong, but this can't go on now: the next round tries again."""


class Wait(Later):
    """The plan's limit or the day's budget is reached: that passes by itself."""


# --- small helpers -----------------------------------------------------------------------------------------------------

def run(*command, cwd=None, ok=True, limit=300):
    try:
        done = subprocess.run([str(c) for c in command], cwd=cwd or HOME, capture_output=True, text=True,
                              timeout=limit, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Later(f"{command[0]} {command[1]} took longer than {limit} s")
    if ok and done.returncode:
        raise Later(f"{' '.join(map(str, command[:3]))} failed: {(done.stderr or done.stdout).strip()[-600:]}")
    return done


def git(*args, cwd=None, ok=True):
    return run("git", *args, cwd=cwd, ok=ok).stdout.strip()


def gh(*args):
    return run("gh", *args).stdout


def api(path):
    """Every page of a GitHub list, or one object."""
    pages = json.loads(gh("api", "--paginate", "--slurp", f"repos/{REPO}/{path}"))
    return [item for page in pages for item in page] if isinstance(pages[0], list) else pages[0]


def say(text):
    print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}", flush=True)


def notify(text):
    say(text)
    script = "on run argv\ndisplay notification (item 1 of argv) with title \"Coach factory\"\nend run"
    subprocess.run(["osascript", "-e", script, text[:200]], capture_output=True)


def stay_awake():
    """No sleep in the middle of a round: it ends by itself with this process."""
    subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])


def load(name, default):
    path = STATE / name
    return json.loads(path.read_text()) if path.exists() else default


def save(name, value):
    STATE.mkdir(parents=True, exist_ok=True)
    new = STATE / (name + ".new")
    new.write_text(json.dumps(value, indent=1))
    new.replace(STATE / name)


def record(number, what, **more):
    """Adds one line to the history, which is only ever added to."""
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "history.jsonl", "a") as file:
        file.write(json.dumps({"at": round(time.time()), "issue": number, "what": what} | more) + "\n")


def duration(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def indented(text):
    return str(text).strip().replace("\n", "\n    ")


def config():
    return DEFAULTS | (json.loads(CONFIG.read_text()) if CONFIG.exists() else {})


def spent_today():
    return load("spent.json", {}).get(str(dt.date.today()), 0)


def add_spending(usd):
    days = load("spent.json", {})
    today = str(dt.date.today())
    days[today] = round(days.get(today, 0) + usd, 4)
    save("spent.json", days)


# --- picking an issue --------------------------------------------------------------------------------------------------

def names(issue):
    return {label["name"] for label in issue["labels"]}


def why_not(issue, blockers, branches, worktrees):
    """Why the factory leaves this issue alone, or None if it can be built."""
    number = issue["number"]
    if issue["user"]["login"].lower() != OWNER.lower():
        return "someone else wrote it"
    if names(issue) & {"in-progress", "built", "ready-for-human", "needs-info", "needs-triage", "wontfix"}:
        return "its other labels say it isn't ready"
    if issue["assignees"]:
        return "someone is assigned"
    waiting = [b["number"] for b in blockers if b["state"] == "open" and "built" not in names(b)]
    if waiting:
        return "waits for " + ", ".join(f"#{n}" for n in waiting)
    own = f"issue-{number}-factory"  # left from an earlier try: the owner has answered and set the label again
    if any(re.search(rf"(^|/)issue-{number}(-|$)", b) and b.removeprefix("origin/") != own for b in branches):
        return "a branch for it exists: another session may be on it"
    if any(re.search(rf"-issue-{number}$", tree) and branch != own for tree, branch in worktrees):
        return "a worktree for it exists: another session may be on it"
    return None


def queue():
    """Every ready issue, oldest first, with why it is left alone (None: it can be built)."""
    issues = [i for i in api("issues?state=open&labels=ready-for-agent&per_page=100") if "pull_request" not in i]
    git("fetch", "-q", "--prune", "origin")
    branches = git("for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes/origin").split()
    worktrees = [(re.search(r"^worktree (.*)", tree, re.M)[1], (re.search(r"^branch refs/heads/(.*)", tree, re.M) or ["", ""])[1])
                 for tree in git("worktree", "list", "--porcelain").split("\n\n")]
    return [(issue, why_not(issue, api(f"issues/{issue['number']}/dependencies/blocked_by"), branches, worktrees))
            for issue in sorted(issues, key=lambda i: i["number"])]


def issue_text(number):
    """The issue and its comments, as far as the owner wrote them: anybody can comment on a public repository."""
    issue = api(f"issues/{number}")
    if issue["user"]["login"].lower() != OWNER.lower():
        raise NeedsPerson("Someone else wrote this issue.")
    comments = [c["body"] for c in api(f"issues/{number}/comments?per_page=100")
                if c["user"]["login"].lower() == OWNER.lower()]
    return f"# {issue['title']} (#{number})\n\n{issue['body'] or ''}" + "".join(f"\n\n## Comment\n\n{c}" for c in comments)


# --- Claude ------------------------------------------------------------------------------------------------------------

def plan_only():
    """The environment for a session, once it is sure that Claude is paid by the subscription and nothing else."""
    env = {name: value for name, value in os.environ.items()
           if not re.match(r"ANTHROPIC_|CLAUDE_CODE_USE_|AWS_|OPENAI_|OPENROUTER_", name)}
    try:
        account = json.loads(subprocess.run(["claude", "auth", "status"], env=env, capture_output=True, text=True,
                                            stdin=subprocess.DEVNULL, timeout=60).stdout)
    except (ValueError, subprocess.TimeoutExpired):
        raise Halt("Can't tell how Claude is signed in. Try `claude auth status`.")
    if (account.get("authMethod"), account.get("apiProvider")) != ("claude.ai", "firstParty") or not account.get("subscriptionType"):
        raise Halt("Claude isn't signed in with a subscription, and the factory uses nothing else.")
    return env


def watch_plan(event):
    """Stops the session if it isn't on the plan any more, or has come near the plan's limit."""
    if event.get("type") == "system" and event.get("subtype") == "init" and event.get("apiKeySource") != "none":
        raise Halt("The session would use an API key instead of the subscription.")
    if event.get("type") != "rate_limit_event":
        return False
    info = event["rate_limit_info"]
    near = [w for w in (info.get("unifiedWindows") or {}).values() if w.get("utilization", 0) >= config()["plan_share"]]
    if near or info.get("isUsingOverage") or info.get("status") == "rejected":
        until = max([w["resetsAt"] for w in near] or [info.get("resetsAt") or time.time() + 3600])
        save("paused.json", until)
        raise Wait(f"the plan is nearly used up. It goes on after {dt.datetime.fromtimestamp(until):%d %b %H:%M}")
    return bool(info.get("unifiedWindows"))


def check_paused():
    until = load("paused.json", 0)
    if time.time() < until:
        raise Wait(f"the plan is nearly used up until {dt.datetime.fromtimestamp(until):%d %b %H:%M}")


class Progress:
    """Says in the log what a session is doing, and in the history what it took."""

    def __init__(self, number, role):
        self.number, self.role, self.start = number, role, time.monotonic()
        self.said, self.steps, self.last, self.plan = self.start, 0, "", {}

    def see(self, event):
        content = (event.get("message") or {}).get("content") if event.get("type") == "assistant" else None
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "tool_use":
                given = part.get("input") or {}
                detail = given.get("description") or given.get("file_path") or given.get("command") or given.get("pattern") or ""
                self.steps += 1
                self.last = " ".join(f"{part['name']} {detail}".split())[:100]
        if event.get("type") == "rate_limit_event":
            windows = event["rate_limit_info"].get("unifiedWindows") or {}
            self.plan |= {name: w["utilization"] for name, w in windows.items() if "utilization" in w}
        if time.monotonic() - self.said >= PROGRESS:
            self.said = time.monotonic()
            say(f"#{self.number}: {self.role} busy for {self.took()}, {self.steps} steps{self.plan_used()}. Last: {self.last or '-'}")

    def took(self):
        return duration(time.monotonic() - self.start)

    def plan_used(self):
        titles = {"five_hour": "5-hour", "seven_day": "weekly"}
        used = [f"{share:.0%} of the {titles[name]} limit" for name, share in self.plan.items() if name in titles]
        return f", plan at {' and '.join(used)}" if used else ""

    def end(self, usd, how):
        """`usd` is None if the session was stopped before it said what it took."""
        say(f"#{self.number}: {self.role} {how} after {self.took()}, {self.steps} steps, "
            f"{'usage unknown' if usd is None else f'${usd:.2f}'}{self.plan_used()}")
        record(self.number, "session", role=self.role, how=how, seconds=round(time.monotonic() - self.start), usd=usd)


def claude(prompt, cwd, schema, most_usd, limit, denied, resume=None, number=0, role="session"):
    """Runs one session on the subscription and returns its answer and session id.

    The dollars are Claude Code's own estimate. They aren't billed: they limit how much one session or day can take."""
    check_paused()
    left = config()["daily_usd"] - spent_today()
    if left < 1:
        raise Wait("today's budget is used up")
    most_usd = min(most_usd, left)
    denied = [*NEVER, *denied, *(f"Read(/{main_checkout() / name})" for name in PRIVATE_FILES)]  # "//" is an absolute path
    command = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema),
               "--permission-mode", "auto", "--strict-mcp-config", "--max-budget-usd", f"{most_usd:.2f}",
               "--add-dir", str(main_checkout() / "docs/agents"),
               *(["--resume", resume] if resume else []), "--disallowedTools", *denied]
    env, result, seen_plan = plan_only(), None, False
    with tempfile.TemporaryFile("w+") as errors:
        # In its own process group, so that a time limit or `off` also ends what the session started.
        session = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                   text=True, start_new_session=True)
        progress = Progress(number, role)
        try:
            for event in events(session, prompt, limit):
                progress.see(event)
                seen_plan = watch_plan(event) or seen_plan
                if event.get("type") == "result":
                    result = event
        except BaseException as stopped:
            end_group(session)
            progress.end(None, "stopped")
            if not isinstance(stopped, Wait):
                add_spending(most_usd)  # what it really took isn't known
            raise
        errors.seek(0)
        complaint = errors.read().strip()[-400:]
    progress.end(result and (result.get("total_cost_usd") or 0), "ended" if result and not result.get("is_error") else "failed")
    if result is None:
        raise Later(f"Claude gave no answer: {complaint}")
    add_spending(result.get("total_cost_usd") or 0)
    if not seen_plan and not result.get("is_error"):
        raise Halt("Claude no longer says how much of the plan is used, so the factory can't stay within it.")
    if result.get("subtype") == "error_max_budget_usd":
        if most_usd == left:
            raise Wait("today's budget is used up")
        raise NeedsPerson(f"A session used its whole budget of ${most_usd:.0f} without finishing.")
    if result.get("is_error") or not result.get("structured_output"):
        raise Later(f"Claude stopped with {result.get('subtype')}: {str(result.get('result'))[-400:]}")
    return result["structured_output"], result["session_id"]


def events(session, prompt, limit):
    """What a session reports while it runs, until it ends or its time is up. An empty event now and then, when it is quiet."""
    lines, end = queues.Queue(), time.monotonic() + limit

    def read():
        for line in session.stdout:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=read, daemon=True).start()
    try:
        session.stdin.write(prompt)
        session.stdin.close()
    except BrokenPipeError:
        pass  # it ended at once: its output says why
    while True:
        if time.monotonic() >= end:
            raise NeedsPerson(f"A session was still busy after {limit // 60} minutes.")
        try:
            line = lines.get(timeout=max(0.01, min(30, end - time.monotonic())))
        except queues.Empty:
            yield {}
            continue
        if line is None:
            session.wait()
            return
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def end_group(process):
    for sign in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sign)
            process.wait(10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass


def main_checkout():
    return pathlib.Path(git("worktree", "list", "--porcelain").splitlines()[0][9:])


def build_prompt(text, tree):
    docs = main_checkout() / "docs/agents"
    return f"""Build the GitHub issue below, completely, in this checkout ({tree}). Nobody is there to answer questions.

Read first: README.md, GLOSSARY.md, the ADRs in docs/adr that touch it, {docs}/coding.md, {docs}/external-services.md,
{docs}/screen-wording.md and {docs}/domain.md. Work test-first where that fits. Screens follow the approved ones in design/wireframes/index.html.

Rules:
- The branch may hold work from an earlier try: look at `git log origin/main..` and `git status`, and go on from there.
- Stay inside the issue. Work only in this checkout.
- The repository is public. No health data, names, server addresses, keys or tokens in code, tests, commits or your answer.
- The app reminds, tracks and shows trends. It never diagnoses, suggests changes to medicines or acts as an emergency service.
- Before you finish, `task test` passes, you have read your whole diff critically and fixed what you found, and everything is
  committed on this branch, with no files left over. End commit messages with "Co-Authored-By: Claude <noreply@anthropic.com>".
- Record a decision that is hard to undo, surprising and a real trade-off as an ADR in docs/adr.
- Never use a paid service or an API key, also not in a test: evals/run.py calls one. Tests use stand-ins.
- Don't push, open a PR, use `gh`, deploy, or touch a phone: a script does that after a review.

Answer "needs_human", with the reason, if the issue can't be built without a decision from the owner: a screen that has no
approved wireframe, a new outside service or new data to one, or a requirement that is unclear or contradicts an ADR. Don't guess.

Otherwise answer "done". `pr_title` ends with the issue's number in brackets. `pr_body` says what changed for the people who
use it, then how it was tested, and never uses "closes" or "fixes" with an issue number. `device_checks` lists only the checks
that the issue really needs and only a person with a real device can do; leave it empty if there are none.

<issue>
{text}
</issue>"""


def review_prompt(text, built):
    docs = main_checkout() / "docs/agents"
    return f"""Review the commits `git diff origin/main...HEAD` in this checkout. Another agent wrote them for the issue below, and
if you pass them they go live on a server that holds real people's health data, without anyone else looking. Change nothing.

Read the whole diff and the code around it, GLOSSARY.md, the ADRs in docs/adr that touch it, {docs}/coding.md,
{docs}/screen-wording.md and {docs}/external-services.md. Run whatever tests you need to settle a doubt,
but never evals/run.py or anything else that calls a paid service.

`problems`: what must be fixed first, each with the file, what goes wrong and when. Look for: something the issue asks that is
missing or wrong; bugs; loss of data; one circle seeing another's; behaviour without a test, or tests that prove nothing;
conflicts with an ADR; wording that diagnoses or advises on medicines; health data, names, addresses or secrets in code, tests,
commit messages or the PR text (the repository is public). Leave out matters of taste. "pass" means there are none.

`must_ask`: why the owner has to approve this before it is merged. List a reason only if the change does one of these:
- shows a new screen, or changes one noticeably, without an approved wireframe in design/wireframes/index.html
- sends data to a new outside service, or a new kind of data to one in external-services.md
- changes the database's structure, or rewrites or deletes stored data
- changes sign-in, consent, or who can see or change what

<issue>
{text}
</issue>

<pr>
{built['pr_title']}

{built['pr_body']}

Checks left for a person: {built['device_checks']}
</pr>"""


# --- what may be merged ------------------------------------------------------------------------------------------------

def must_ask(files, diff):
    """Why a person has to merge this, from the changed files and the diff alone. The reviewer's reasons come on top."""
    reasons = {why for file in files for pattern, why in PROTECTED if re.search(pattern, file)}
    file = ""
    for line in diff.splitlines():
        if line.startswith("--- "):
            file = line[4:].removeprefix("a/")
        elif line.startswith("-") and file.startswith("server/coach/") and GUARDS.search(line):
            reasons.add("an existing line about sign-in, consent or access")
    return sorted(reasons)


def private_values():
    """Texts that must never be published, from this Mac's settings."""
    values = [git("config", "user.email", ok=False)]
    env = main_checkout() / "server/cloud.env"
    if env.exists():
        values += [line.split("=", 1)[1].strip().strip("'\"") for line in env.read_text().splitlines()
                   if "=" in line and not line.lstrip().startswith("#")]
    folder = pathlib.Path.home() / ".config/coach"
    values += [path.read_text().strip() for path in folder.glob("token*") if path.is_file()]
    return [value for value in values if len(value) >= 6]


def refuse_private(*texts):
    if any(value.lower() in text.lower() for value in private_values() for text in texts):
        raise NeedsPerson("The change contains a server address, token or e-mail address from this Mac. Nothing was pushed.")


# --- one issue, step by step -------------------------------------------------------------------------------------------

class Job:
    """An issue being built. It is saved after every step, so a restart goes on where it stopped."""

    def __init__(self, saved):
        self.saved = saved

    @classmethod
    def start(cls, issue):
        number = issue["number"]
        return cls({"number": number, "title": issue["title"], "branch": f"issue-{number}-factory",
                    "tree": str(HOME.parent / f"health-issue-{number}"), "step": "build", "round": 1, "starts": 0,
                    "todo": "", "session": None, "built": None, "pr": None, "head": None, "asks": [], "app": False,
                    "reason": None, "waited": 0})

    def __getattr__(self, name):
        try:
            return self.__dict__["saved"][name]
        except KeyError:
            raise AttributeError(name)

    def update(self, **values):
        self.saved.update(values)
        save("job.json", self.saved)

    def label(self, add=(), remove=()):
        gh("issue", "edit", self.number, "-R", REPO, *[a for x in add for a in ("--add-label", x)],
           *[a for x in remove for a in ("--remove-label", x)])

    def comment(self, text):
        refuse_private(text)
        gh("issue", "comment", self.number, "-R", REPO, "--body", text)

    def work(self):
        if self.reason:  # giving up was interrupted, for example without a connection
            raise NeedsPerson(self.reason)
        self.update(starts=self.starts + 1)
        if self.starts > MAX_STARTS:
            raise NeedsPerson(f"It was interrupted {MAX_STARTS} times.")
        if not pathlib.Path(self.tree).exists():
            branch = [self.branch] if git("branch", "--list", self.branch) else ["-b", self.branch, "origin/main"]
            git("worktree", "add", "-q", self.tree, *branch)
        self.label(add=["in-progress"])
        while self.step != "finish":
            getattr(self, self.step)()
        # From here on main has it: finish() works from the list of merged jobs, so a failure there is tried again.
        merged = load("merged.json", [])
        save("merged.json", merged + [self.saved])
        self.forget()

    def forget(self):
        (STATE / "job.json").unlink(missing_ok=True)

    def build(self):
        say(f"#{self.number}: building, round {self.round}")
        prompt = self.todo or build_prompt(issue_text(self.number), self.tree)
        built, session = claude(prompt, self.tree, BUILT, config()["build_usd"], BUILD_LIMIT, [], self.session,
                                number=self.number, role="builder")
        if built["outcome"] != "done":
            raise NeedsPerson(built["reason"])
        self.update(session=session, built=built)
        if git("status", "--porcelain", cwd=self.tree):
            return self.back("There are uncommitted changes. Commit what belongs to the issue and remove the rest.")
        if git("branch", "--show-current", cwd=self.tree) != self.branch:
            raise NeedsPerson("The session left its branch.")
        if not git("rev-list", "origin/main..HEAD", cwd=self.tree):
            raise NeedsPerson("The session said it was done, but committed nothing.")
        self.update(step="review")

    def back(self, todo):
        """Hands the work back to the builder, who still knows what it did."""
        if self.round >= config()["rounds"]:
            raise NeedsPerson(f"Not finished after {self.round} rounds. What was left:\n\n{todo}")
        say(f"#{self.number}: back to the builder.\n    {indented(todo)}")
        record(self.number, "sent back", why=todo[:2000])
        self.update(step="build", round=self.round + 1, todo=todo + "\n\nFix this, run `task test`, commit, and answer as before, "
                    "with the PR text for the whole change.")

    def head_now(self):
        return git("rev-parse", "HEAD", cwd=self.tree)

    def take_in_main(self):
        """Merges the newest main into the branch. False if that conflicts, or main was in it already."""
        git("fetch", "-q", "origin", "main")
        if run("git", "merge-base", "--is-ancestor", "origin/main", "HEAD", cwd=self.tree, ok=False).returncode == 0:
            return False
        if run("git", "merge", "-q", "--no-edit", "origin/main", cwd=self.tree, ok=False).returncode:
            git("merge", "--abort", cwd=self.tree, ok=False)
            self.back("`main` has moved on and conflicts with this branch. Merge origin/main and resolve the conflicts, "
                      "keeping what both sides do.")
        return True

    def review(self):
        self.take_in_main()
        if self.step != "review":
            return
        say(f"#{self.number}: reviewing")
        head = self.head_now()
        refuse_private(git("log", "-p", "--format=%B", "origin/main..HEAD", cwd=self.tree), json.dumps(self.built))
        review, _ = claude(review_prompt(issue_text(self.number), self.built), self.tree, REVIEWED,
                           config()["review_usd"], REVIEW_LIMIT, READ_ONLY, number=self.number, role="reviewer")
        if self.head_now() != head or git("status", "--porcelain", cwd=self.tree):
            raise NeedsPerson("The reviewer changed the code.")
        if review["verdict"] != "pass" or review["problems"]:
            return self.back("A reviewer found this:\n\n" + "\n".join(f"- {p}" for p in review["problems"] or ["No reason given."]))
        say(f"#{self.number}: the reviewer passed it" + "".join(f"\n    You decide: {ask}" for ask in review["must_ask"]))
        self.update(step="propose", head=head, asks=review["must_ask"])

    def propose(self):
        """Pushes the reviewed commit and opens its PR."""
        git("push", "-q", "origin", f"{self.head}:refs/heads/{self.branch}")
        body = (f"{self.built['pr_body']}\n\nFor #{self.number}. Built and reviewed by the factory.\n\n"
                "🤖 Generated with [Claude Code](https://claude.com/claude-code)")
        found = json.loads(gh("pr", "list", "-R", REPO, "--head", self.branch, "--state", "open", "--json", "number"))
        if found:
            gh("pr", "edit", found[0]["number"], "-R", REPO, "--title", self.built["pr_title"], "--body", body)
            self.update(pr=found[0]["number"])
        else:
            url = gh("pr", "create", "-R", REPO, "--head", self.branch, "--base", "main",
                     "--title", self.built["pr_title"], "--body", body)
            self.update(pr=int(url.strip().rsplit("/", 1)[1]))
        self.update(step="check")

    def check(self):
        """Waits until both CI jobs have passed for exactly the reviewed commit."""
        say(f"#{self.number}: PR #{self.pr} waits for CI")
        end = time.monotonic() + CI_LIMIT
        while True:
            runs = json.loads(gh("api", f"repos/{REPO}/commits/{self.head}/check-runs"))["check_runs"]
            latest = {r["name"]: r for r in sorted(runs, key=lambda r: r["id"]) if r["app"]["slug"] == "github-actions"}
            results = [latest.get(name, {}).get("conclusion") for name in CHECKS]
            if all(r == "success" for r in results):
                return self.update(step="merge")
            failed = [name for name, r in zip(CHECKS, results) if r not in (None, "success")]
            if failed:
                run_id = re.search(r"/runs/(\d+)", latest[failed[0]]["details_url"]).group(1)
                log = run("gh", "run", "view", run_id, "-R", REPO, "--log-failed", ok=False).stdout[-6000:]
                return self.back(f"CI failed ({', '.join(failed)}). The end of its log:\n\n{log}")
            if time.monotonic() > end:
                raise Later("CI isn't done after 40 minutes")
            time.sleep(20)

    def merge(self):
        if json.loads(gh("pr", "view", self.pr, "-R", REPO, "--json", "state"))["state"] == "MERGED":
            return self.update(step="finish")  # stopped right after merging it
        if self.take_in_main():  # another merge came in between: CI has to pass on the two together
            if self.step == "merge":
                self.update(step="propose", head=self.head_now())
            return
        files = git("diff", "--name-only", "--no-renames", "origin/main...HEAD", cwd=self.tree).split("\n")
        diff = git("diff", "--no-renames", "origin/main...HEAD", cwd=self.tree)
        self.update(app=any(f.startswith("android/") for f in files))
        reasons = must_ask(files, diff) + self.asks
        if reasons:
            self.hold(reasons)
        labels = names(api(f"issues/{self.number}"))
        if "in-progress" not in labels or "ready-for-agent" not in labels:
            raise NeedsPerson("Its labels were changed while it was being built.")
        say(f"#{self.number}: merging PR #{self.pr}")
        gh("pr", "merge", self.pr, "-R", REPO, "--merge", "--match-head-commit", self.head)
        self.update(step="finish")

    def hold(self, reasons):
        save("held.json", [h for h in load("held.json", []) if h["pr"] != self.pr] + [self.saved])
        raise NeedsPerson(f"PR #{self.pr} is built, reviewed and passes CI, but you merge it, because it changes:\n\n"
                          + "\n".join(f"- {r}" for r in reasons)
                          + "\n\nOnce you have merged it, the factory publishes the app if needed and finishes the issue.")

    def give_up(self, reason):
        """Hands the issue to a person. The branch and the worktree stay."""
        if not self.reason:  # not when it is tried again
            say(f"#{self.number}: a person is needed.\n    {indented(reason)}")
            record(self.number, "needs you", why=reason[:2000], pr=self.pr)
        self.update(reason=reason)
        try:
            self.comment(f"The factory needs you.\n\n{reason}")
        except NeedsPerson:
            self.comment("The factory needs you. The reason can't be published: see its log on the Mac.")
        self.label(add=["ready-for-human"], remove=["ready-for-agent", "in-progress"])
        self.forget()
        notify(f"#{self.number} needs you: {self.title}")


def finish(job):
    """After the merge: the server runs it, phones get the app, and the issue is closed or waits for a check on a device."""
    say(f"#{job.number}: waiting for the deploy")
    if run("task", "--yes", "deployed", ok=False, limit=1200).returncode:
        raise Halt(f"PR #{job.pr} is merged, but the server doesn't run it. See `server/cloud.sh report`.")
    if job.app:
        git("fetch", "-q", "origin", "main")
        git("switch", "-q", "--detach", "origin/main")
        done = run("task", "--yes", "publish", ok=False, limit=3600)
        if done.returncode:
            say(done.stderr[-2000:])
            raise Halt(f"PR #{job.pr} is deployed, but the app couldn't be published.")
    checks = job.built["device_checks"]
    if checks:
        job.comment(f"Merged in #{job.pr} and live. Left to check on a real device:\n\n" + "\n".join(f"- [ ] {c}" for c in checks))
        job.label(add=["built", "ready-for-human"], remove=["ready-for-agent", "in-progress"])
    else:
        gh("issue", "close", job.number, "-R", REPO, "--comment", f"Merged in #{job.pr} and live.")
        job.label(remove=["ready-for-agent", "in-progress", "ready-for-human"])
    if not git("status", "--porcelain", cwd=job.tree, ok=False):
        git("worktree", "remove", job.tree, ok=False)  # refuses by itself if anything is left in it
    record(job.number, "live", pr=job.pr, checks=len(checks))
    notify(f"#{job.number} is live: {job.title}")


def look_at_held():
    """PRs that waited for a person: finishes those that were merged, and forgets those that were closed."""
    for saved in load("held.json", []):
        state = json.loads(gh("pr", "view", saved["pr"], "-R", REPO, "--json", "state"))["state"]
        if state == "OPEN":
            continue
        if state == "MERGED":
            save("merged.json", load("merged.json", []) + [saved])
        save("held.json", [other for other in load("held.json", []) if other["pr"] != saved["pr"]])


def finish_merged():
    for saved in load("merged.json", []):
        finish(Job(saved))
        save("merged.json", [other for other in load("merged.json", []) if other["pr"] != saved["pr"]])


# --- rounds and commands -----------------------------------------------------------------------------------------------

def tick():
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return say("Another round is running")
        if not (STATE / "halted").exists():
            one_round()


def one_round():
    stay_awake()
    job = None
    try:
        if git("status", "--porcelain", "--untracked-files=no"):
            raise Halt(f"There are changes in the factory's own checkout, {HOME}.")
        git("fetch", "-q", "origin", "main")
        before = git("rev-parse", "HEAD")
        git("switch", "-q", "--detach", "origin/main")
        if git("diff", "--name-only", before, "HEAD", "--", "factory"):
            return say("The factory itself was updated: the next round uses it")
        look_at_held()
        finish_merged()
        saved = load("job.json", None)
        if saved:
            job = Job(saved)
        elif time.time() >= load("paused.json", 0) and config()["daily_usd"] - spent_today() >= config()["build_usd"]:
            ready = [issue for issue, reason in queue() if reason is None]
            if ready:
                job = Job.start(ready[0])
                record(job.number, "started", title=job.title)
                save("held.json", [h for h in load("held.json", []) if h["number"] != job.number])
        if job:
            job.work()
            finish_merged()
    except NeedsPerson as reason:
        try:
            job.give_up(str(reason))
        except Later as why:
            say(f"Later: {why}")
    except Later as reason:
        say(f"Later: {reason}")
        if job and (STATE / "job.json").exists():  # it wasn't interrupted, so this doesn't count as a start
            job.update(starts=max(0, job.starts - 1), waited=job.waited + 1)
            if job.waited >= 12 and job.waited % 12 == 0 and not isinstance(reason, Wait):  # about an hour
                notify(f"#{job.number} can't go on: {reason}")
    except Halt as reason:
        (STATE / "halted").write_text(str(reason))
        notify(f"The factory stopped: {reason}")


def status():
    halted = STATE / "halted"
    running = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{AGENT}"], capture_output=True).returncode == 0
    print("On" if running else "Off", f"| stopped itself: {halted.read_text()}" if halted.exists() else "")
    print(f"Used today: ${spent_today():.2f} of ${config()['daily_usd']}, as Claude Code estimates it (on the plan, not billed)")
    if time.time() < load("paused.json", 0):
        print(f"Waits for the plan until {dt.datetime.fromtimestamp(load('paused.json', 0)):%d %b %H:%M}")
    job = load("job.json", None)
    if job:
        print(f"Building #{job['number']} {job['title']}: {job['step']}, round {job['round']}")
        log = (STATE / "log").read_text().splitlines() if (STATE / "log").exists() else []
        last = [line for line in log if re.match(rf"[-\d]+ [:\d]+ #{job['number']}:", line)]
        print(f"  Last in the log: {last[-1] if last else 'nothing yet'}")
    for held in load("held.json", []):
        print(f"Waits for you to merge: PR #{held['pr']} (#{held['number']} {held['title']})")
    for issue, reason in queue():
        if job and issue["number"] == job["number"]:
            continue
        print(f"  #{issue['number']} {issue['title']}: {reason or 'can be built'}")


def history():
    path = STATE / "history.jsonl"
    issues = {}
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # cut off, for example by a restart in the middle of writing it
        issues.setdefault(entry["issue"], []).append(entry)
    if not issues:
        return print("Nothing yet")
    for number, entries in issues.items():
        def all_of(what):
            return [e for e in entries if e["what"] == what]
        sessions = all_of("session")
        ends = [e for e in entries if e["what"] in ("started", "needs you", "live")]
        end = ends[-1] if ends else {"what": "started"}
        pr = f", PR #{end['pr']}" if end.get("pr") else ""
        checks = f", {end['checks']} to check on a device" if end.get("checks") else ""
        outcome = {"live": f"live{pr}{checks}", "needs you": f"waits for you{pr}", "started": "being built"}[end["what"]]
        unknown = sum(e["usd"] is None for e in sessions)
        title = next((e["title"] for e in entries if "title" in e), "")
        print(f"{dt.datetime.fromtimestamp(entries[0]['at']):%d %b} #{number} {title}\n"
              f"       {outcome} | sent back {len(all_of('sent back'))}x, needed you {len(all_of('needs you'))}x | "
              f"{len(sessions)} sessions, {duration(sum(e['seconds'] for e in sessions))}, "
              f"${sum(e['usd'] or 0 for e in sessions):.2f}" + (f" and {unknown} of unknown usage" if unknown else ""))
    live = sum(any(e["what"] == "live" for e in entries) for entries in issues.values())
    alone = sum(any(e["what"] == "live" for e in entries) and not any(e["what"] == "needs you" for e in entries)
                for entries in issues.values())
    print(f"{len(issues)} issues: {live} live, {alone} of them without you")


def on():
    git("fetch", "-q", "origin", "main")
    if run("git", "cat-file", "-e", "origin/main:factory/factory.py", ok=False).returncode:
        sys.exit("The factory isn't on main yet: merge its PR first.")
    if HOME == main_checkout():
        sys.exit("Run this from the factory's own checkout, not the one you work in: it moves to the newest main by itself.")
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "halted").unlink(missing_ok=True)
    off(quiet=True)
    folders = [str(pathlib.Path.home() / ".local/bin"), "/opt/homebrew/bin", str(pathlib.Path(sys.executable).parent),
               "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps({
        "Label": AGENT, "ProgramArguments": [sys.executable, str(HOME / "factory/factory.py"), "tick"],
        "StartInterval": 300, "RunAtLoad": True, "WorkingDirectory": str(HOME), "ExitTimeOut": 30,
        "EnvironmentVariables": {"PATH": ":".join(folders)},
        "StandardOutPath": str(STATE / "log"), "StandardErrorPath": str(STATE / "log")}))
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(PLIST)], check=True)
    print(f"On. Its log: {STATE / 'log'}")


def off(quiet=False):
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{AGENT}"], capture_output=True)
    PLIST.unlink(missing_ok=True)
    if not quiet:
        print("Off")


def main():
    commands = {"tick": tick, "status": status, "history": history, "on": on, "off": off}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("Stopped"))  # so that a running session is ended too
    commands[sys.argv[1]]()


if __name__ == "__main__":
    main()
