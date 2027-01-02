"""Runs the real coach server on a free local port against a temporary database."""
import html
import http.client
import io
import json
import os
import queue
import re
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.request
import wave
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode

from coach import schema
from coach.consent import VERSIONS
from coach.github import Issue, IssueError
from coach.model import MealItem, MedicineLabel, ModelError
from coach.push import PushError
from coach.server import Coach, make_http_server


# The one the turning-off server made, before the reminder ladder (#133), with the circle it started with.
TURNING_OFF_SCHEMA = (Path(__file__).parent / "fixtures" / "turning_off.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""

# The one the ladder server made, before a medicine's times could change (#150), with the circle it started with.
LADDER_SCHEMA = (Path(__file__).parent / "fixtures" / "ladder.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before first up and the "not up yet" alert (#137), with the circle it started with.
NEW_TIMES_SCHEMA = (Path(__file__).parent / "fixtures" / "new_times.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before blood pressure (#155), with the circle it started with.
FIRST_UP_SCHEMA = (Path(__file__).parent / "fixtures" / "first_up.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""

# The one from before reminders to measure blood pressure (#157), with the circle it started with.
BLOOD_PRESSURE_SCHEMA = (Path(__file__).parent / "fixtures" / "blood_pressure.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before records said what measured them (#163), with the circle it started with.
MEASURING_SCHEMA = (Path(__file__).parent / "fixtures" / "measuring.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before phones reported their settings (#130), with the circle it started with.
DEVICES_SCHEMA = (Path(__file__).parent / "fixtures" / "devices.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before the reminder that a watch or band stopped sending (#166), with the circle it started with.
PHONES_SCHEMA = (Path(__file__).parent / "fixtures" / "phones.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before a day could have a reason (#138), with the circle it started with.
SILENT_DEVICE_SCHEMA = (Path(__file__).parent / "fixtures" / "silent_device.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before a blood pressure reading could be said aloud (#158), with the circle it started with.
REASONS_SCHEMA = (Path(__file__).parent / "fixtures" / "reasons.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before the guided setup (#132), with the circle it started with.
SPOKEN_SCHEMA = (Path(__file__).parent / "fixtures" / "spoken.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before measuring could be put off until the evening (#188), with the circle it started with.
SETUP_SCHEMA = (Path(__file__).parent / "fixtures" / "setup.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before caregivers confirmed their time zone (#93), with the circle it started with.
EVENING_SCHEMA = (Path(__file__).parent / "fixtures" / "evening.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before a phone's reports were numbered (#226), with the circle it started with.
TIME_ZONES_SCHEMA = (Path(__file__).parent / "fixtures" / "time_zones.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before caregivers were told that a phone is offline (#179), with the circle it started with.
NUMBERED_SCHEMA = (Path(__file__).parent / "fixtures" / "numbered.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before caregivers were told that notifications are off (#267), with the circle it started with.
OFFLINE_SCHEMA = (Path(__file__).parent / "fixtures" / "offline.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before chores for running the server left the app's to-dos (#219), with the circle it started with.
NOTIFICATIONS_OFF_SCHEMA = (Path(__file__).parent / "fixtures" / "notifications_off.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


# The one from before a meal kept when it was last changed (#181), with the circle it started with.
ADMIN_MESSAGES_SCHEMA = (Path(__file__).parent / "fixtures" / "admin_messages.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
CHANGED_MEALS_SCHEMA = (Path(__file__).parent / "fixtures" / "changed_meals.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
FULL_SCREEN_SCHEMA = (Path(__file__).parent / "fixtures" / "full_screen.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""


def _database(path: Path, script: str) -> Path:
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(script)
    db.commit()
    db.close()
    return path


def turning_off_database(path: Path, script: str = "") -> Path:
    """A database as the turning-off server left it, holding what `script` (SQL) adds."""
    return _database(path, TURNING_OFF_SCHEMA + script)


def ladder_database(path: Path, script: str = "") -> Path:
    """A database as the ladder server left it, holding what `script` (SQL) adds."""
    return _database(path, LADDER_SCHEMA + script)


def new_times_database(path: Path, script: str = "") -> Path:
    """A database as the server that could change a medicine's times left it, holding what `script` (SQL) adds."""
    return _database(path, NEW_TIMES_SCHEMA + script)


def first_up_database(path: Path, script: str = "") -> Path:
    """A database as the server with first up left it, holding what `script` (SQL) adds."""
    return _database(path, FIRST_UP_SCHEMA + script)


def blood_pressure_database(path: Path, script: str = "") -> Path:
    """A database as the first server with blood pressure left it, holding what `script` (SQL) adds."""
    return _database(path, BLOOD_PRESSURE_SCHEMA + script)


def measuring_database(path: Path, script: str = "") -> Path:
    """A database as the server with reminders to measure blood pressure left it, holding what `script` (SQL) adds."""
    return _database(path, MEASURING_SCHEMA + script)


def devices_database(path: Path, script: str = "") -> Path:
    """A database as the server that says what measured each record left it, holding what `script` (SQL) adds."""
    return _database(path, DEVICES_SCHEMA + script)


def phones_database(path: Path, script: str = "") -> Path:
    """A database as the server that keeps what phones report left it, holding what `script` (SQL) adds."""
    return _database(path, PHONES_SCHEMA + script)


def silent_device_database(path: Path, script: str = "") -> Path:
    """A database as the server that reminds when a device stops sending left it, holding what `script` (SQL) adds."""
    return _database(path, SILENT_DEVICE_SCHEMA + script)


def reasons_database(path: Path, script: str = "") -> Path:
    """A database as the server that keeps days with a reason left it, holding what `script` (SQL) adds."""
    return _database(path, REASONS_SCHEMA + script)


def spoken_database(path: Path, script: str = "") -> Path:
    """A database as the server that takes readings said aloud left it, holding what `script` (SQL) adds."""
    return _database(path, SPOKEN_SCHEMA + script)


def setup_database(path: Path, script: str = "") -> Path:
    """A database as the server with the guided setup left it, holding what `script` (SQL) adds."""
    return _database(path, SETUP_SCHEMA + script)


def evening_database(path: Path, script: str = "") -> Path:
    """A database as the server that puts measuring off until the evening left it, holding what `script` (SQL) adds."""
    return _database(path, EVENING_SCHEMA + script)


def time_zones_database(path: Path, script: str = "") -> Path:
    """A database as the server whose caregivers confirm their time zone left it, holding what `script` (SQL) adds."""
    return _database(path, TIME_ZONES_SCHEMA + script)


def numbered_database(path: Path, script: str = "") -> Path:
    """A database as the server that numbers a phone's reports left it, holding what `script` (SQL) adds."""
    return _database(path, NUMBERED_SCHEMA + script)


def offline_database(path: Path, script: str = "") -> Path:
    """A database as the server that tells of an offline phone left it, holding what `script` (SQL) adds."""
    return _database(path, OFFLINE_SCHEMA + script)


def notifications_off_database(path: Path, script: str = "") -> Path:
    """A database as the server that tells of notifications that are off left it, holding what `script` (SQL) adds."""
    return _database(path, NOTIFICATIONS_OFF_SCHEMA + script)


def admin_messages_database(path: Path, script: str = "") -> Path:
    """A database as the server that tells the admin through ntfy only left it, holding what `script` (SQL) adds."""
    return _database(path, ADMIN_MESSAGES_SCHEMA + script)


def changed_meals_database(path: Path, script: str = "") -> Path:
    """A database as the server that keeps when a meal was last changed left it, holding what `script` (SQL) adds."""
    return _database(path, CHANGED_MEALS_SCHEMA + script)


def full_screen_database(path: Path, script: str = "") -> Path:
    """A database as the server with a choice of the alarm's full screen left it, holding what `script` (SQL) adds."""
    return _database(path, FULL_SCREEN_SCHEMA + script)


# With COACH_TEST_UPGRADED set, every server without a database of its own starts on an upgraded one, so the whole suite
# checks that an upgraded database behaves as a new one does. turning_off: the one from before the reminder ladder;
# ladder: the one from before a medicine's times could change; new_times: the one from before first up; first_up: the one from before blood pressure;
# blood_pressure: the one from before reminders to measure it; measuring: the one from before records said what measured them;
# devices: the one from before phones reported their settings; phones: the one from before the reminder that a device stopped sending;
# silent_device: the one from before a day could have a reason; reasons: the one from before a reading could be said aloud;
# spoken: the one from before the guided setup; setup: the one from before measuring could be put off until the evening;
# evening: the one from before caregivers confirmed their time zone;
# time_zones: the one from before a phone's reports were numbered; numbered: the one from before caregivers were told that a phone is offline;
# offline: the one from before they were told that notifications are off;
# notifications_off: the one from before chores for running the server left the app's to-dos;
# admin_messages: the one from before a meal kept when it was last changed;
# changed_meals: the one from before the medicine alarm's full screen was a choice;
# full_screen: the one from before caregivers could be told about glucose.
# newest: the last of these, so a new one goes at the end.
OLDER = {"turning_off": turning_off_database, "ladder": ladder_database, "new_times": new_times_database, "first_up": first_up_database,
         "blood_pressure": blood_pressure_database, "measuring": measuring_database, "devices": devices_database, "phones": phones_database,
         "silent_device": silent_device_database, "reasons": reasons_database, "spoken": spoken_database, "setup": setup_database, "evening": evening_database,
         "time_zones": time_zones_database, "numbered": numbered_database, "offline": offline_database, "notifications_off": notifications_off_database,
         "admin_messages": admin_messages_database, "changed_meals": changed_meals_database,
         "full_screen": full_screen_database}
_from = os.environ.get("COACH_TEST_UPGRADED")
UPGRADED = (list(OLDER.values())[-1] if _from == "newest" else OLDER[_from]) if _from else None


class FakeClock:
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


class FakeTimer:
    """A monotonic clock in seconds that moves only when something advances it."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeModel:
    """Stands in for OpenRouter: returns the queued estimate, or fails when `fail` is set.
    Each call takes `takes` seconds on the server's timer."""

    def __init__(self, timer: FakeTimer):
        self.items = [MealItem("egusi soup", 650), MealItem("pounded yam", 550)]
        self.fail = False
        self.takes = 3.0
        self.seen = []
        self.revisions = []  # the Revision each call came with, None for a first estimate
        self.marked = []  # whether each call's photo came with the user's marks drawn on it
        self.during = None  # called once, mid-estimate: what else happens while the model thinks
        self._timer = timer
        # The morning summary: what the model writes, and the facts it was given each time.
        self.summary = "A steady night. Today, a short walk after lunch keeps the day on track."
        self.summary_fail = False
        self.summaries = []
        self.spent = 0.0  # US dollars this month
        # What it reads on a photo of medicines, and the photos it got.
        self.labels = [MedicineLabel("Lisinopril", "10 mg", 1, "tablet", ("08:00",), directions="Take ONE tablet at 8 am")]
        self.photos = []
        # What it writes for the spoken alarm, and what it was told each time.
        self.sentences = ["Good {part}. It’s time for {name}, {how_many}.", "The white one: {name}, {how_many}."]
        self.reminders = []

    def read_medicines(self, photo: bytes, mime: str):
        self.photos.append((photo, mime))
        if self.fail:
            raise ModelError("model unavailable")
        return list(self.labels)

    def write_reminders(self, name, how_many, part_of_day):
        self.reminders.append((name, how_many, part_of_day))
        if self.fail:
            raise ModelError("model unavailable")
        return [s.format(name=name, how_many=how_many, part=part_of_day) for s in self.sentences]

    def spent_this_month(self) -> float:
        if self.fail:
            raise ModelError("model unavailable")
        return self.spent

    def estimate_meal(self, photo: bytes, mime: str, caption, revision=None, marked=False):
        self.seen.append((photo, mime, caption))
        self.marked.append(marked)
        self.revisions.append(revision)
        if self.during:
            during, self.during = self.during, None
            during()
        self._timer.now += self.takes
        if self.fail:
            raise ModelError("model unavailable")
        return list(self.items)

    def write_summary(self, facts: dict) -> str:
        self.summaries.append(facts)
        if self.summary_fail:
            raise ModelError("model unavailable")
        return self.summary


class FakeSpeech:
    """Stands in for OpenAI's transcription: answers `said` whatever it hears, or fails when `fail` is set."""

    def __init__(self):
        self.said = "One thirty-five over eighty-two."
        self.fail = False
        self.recordings = []

    def write_down(self, recording: bytes) -> str:
        self.recordings.append(recording)
        if self.fail:
            raise ModelError("speech unavailable")
        return self.said


def wav(seconds: float = 3.0) -> bytes:
    """A silent recording, as the app makes them."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16_000)
        w.writeframes(bytes(2 * int(seconds * 16_000)))
    return out.getvalue()


class FakeIssues:
    """Stands in for GitHub: records each issue filed and numbers them from 1, or refuses with `fail` (its message)."""

    def __init__(self):
        self.filed = []
        self.fail = None

    def create_issue(self, title: str, body: str, labels: list[str]) -> Issue:
        if self.fail:
            raise IssueError(self.fail)
        self.filed.append({"title": title, "body": body, "labels": labels})
        n = len(self.filed)
        return Issue(n, f"https://github.com/test/repo/issues/{n}")


class FakePush:
    """Stands in for ntfy: records each message, or fails when `fail` is set."""

    def __init__(self):
        self._sent = queue.Queue()
        self.fail = False

    def next(self):
        """The next message, waiting for it: the server sends them on the side."""
        return self._sent.get(timeout=5)

    def all(self) -> list:
        """Every message sent by now and not read yet: for a check that sends them itself."""
        return [self._sent.get_nowait() for _ in range(self._sent.qsize())]

    def quiet(self) -> bool:
        """Whether nothing else comes, for a moment."""
        try:
            self._sent.get(timeout=0.1)
            return False
        except queue.Empty:
            return True

    def send(self, title: str, text: str) -> None:
        if self.fail:
            raise OSError("no route")
        self._sent.put((title, text))


class FakeWebPush:
    """Stands in for Google's and Apple's push services: records which browser each alert went to, or raises `fail`."""
    public_key = "test-key"

    def __init__(self):
        self.sent = []
        self.fail = None
        self.fail_for = set()  # browsers whose service is down

    def send(self, endpoint: str) -> None:
        if self.fail:
            raise self.fail
        if endpoint in self.fail_for:
            raise PushError("the push service said 503")
        self.sent.append(endpoint)


class Panels(HTMLParser):
    """Finds what has the colour of a card inside something else that has it: nobody would see it (#277)."""
    KINDS = {"card", "rows", "tile", "bars"}
    EMPTY = {"meta", "link", "input", "img", "br"}

    def __init__(self, page: str):
        super().__init__()
        self.nested, self._open = [], []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        kind = "table" if tag == "table" else next((c for c in (dict(attrs).get("class") or "").split() if c in self.KINDS), None)
        if kind:
            self.nested += [f"{kind} in {outer}" for _, outer in self._open if outer]
        if tag not in self.EMPTY:
            self._open.append((tag, kind))

    def handle_endtag(self, tag):
        while self._open and self._open.pop()[0] != tag:
            pass


class Page:
    """What a browser shows: the status, the page's HTML, and where it ended up."""

    def __init__(self, status, html, path, headers, body=b""):
        self.status, self.html, self.path, self.headers, self.body = status, html, path, headers, body
        if "<main>" in html:
            nested = Panels(html).nested
            assert not nested, f"{path}: {nested}"

    @property
    def text(self) -> str:
        return " ".join(html.unescape(re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", self.html, flags=re.S)).split())

    @property
    def buttons(self) -> list[tuple[str, str]]:
        """The kind and the words of each, as `web._submit` has them."""
        return [(kind.strip(), html.unescape(text)) for kind, text in re.findall(r'<(?:a|button) class="b ?([^"]*)"[^>]*>([^<]*)</', self.html)]

    def find(self, pattern: str) -> str:
        """The first group of `pattern` in the page's HTML."""
        found = re.search(pattern, self.html, re.S)
        assert found, f"{pattern} isn't in: {self.text}"
        return html.unescape(found[1])


CHROME = "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Mobile Safari/537.36"


class Browser:
    """A browser: keeps cookies and follows redirects, as the web pages expect."""

    def __init__(self, server, agent=CHROME):
        self._server = server
        self.agent = agent
        self.cookies = {}

    def get(self, path, **headers):
        return self._ask("GET", path, None, headers)

    def post(self, path, headers=None, **fields):
        return self._ask("POST", path, urlencode(fields), headers or {})

    def upload(self, path, photo: bytes, name="photo", **fields):
        """Sends a form with a photo in it, as browsers do."""
        body = b"\r\n".join((*(f'--zz\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}'.encode() for k, v in fields.items()), b"--zz", f'Content-Disposition: form-data; name="{name}"; filename="a.jpg"'.encode(),
                              b"Content-Type: image/jpeg", b"", photo, b"--zz--", b""))
        return self._ask("POST", path, body, {"Content-Type": "multipart/form-data; boundary=zz"})

    def _ask(self, method, path, body, headers):
        host = self._server.base.removeprefix("http://")
        path = path.removeprefix(self._server.base)
        sent = {"User-Agent": self.agent, **headers}
        if body is not None:
            sent = {"Origin": self._server.base, "Content-Type": "application/x-www-form-urlencoded", **sent}
        if self.cookies:
            sent["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        connection = http.client.HTTPConnection(host, timeout=5)
        try:
            connection.request(method, path, body, sent)
            answer = connection.getresponse()
            data = answer.read()
            text = data.decode(errors="replace")
        finally:
            connection.close()
        for cookie in answer.headers.get_all("Set-Cookie") or []:
            name, _, value = cookie.split(";")[0].partition("=")
            if value and "Max-Age=0" not in cookie:
                self.cookies[name] = value
            else:
                self.cookies.pop(name, None)
        if answer.status == 303:
            return self.get(answer.headers["Location"])
        return Page(answer.status, text, path, answer.headers, data)


class Server:
    """Context manager: a running server plus helpers to call it like the app does."""

    def __init__(self, start=datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc), rules=None, db=None, revision=None,
                 agreed=None, confirmed=None, upgraded=True, alerts_asked=True, time_asked=True, **settings):
        """`rules` replaces the coach's own rules (None keeps them).
        `agreed`: every owner has said yes to everything (True, the default without a `db`), or is as the database says.
        `confirmed`: every circle has every module on (True, the default without a `db`), or starts as the server makes it.
        `upgraded`: False starts on a new database even with COACH_TEST_UPGRADED.
        `alerts_asked`: the caregivers a test adds have answered which alerts they want, so their first page is the circle's.
        `time_asked`: likewise that their time zone is right: UTC, until the test says another.
        `settings`: more of `Coach`'s own (`hosting_usd`).
        `db`: an existing database to start on (an older one, to check it is upgraded); default a new one."""
        self.clock = FakeClock(start)
        self.timer = FakeTimer()
        self.model = FakeModel(self.timer)
        self.rules = rules
        self.speech = FakeSpeech()
        self.issues = FakeIssues()
        self.push = FakePush()
        self.web_push = FakeWebPush()
        self.db = db
        self.revision = revision
        self.settings = {"web_push": self.web_push, "speech": self.speech, "is_admin_topic": True, **settings}
        self.agreed = db is None if agreed is None else agreed
        self.confirmed = db is None if confirmed is None else confirmed
        self.upgraded = upgraded
        self.alerts_asked, self.time_asked = alerts_asked, time_asked

    def __enter__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = self.db or Path(self._tmp.name) / "coach.db"
        if self.db is None and UPGRADED and self.upgraded:
            UPGRADED(self.path)
        self.coach = Coach(self.path, clock=self.clock, model=self.model,
                           timer=self.timer, rules=self.rules, issues=self.issues, push=self.push, **self.settings,
                           **({"revision": self.revision} if self.revision else {}))
        make = self.coach.new_circle
        self.coach.new_circle = lambda *a, confirmed=self.confirmed, **k: self._ready(make(*a, **k), confirmed)
        self._ready(1, self.confirmed)
        add, store = self.coach.add_caregiver, self.coach.store

        def added(circle, person, *a, **k):
            add(circle, person, *a, **k)
            if self.alerts_asked:
                store.set_alerts(circle, person)
            if self.time_asked and not store.own_time(person).is_confirmed:
                store.set_time_zone(person, store.own_time(person).zone)
        self.coach.add_caregiver = added
        self._http = make_http_server(self.coach, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._http.shutdown()
        self._http.server_close()
        self.coach.close()
        self._tmp.cleanup()

    def call(self, method, path, body=None, token=None):
        """Returns (status, parsed JSON body)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def _ready(self, circle, confirmed):
        """Brings a new circle to where most tests start. Returns it."""
        if self.agreed:
            self.agree(circle)
        if confirmed:
            with self.coach.store.transaction() as db:
                db.executemany("INSERT OR REPLACE INTO circle_module (circle_id, module, is_on) VALUES (?, ?, 1)",
                               [(circle, module) for module in schema.MODULES])
        return circle

    def agree(self, circle, **no):
        """The owner's answers as their phone sends them: yes to all but those named (`ai_photos=False`). Returns the circle."""
        answers = [{"about": a, "agreed": no.get(a, True), "version": v} for a, v in VERSIONS.items()]
        self.coach.circle(circle).answer_consent({"answers": answers, "present": "Amara",
                                                   "people": self.coach.circle(circle).data.people()})
        return circle

    def pair(self, circle=None):
        """Pairs like a fresh phone would and returns the app token. `circle`: whose phone; default the first's."""
        code = self.coach.new_pairing_code(**({"circle": circle} if circle else {}))
        status, body = self.call("POST", "/pair", {"code": code})
        assert status == 200, (status, body)
        return body["token"]


class Stream:
    """An open GET /events connection, read the way the app reads it. Context manager."""

    def __init__(self, server, token=None, last_id=None, timeout=5):
        port = int(server.base.rsplit(":", 1)[1])
        self._conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if last_id is not None:
            headers["Last-Event-ID"] = str(last_id)
        self._conn.request("GET", "/events", headers=headers)
        self._resp = self._conn.getresponse()
        self.status = self._resp.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._conn.close()

    def next(self):
        """The next event as {"id", **data}, or {"comment": text} for a comment line."""
        fields = {}
        while True:
            line = self._resp.readline().decode()
            if not line:
                raise EOFError("stream closed")
            line = line.rstrip("\n")
            if line.startswith(":"):
                return {"comment": line[1:].strip()}
            if line == "":
                if fields:
                    return {"id": int(fields["id"]), **json.loads(fields["data"])}
                continue
            name, _, value = line.partition(":")
            fields[name] = value.removeprefix(" ")

    def message(self):
        """The next message, skipping comments (heartbeats and the end-of-backlog marker)."""
        while "comment" in (event := self.next()):
            pass
        return event

    def backlog(self):
        """The messages the server replays on connecting, up to its "ready" marker."""
        messages = []
        while (event := self.next()) != {"comment": "ready"}:
            if "comment" not in event:
                messages.append(event)
        return messages


FITBIT = "com.google.android.apps.fitness"
PHONE = "com.android.healthconnect.phone"
LINGO = "com.abbott.lingo.wellness"


def _iso(t):
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def sample(kind, record_id, start, end=None, source=FITBIT, offset=-6 * 3600, **fields):
    """A synthetic Health Connect record of any type, as the app uploads it. Times are aware datetimes;
    `end` is None for single-moment types (resting heart rate, HRV, glucose)."""
    return {"id": record_id, "type": kind, "source": source, "start": _iso(start),
            "end": _iso(end) if end else None, "start_offset": offset, "end_offset": offset if end else None,
            **fields}


def steps(record_id, start, count, minutes=15, source=FITBIT, offset=-6 * 3600):
    """A synthetic Health Connect steps record as the app uploads it. `start` is an aware datetime."""
    end = start + timedelta(minutes=minutes)
    iso = lambda t: t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"id": record_id, "type": "steps", "source": source, "start": iso(start), "end": iso(end),
            "start_offset": offset, "end_offset": offset, "count": count}
