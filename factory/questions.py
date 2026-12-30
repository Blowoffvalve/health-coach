"""What the factory needs from the owner, in the files they answer in anyway: `.scratch/issue-<n>-questions.md`, one per issue.

A session run by hand writes the same file in the same layout: rounds of numbered questions, each with an **Answer:**, and
after a round what was taken from it. So the factory only ever adds to the end of a file, whoever began it, and fills in an
empty answer that the owner gave elsewhere. While a file was
changed by somebody else in the last two minutes it is left alone, because they may be typing in it.
"""
import contextlib
import datetime as dt
import fcntl
import json
import re
import time

STILL = 120  # seconds
HOW = "From the factory. Answer however you like: agreeing takes the recommendation. Your answers are copied to the issue, which is public."


class Questions:
    def __init__(self, folder, state):
        self.folder, self.state = folder, state
        saved = json.loads(state.read_text()) if state.exists() else {}
        self.items = saved.get("items", [])
        self.notes = saved.get("notes", [])  # what was taken from a round, still to be written

    @property
    def wrote(self):
        """When the factory itself last changed each file. Two threads ask the owner, in the same files."""
        path = self.state.with_name("questions-wrote.json")
        return json.loads(path.read_text()) if path.exists() else {}

    @contextlib.contextmanager
    def alone(self):
        """Only one thread at a time changes the files."""
        self.state.parent.mkdir(parents=True, exist_ok=True)
        with open(self.state.with_name("questions.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def file(self, issue):
        return self.folder / f"issue-{issue}-questions.md"

    def open(self, *kinds, issue=None):
        return [i for i in self.items if i["answer"] is None and (not kinds or i["kind"] in kinds) and issue in (None, i["issue"])]

    def add(self, kind, issue, name, title, body, check=None):
        """Adds a question about an issue called `name`, unless the same one is open. True if it is new."""
        if any((i["kind"], i["issue"], i["title"], i["check"]) == (kind, issue, title, check) for i in self.open()):
            return False
        self.items.append({"kind": kind, "issue": issue, "name": name, "title": title, "body": body, "check": check,
                           "number": None, "draft": "", "answer": None})
        self.keep()
        return True

    def took(self, issue, points):
        """What the factory concluded from the last round's answers."""
        self.notes.append({"issue": issue, "points": list(points)})
        self.keep()

    def close(self, item, answer=None):
        item["answer"] = answer or item["draft"] or "-"
        item["fill"] = item["number"] is not None and not item["draft"]  # answered on the phone or on GitHub
        self.keep()

    def busy(self, issue):
        file = self.file(issue)
        if not file.exists():
            return False
        changed = file.stat().st_mtime
        return changed != self.wrote.get(file.name) and time.time() - changed < STILL

    def read(self):
        """Takes over what was written under each open question."""
        for issue in {i["issue"] for i in self.open()}:
            if self.busy(issue):
                continue
            file = self.file(issue)
            written = answers(file.read_text()) if file.exists() else {}
            for item in self.open(issue=issue):
                if item["number"] in written:
                    item["draft"] = written[item["number"]]
                else:
                    item["number"] = None  # not written yet, or the file is gone: it is asked in a new round
        self.keep()

    def write(self):
        """Adds what is new to the files: what was taken from the last round, and then the next one."""
        with self.alone():
            self.write_files()

    def write_files(self):
        for issue in sorted({i["issue"] for i in self.items if i.get("fill") or (i["answer"] is None and i["number"] is None)}
                            | {n["issue"] for n in self.notes}):
            if self.busy(issue):
                continue
            file, new = self.file(issue), [i for i in self.open(issue=issue) if i["number"] is None]
            text = file.read_text() if file.exists() else f"# {new[0]['name']} (#{issue})\n" if new else ""
            for item in self.items:
                if item["issue"] == issue and item.pop("fill", False):
                    text = fill(text, item["number"], item["answer"])
            rounds = [int(n) for n in re.findall(r"^## Round (\d+)", text, re.M)]
            points = [p for n in self.notes if n["issue"] == issue for p in n["points"]]
            if points and text:
                text = text.rstrip("\n") + f"\n\n## What I took from round {max(rounds, default=1)}\n\n"
                text += "".join(f"- {plain(p)}\n" for p in points)
            if new:
                today = dt.date.today()
                text = text.rstrip("\n") + f"\n\n## Round {max(rounds, default=0) + 1} ({today.day} {today:%B})\n\n{HOW}\n"
                number = max([int(n) for n in re.findall(r"^### (\d+)\. ", text, re.M)], default=0)
                for number, item in enumerate(new, number + 1):
                    item["number"] = number
                    text += f"\n### {number}. {item['title']}\n\n{plain(item['body'])}\n\n**Answer:** {item['draft']}\n"
            if text:
                self.folder.mkdir(parents=True, exist_ok=True)
                part = file.with_suffix(".new")
                part.write_text(text)
                part.replace(file)
                put(self.state.with_name("questions-wrote.json"), self.wrote | {file.name: file.stat().st_mtime})
            self.notes = [n for n in self.notes if n["issue"] != issue]
            self.keep()

    def keep(self):
        put(self.state, {"items": self.items, "notes": self.notes})


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps(value, indent=1))
    new.replace(path)


def fill(text, number, answer):
    """The text with an answer put under a question, if there is none yet."""
    if answers(text).get(number) != "":
        return text
    before, question, after = text.partition(f"\n### {number}. ")
    return before + question + re.sub(r"^\*\*Answer:\*\* *$", lambda _: f"**Answer:** {answer}", after, count=1, flags=re.M)


def plain(body):
    """Without lines that would look like a question or an answer of the file itself."""
    return re.sub(r"^(#{1,6} |\*\*Answer:\*\*|---)", r"\\\1", body.strip(), flags=re.M)


def answers(text):
    """The text under **Answer:** of each numbered question."""
    found, number, reading = {}, None, False
    for line in text.splitlines():
        if title := re.match(r"### (\d+)\. ", line):
            number, reading = int(title[1]), False
        elif re.match(r"#{1,3} |---", line):
            number, reading = None, False
        elif number is not None and line.startswith("**Answer:**"):
            reading, found[number] = True, line.removeprefix("**Answer:**").strip()
        elif reading:
            found[number] += "\n" + line
    return {number: answer.strip() for number, answer in found.items()}


def is_yes(answer):
    """A plain yes, which needs no reading. Other ways to agree are for `factory.meaning`, so this list needn't grow."""
    return re.fullmatch(r"(yes|y|ok|okay|works|merge)([ ,]*(merge|works)( it)?)?[.! ]*",
                        answer.strip(), re.I) is not None


def is_not_yet(answer):
    return re.fullmatch(r"(no|n|not yet|wait|later)[.! ]*", answer.strip(), re.I) is not None
