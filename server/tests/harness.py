"""Runs the real coach server on a free local port against a temporary database."""
import html
import http.client
import json
import os
import queue
import re
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from coach import schema
from coach.consent import VERSIONS
from coach.github import Issue, IssueError
from coach.model import MealItem, MedicineLabel, ModelError
from coach.push import PushError
from coach.server import Coach, make_http_server


# The database the single-user server made, before circles (#68).
SINGLE_USER_SCHEMA = (Path(__file__).parent / "fixtures" / "single_user.sql").read_text()
# The one the first circles server made, before people had roles (#69), with the circle it started with.
CIRCLES_SCHEMA = (Path(__file__).parent / "fixtures" / "circles.sql").read_text() + """
INSERT INTO person (id) VALUES (1);
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
"""
# The one the people server made, before web sign-in (#70), with the circle it started with.
PEOPLE_SCHEMA = (Path(__file__).parent / "fixtures" / "people.sql").read_text() + """
INSERT INTO person (id, is_admin) VALUES (1, 1);
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
"""
# The one the web sign-in server made, before consent (#71), with the circle it started with.
SIGN_IN_SCHEMA = (Path(__file__).parent / "fixtures" / "sign_in.sql").read_text() + """
INSERT INTO person (id, is_admin) VALUES (1, 1);
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the consent server made, before settings changes were recorded (#108), with the circle it started with.
CONSENT_SCHEMA = (Path(__file__).parent / "fixtures" / "consent.sql").read_text() + """
INSERT INTO person (id, is_admin) VALUES (1, 1);
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the settings-change server made, before conditions (#72), with the circle it started with.
SETTINGS_CHANGE_SCHEMA = (Path(__file__).parent / "fixtures" / "settings_change.sql").read_text() + """
INSERT INTO person (id, is_admin) VALUES (1, 1);
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the conditions server made, before Simple and Full Home (#73), with the circle it started with.
CONDITIONS_SCHEMA = (Path(__file__).parent / "fixtures" / "conditions.sql").read_text() + """
INSERT INTO person (id, is_admin) VALUES (1, 1);
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the Simple Home server made, before invitations (#74), with the circle it started with.
SIMPLE_HOME_SCHEMA = (Path(__file__).parent / "fixtures" / "simple_home.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the invitations server made, before medicines (#56), with the circle it started with.
INVITATIONS_SCHEMA = (Path(__file__).parent / "fixtures" / "invitations.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the medicines server made, before text or voice (#77), with the circle it started with.
MEDICINES_SCHEMA = (Path(__file__).parent / "fixtures" / "medicines.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the preferences server made, before lab reports (#60), with the circle it started with.
PREFERENCES_SCHEMA = (Path(__file__).parent / "fixtures" / "preferences.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""
# The one the lab-reports server made, before turning off coach (#76), with the circle it started with.
LAB_REPORTS_SCHEMA = (Path(__file__).parent / "fixtures" / "lab_reports.sql").read_text() + """
INSERT INTO person (id, is_admin, home) VALUES (1, 1, 'full');
INSERT INTO circle (id, owner_id, created_at) VALUES (1, 1, '2026-12-01T00:00:00.000Z');
INSERT INTO circle_module (circle_id, module, is_on)
    VALUES (1, 'glucose', 1), (1, 'meals', 1), (1, 'weigh_in', 1), (1, 'walk', 1), (1, 'sleep', 1);
"""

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


def _database(path: Path, script: str) -> Path:
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(script)
    db.commit()
    db.close()
    return path


def single_user_database(path: Path, script: str = "") -> Path:
    """A database as the single-user server left it, holding what `script` (SQL) adds."""
    return _database(path, SINGLE_USER_SCHEMA + script)


def circles_database(path: Path, script: str = "") -> Path:
    """A database as the first circles server left it, holding what `script` (SQL) adds."""
    return _database(path, CIRCLES_SCHEMA + script)


def people_database(path: Path, script: str = "") -> Path:
    """A database as the people server left it, holding what `script` (SQL) adds."""
    return _database(path, PEOPLE_SCHEMA + script)


def sign_in_database(path: Path, script: str = "") -> Path:
    """A database as the web sign-in server left it, holding what `script` (SQL) adds."""
    return _database(path, SIGN_IN_SCHEMA + script)


def consent_database(path: Path, script: str = "") -> Path:
    """A database as the consent server left it, holding what `script` (SQL) adds."""
    return _database(path, CONSENT_SCHEMA + script)


def settings_change_database(path: Path, script: str = "") -> Path:
    """A database as the settings-change server left it, holding what `script` (SQL) adds."""
    return _database(path, SETTINGS_CHANGE_SCHEMA + script)


def conditions_database(path: Path, script: str = "") -> Path:
    """A database as the conditions server left it, holding what `script` (SQL) adds."""
    return _database(path, CONDITIONS_SCHEMA + script)


def simple_home_database(path: Path, script: str = "") -> Path:
    """A database as the Simple Home server left it, holding what `script` (SQL) adds."""
    return _database(path, SIMPLE_HOME_SCHEMA + script)


def invitations_database(path: Path, script: str = "") -> Path:
    """A database as the invitations server left it, holding what `script` (SQL) adds."""
    return _database(path, INVITATIONS_SCHEMA + script)


def medicines_database(path: Path, script: str = "") -> Path:
    """A database as the medicines server left it, holding what `script` (SQL) adds."""
    return _database(path, MEDICINES_SCHEMA + script)


def preferences_database(path: Path, script: str = "") -> Path:
    """A database as the preferences server left it, holding what `script` (SQL) adds."""
    return _database(path, PREFERENCES_SCHEMA + script)


def lab_reports_database(path: Path, script: str = "") -> Path:
    """A database as the lab-reports server left it, holding what `script` (SQL) adds."""
    return _database(path, LAB_REPORTS_SCHEMA + script)


def turning_off_database(path: Path, script: str = "") -> Path:
    """A database as the turning-off server left it, holding what `script` (SQL) adds."""
    return _database(path, TURNING_OFF_SCHEMA + script)


def ladder_database(path: Path, script: str = "") -> Path:
    """A database as the ladder server left it, holding what `script` (SQL) adds."""
    return _database(path, LADDER_SCHEMA + script)


# With COACH_TEST_UPGRADED set, every server without a database of its own starts on an upgraded one, so the whole suite
# checks that an upgraded database behaves as a new one does. 1: the single-user server's; circles: the first circles
# one's; people: the one's before web sign-in; sign_in: the one's before consent; consent: the one's before settings
# changes; settings_change: the one's before conditions; conditions: the one's before Simple and Full Home;
# simple_home: the one's before invitations; invitations: the one's before medicines;
# medicines: the one's before text or voice; preferences: the one's before lab reports; lab_reports: the one's before turning off coach;
# turning_off: the one's before the reminder ladder; ladder: the one's before a medicine's times could change.
# newest: the last of these, so a new one goes at the end.
OLDER = {"1": single_user_database, "circles": circles_database,
         "people": people_database, "sign_in": sign_in_database, "consent": consent_database,
         "settings_change": settings_change_database, "conditions": conditions_database,
         "simple_home": simple_home_database, "invitations": invitations_database,
         "medicines": medicines_database, "preferences": preferences_database, "lab_reports": lab_reports_database,
         "turning_off": turning_off_database, "ladder": ladder_database}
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


class Page:
    """What a browser shows: the status, the page's HTML, and where it ended up."""

    def __init__(self, status, html, path, headers, body=b""):
        self.status, self.html, self.path, self.headers, self.body = status, html, path, headers, body

    @property
    def text(self) -> str:
        return " ".join(html.unescape(re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", self.html, flags=re.S)).split())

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
                 agreed=None, confirmed=None, upgraded=True, **settings):
        """`rules` replaces the coach's own rules (None keeps them).
        `agreed`: every owner has said yes to everything (True, the default without a `db`), or is as the database says.
        `confirmed`: every circle has every module on (True, the default without a `db`), or starts as the server makes it.
        `upgraded`: False starts on a new database even with COACH_TEST_UPGRADED.
        `settings`: more of `Coach`'s own (`place`, `hosting_usd`).
        `db`: an existing database to start on (an older one, to check it is upgraded); default a new one."""
        self.clock = FakeClock(start)
        self.timer = FakeTimer()
        self.model = FakeModel(self.timer)
        self.rules = rules
        self.issues = FakeIssues()
        self.push = FakePush()
        self.web_push = FakeWebPush()
        self.db = db
        self.revision = revision
        self.settings = {"web_push": self.web_push, **settings}
        self.agreed = db is None if agreed is None else agreed
        self.confirmed = db is None if confirmed is None else confirmed
        self.upgraded = upgraded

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
                schema.switch_all_on(db, circle, schema.MODULES)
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
