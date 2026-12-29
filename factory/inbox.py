"""What the factory needs from the owner, as one Markdown file they answer in: `.scratch/factory-inbox.md`.

The questions are kept in the state folder; the file is written from them, and only the text under **Answer:** is read back.
While the file was changed in the last two minutes it is left alone, because somebody may be typing in it.
"""
import datetime as dt
import json
import os
import re
import time

STILL = 120  # seconds
INTRO = """# Factory inbox

What the factory needs from you, the longest waiting first. Write under **Answer:** and save. It reads this file every 5
minutes, or when the issue it is building is done. Everything an issue asks has to be answered before it goes on.
Your answers are copied to the issue on GitHub, which is public: no health data.
"""


class Inbox:
    def __init__(self, file, state):
        self.file, self.state = file, state
        self.items = json.loads(state.read_text()) if state.exists() else []

    def open(self):
        return [item for item in self.items if item["answer"] is None]

    def add(self, kind, title, body, **about):
        """Adds a question, unless the same one is open. True if it is new."""
        if any((i["kind"], i["title"], i["about"]) == (kind, title, about) for i in self.open()):
            return False
        number = max((i["number"] for i in self.items), default=0) + 1
        self.items.append({"number": number, "kind": kind, "title": title, "body": body, "about": about, "draft": "",
                           "answer": None, "at": dt.date.today().isoformat()})
        self.keep()
        return True

    def busy(self):
        return self.file.exists() and time.time() - self.file.stat().st_mtime < STILL

    def read(self):
        """Takes over what was written under each open question. False if somebody may be typing."""
        if self.busy():
            return False
        written = answers(self.file.read_text()) if self.file.exists() else {}
        for item in self.open():
            item["draft"] = written.get(item["number"], item["draft"])
        self.keep()
        return True

    def close(self, item, answer=None):
        item["answer"] = answer or item["draft"] or "-"
        self.keep()

    def keep(self):
        self.state.parent.mkdir(parents=True, exist_ok=True)
        new = self.state.with_suffix(".new")
        new.write_text(json.dumps(self.items, indent=1))
        new.replace(self.state)

    def write(self):
        """Brings the file up to date, keeping the one before beside the state. Not while somebody may be typing."""
        text = self.text()
        before = self.file.read_text() if self.file.exists() else ""
        if text == before or self.busy() or not (before or self.items):
            return
        self.file.parent.mkdir(parents=True, exist_ok=True)
        if before:
            self.state.with_name("inbox-before.md").write_text(before)
        new = self.file.with_suffix(".new")
        new.write_text(text)
        new.replace(self.file)
        # What the factory wrote itself isn't somebody typing.
        then = time.time() - STILL - 1
        os.utime(self.file, (then, then))

    def text(self):
        waiting = self.open()
        parts = [INTRO, "\n## Waiting for you\n", "" if waiting else "\nNothing.\n"]
        for item in waiting:
            parts.append(f"\n### {item['number']}. {item['title']}\n\n{plain(item['body'])}\n\n**Answer:** {item['draft']}\n")
        done = [item for item in self.items if item["answer"] is not None][-20:]
        if done:
            parts.append("\n## Answered\n\n")
            parts += [f"- {item['number']}. {item['title']}: {' '.join(item['answer'].split())[:200]}\n" for item in reversed(done)]
        return "".join(parts)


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
    """A plain yes. "Yes, but ..." isn't one."""
    return re.fullmatch(r"(yes|y|ok|okay|works|merge)([ ,]*(merge|works)( it)?)?[.! ]*", answer.strip(), re.I) is not None


def is_not_yet(answer):
    return re.fullmatch(r"(no|n|not yet|wait|later)[.! ]*", answer.strip(), re.I) is not None
