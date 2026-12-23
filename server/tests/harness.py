"""Runs the real coach server on a free local port against a temporary database."""
import http.client
import json
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coach.github import Issue, IssueError
from coach.model import MealItem, ModelError
from coach.server import Coach, make_http_server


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
        self.during = None  # called once, mid-estimate: what else happens while the model thinks
        self._timer = timer
        # The morning summary: what the model writes, and the facts it was given each time.
        self.summary = "A steady night. Today, a short walk after lunch keeps the day on track."
        self.summary_fail = False
        self.summaries = []

    def estimate_meal(self, photo: bytes, mime: str, caption, revision=None):
        self.seen.append((photo, mime, caption))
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


class FakeFeeds:
    """Stands in for the calendar providers: `feeds[url]` is the ICS text a fetch answers, or an exception it raises.
    `fetched` lists the URLs asked for."""

    def __init__(self):
        self.feeds = {}
        self.fetched = []

    def __call__(self, url: str) -> str:
        self.fetched.append(url)
        answer = self.feeds.get(url, OSError("connection refused"))
        if isinstance(answer, Exception):
            raise answer
        return answer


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


FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


class Server:
    """Context manager: a running server plus helpers to call it like the app does."""

    def __init__(self, start=datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc), rules=None, db=None, revision=None):
        """`rules` replaces the coach's own rules (None keeps them). `feeds` answers the calendar links the user adds.
        `db`: an existing database to start on (an older one, to check it is upgraded); default a new one."""
        self.clock = FakeClock(start)
        self.timer = FakeTimer()
        self.model = FakeModel(self.timer)
        self.rules = rules
        self.feeds = FakeFeeds()
        self.issues = FakeIssues()
        self.db = db
        self.revision = revision

    def __enter__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.coach = Coach(self.db or Path(self._tmp.name) / "coach.db", clock=self.clock, model=self.model,
                           timer=self.timer, rules=self.rules,
                           fetch=self.feeds, issues=self.issues, **({"revision": self.revision} if self.revision else {}))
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

    def pair(self):
        """Pairs like a fresh phone would and returns the app token."""
        code = self.coach.new_pairing_code()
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
