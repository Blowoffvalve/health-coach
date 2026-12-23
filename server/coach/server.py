"""Coach server: one user, SQLite, JSON over HTTP, reachable only over Tailscale.

`Coach` holds the behaviour and is driven by an injectable clock; `make_http_server` puts it on a socket.
"""
import base64
import binascii
import hashlib
import json
import re
import secrets
import sqlite3
import math
import threading
import time
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import parse_qs, unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from coach import calendar, engine, tone, weekly
from coach import glucose as metrics
from coach.github import IssueError
from coach.model import MealItem, ModelClient, ModelError, Revision

PAIRING_CODE_LIFETIME = timedelta(minutes=10)

# Budget: target = the day's burn - deficit, never below the floor. Burn is Fitbit's total calories for the day so
# far plus the rest of the day at the profile's rate; without fresh Fitbit burn, Mifflin-St Jeor x activity factor.
# Deficit, floor and factor are settings (GET/PUT /settings/budget); these are the defaults and the safe bounds.
BUDGET_DEFAULTS = {"deficit": 500, "floor": 1500, "activity_factor": 1.2}
# Fitbit's calories reach Health Connect within ~20 min; burn ending more than this before now is stale.
BURN_STALE_AFTER = timedelta(hours=3)
# Settings outside these are refused: the deficit tops out at 1,000 kcal and the floor at 1,000-3,000 kcal.
# Field -> (reader, low, high).
BUDGET_BOUNDS = {
    "deficit": (lambda p, f, lo, hi: _whole(p[f], f, lo, hi), 0, 1000),
    "floor": (lambda p, f, lo, hi: _whole(p[f], f, lo, hi), 1000, 3000),
    "activity_factor": (lambda p, f, lo, hi: float(_bounded(p, f, lo, hi)), 1.0, 2.0),
}
# Meal estimates should come back within ~15 s; /estimates summarises the latest ESTIMATE_WINDOW calls.
ESTIMATE_TARGET_MS = 15_000
ESTIMATE_WINDOW = 100
# What the user says an estimate got wrong: the longest note, and how many of a meal's (the latest) are kept.
MEAL_NOTE_MAX = 500
MEAL_NOTES_KEPT = 10
# Ids the phone chooses (UUIDs) for meals and weights it may upload more than once.
CLIENT_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
# Bug reports: the user's words, at most BUG_TEXT_MAX characters; the issue's title is their first line, cut at a word
# to at most BUG_TITLE_MAX. Each `app` detail (version, android, device) is a short string. GET /bugs lists BUG_LIST.
BUG_TEXT_MAX = 4000
# The phone's glucose stall alert (POST /notifications/phone): its key and its title and body.
PHONE_KEY_MAX = 120
PHONE_TEXT_MAX = 500
BUG_TITLE_MAX = 70
BUG_APP_FIELDS = ("version", "android", "device")
BUG_APP_MAX = 80
BUG_LIST = 10
BUG_LABELS = ["bug", "needs-triage"]
NO_GITHUB = "no GitHub token on the server yet (server/nas.sh set-github-token)"
# How far ahead of the server's clock a phone's "now" may be when it sets a meal's time.
CLOCK_SKEW = timedelta(minutes=2)
# The missed-meal review is due this long after the first missed-meal prompt: enough prompts to judge them by.
MISSED_MEAL_REVIEW_AFTER = timedelta(days=3)
# "Same again" offers the latest RECENT_MEALS distinct meals from the last RECENT_MEALS_DAYS.
RECENT_MEALS = 6
RECENT_MEALS_DAYS = 30
# Meal windows: the user's usual meal times ("lunch", 12:00-14:00), local to the phone. At most this many, each
# named in 1-MEAL_NAME_MAX characters, within one day and not overlapping.
MEAL_WINDOWS_MAX = 8
MEAL_NAME_MAX = 30
# The longest model-written morning summary taken (before its flags): longer falls back to the template.
SUMMARY_MAX = 600
# The wind-down reminder's check, as the user types it ("Phone on charge in the kitchen").
WIND_DOWN_CHECK_MAX = 120
HHMM = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
# Weights the server takes, in kg (the profile's bounds), and how far back GET /weights reaches.
WEIGHT_KG = (35, 300)
WEIGHTS_DAYS_MAX = 366
# Phone unlocks older than this are deleted as new ones arrive: the engine looks back only engine.LOOKBACK.
UNLOCKS_KEPT = timedelta(days=2)
# Calendars: each poll keeps the busy blocks from CALENDAR_BEHIND ago to CALENDAR_AHEAD from now, replacing the last
# poll's. A calendar whose last good poll is older than CALENDAR_STALE (its feed failing, or the poller stopped) shows as
# stale in /status; its last good blocks are still used.
CALENDAR_BEHIND = timedelta(days=1)
CALENDAR_AHEAD = timedelta(days=8)
CALENDAR_STALE = timedelta(hours=1)
# A calendar's name, as the user types it ("Work"), and its private iCal link: https, or webcal (read over https).
CALENDAR_NAME_MAX = 30
CALENDAR_LINK = re.compile(r"(https|webcal)://[^\s/?#]{1,253}[^\s]{0,1700}", re.IGNORECASE)
# The stream sends a comment this often when there is nothing else, so the phone can tell a dead connection.
STREAM_HEARTBEAT = 30.0

SCHEMA = """
-- `read_only` 1: the code pairs a read-only token (below).
CREATE TABLE IF NOT EXISTS pairing_code (
    code_hash  TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    read_only  INTEGER NOT NULL DEFAULT 0
);
-- Tokens never expire. `read_only` 1: GET requests only, and not the notification stream (it marks messages delivered,
-- taking them from the phone): for looking at the data from the Mac without being able to change it.
CREATE TABLE IF NOT EXISTS app_token (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    read_only  INTEGER NOT NULL DEFAULT 0
);
-- One row per Health Connect record. `key` is the record id, or source|type|start when there is none,
-- so re-uploads replace rather than add. Times are UTC; offsets are the record's own, in seconds.
CREATE TABLE IF NOT EXISTS sample (
    key          TEXT PRIMARY KEY,
    record_id    TEXT,
    type         TEXT NOT NULL,
    source       TEXT NOT NULL,
    start_utc    TEXT NOT NULL,
    end_utc      TEXT,
    start_offset INTEGER,
    end_offset   INTEGER,
    value        REAL NOT NULL,
    received_at  TEXT NOT NULL,
    detail       TEXT
);
CREATE INDEX IF NOT EXISTS sample_type_start ON sample (type, start_utc);
CREATE INDEX IF NOT EXISTS sample_record_id ON sample (record_id);
-- Latest value the phone reported, e.g. phone_zone: the zone "today" follows when a request doesn't name one.
CREATE TABLE IF NOT EXISTS phone_state (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- The user's body measurements, one row: the budget's burn estimate when Fitbit burn is missing or stale, and the rate
-- for the rest of the day when it is not. A logged weight measured after `updated_at`, and newer than any other,
-- replaces `weight_kg` and moves `updated_at` to when it was measured; one measured before the last change doesn't.
CREATE TABLE IF NOT EXISTS profile (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    sex        TEXT NOT NULL,
    age        INTEGER NOT NULL,
    height_cm  REAL NOT NULL,
    weight_kg  REAL NOT NULL,
    updated_at TEXT NOT NULL
);
-- The budget's settings, one row; no row means BUDGET_DEFAULTS. updated_at: when the user last changed them.
CREATE TABLE IF NOT EXISTS budget_setting (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    deficit         INTEGER NOT NULL,
    floor           INTEGER NOT NULL,
    activity_factor REAL NOT NULL,
    updated_at      TEXT NOT NULL
);
-- The user's usual meal windows, one row each, times as local HH:MM. A phone_state row 'meal_windows_set' marks that
-- the user has chosen them, so no rows after that means "no prompts", not "not asked yet".
CREATE TABLE IF NOT EXISTS meal_window (
    name  TEXT PRIMARY KEY,
    start TEXT NOT NULL,
    end   TEXT NOT NULL
);
-- The user's usual sleep, one row, as local HH:MM: bedtime and wake time. The window may cross midnight. No row means
-- not asked yet. `wind_down_check`: the device or routine check the wind-down reminder names, if the user set one.
CREATE TABLE IF NOT EXISTS sleep_setting (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    bedtime TEXT NOT NULL,
    wake    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    wind_down_check TEXT
);
-- One row per logged meal. `eaten_utc` is when it was eaten; `eaten_offset` the phone's UTC offset then, in
-- seconds, so the meal keeps its local time. `items` is a JSON list of {"name", "kcal"}. A deleted meal keeps its
-- row with `deleted_at` set, so an upload retried after the delete can't bring it back. `notes` is a JSON list of what
-- the user said the estimate got wrong, oldest first; null if nothing.
CREATE TABLE IF NOT EXISTS meal (
    id           TEXT PRIMARY KEY,
    eaten_utc    TEXT NOT NULL,
    eaten_offset INTEGER NOT NULL,
    caption      TEXT,
    items        TEXT NOT NULL,
    total_kcal   INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    deleted_at   TEXT,
    notes        TEXT
);
CREATE INDEX IF NOT EXISTS meal_eaten ON meal (eaten_utc);
-- One row per call to the meal-estimate model, failed ones too: how long the user waits on the model.
CREATE TABLE IF NOT EXISTS estimate_call (
    at_utc TEXT NOT NULL,
    ms     INTEGER NOT NULL,
    ok     INTEGER NOT NULL,
    error  TEXT
);
CREATE INDEX IF NOT EXISTS estimate_call_at ON estimate_call (at_utc);
-- One row per notification sent to the phone, in the order sent: `id` is the stream's event id. `key` is the engine's
-- name for it (null for test messages), unique so a prompt goes out once. `local_date` is the phone's day when it was
-- sent, for the daily cap. Past `expires_utc` it is no longer delivered. `delivered_utc`: when the phone confirmed it.
CREATE TABLE IF NOT EXISTS notification (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL,
    key           TEXT UNIQUE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    screen        TEXT NOT NULL,
    created_utc   TEXT NOT NULL,
    local_date    TEXT NOT NULL,
    expires_utc   TEXT NOT NULL,
    delivered_utc TEXT
);
-- One row per weight the user typed in. `measured_utc` is when they weighed; `measured_offset` the phone's UTC offset
-- then, in seconds. `id` is the phone's, so a retried upload doesn't add the weight twice.
CREATE TABLE IF NOT EXISTS weight (
    id              TEXT PRIMARY KEY,
    measured_utc    TEXT NOT NULL,
    measured_offset INTEGER NOT NULL,
    weight_kg       REAL NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS weight_measured ON weight (measured_utc);
-- When the phone's screen was unlocked: a sign the user is up when nothing else says so (the Fitbit charging overnight,
-- the phone on the nightstand). Kept for UNLOCKS_KEPT.
CREATE TABLE IF NOT EXISTS phone_unlock (
    at_utc TEXT PRIMARY KEY
);
-- The calendars the user added in the app: a name ("Work") and its private iCal link. The link is a secret: it is
-- read from here to poll, and never logged or answered.
CREATE TABLE IF NOT EXISTS calendar_feed (
    name      TEXT PRIMARY KEY COLLATE NOCASE,
    url       TEXT NOT NULL,
    added_utc TEXT NOT NULL
);
-- When the user is busy, from each calendar (`calendar` is its name): no titles, attendees or locations. Each good
-- poll replaces the calendar's rows.
CREATE TABLE IF NOT EXISTS calendar_block (
    calendar  TEXT NOT NULL COLLATE NOCASE,
    start_utc TEXT NOT NULL,
    end_utc   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS calendar_block_end ON calendar_block (end_utc);
-- Each calendar's latest poll (`attempt_utc`), its latest good one (`ok_utc`) and, if the latest failed, why.
CREATE TABLE IF NOT EXISTS calendar_poll (
    calendar    TEXT PRIMARY KEY COLLATE NOCASE,
    attempt_utc TEXT NOT NULL,
    ok_utc      TEXT,
    error       TEXT
);
-- Rises in glucose the user answered "I didn't eat" for, by when the rise started: the coach asks about them no more.
CREATE TABLE IF NOT EXISTS rise_declined (
    start_utc   TEXT PRIMARY KEY,
    answered_at TEXT NOT NULL
);
-- What the user has to do later, so they never have to remember it: due from `due_utc`, listed on Home and notified
-- once, until `done_utc`. The server schedules each from the data (`_schedule_reminders`); `id` names the reminder.
CREATE TABLE IF NOT EXISTS reminder (
    id       TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    body     TEXT NOT NULL,
    due_utc  TEXT NOT NULL,
    done_utc TEXT
);
-- The budget's burn correction, one row per weekly report that set it (`week`: the report's day, from which it
-- applies): kcal/day added to the burn estimate so the target follows the real weight trend (`coach/weekly.py`).
-- `detail`: the numbers it came from, JSON. A day's budget uses the latest correction on or before that day.
CREATE TABLE IF NOT EXISTS recalibration (
    week       TEXT PRIMARY KEY,
    correction INTEGER NOT NULL,
    at_utc     TEXT NOT NULL,
    detail     TEXT NOT NULL
);
-- Bug reports from the app, filed as GitHub issues (`coach/github.py`). Kept here first, so a report GitHub refuses
-- is filed later (`file_bugs`); `issue_number`/`issue_url` once filed, `error` why the latest try failed.
CREATE TABLE IF NOT EXISTS bug_report (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    created_utc  TEXT NOT NULL,
    issue_number INTEGER,
    issue_url    TEXT,
    error        TEXT
);
-- Proposals the engine kept back while the user slept: `held` 1 for a summary waiting for wake (deleted once sent),
-- 0 for a prompt dropped for good. Its key then counts as used, so the prompt can't go out late.
CREATE TABLE IF NOT EXISTS quiet (
    key    TEXT PRIMARY KEY,
    kind   TEXT NOT NULL,
    title  TEXT NOT NULL,
    body   TEXT NOT NULL,
    screen TEXT NOT NULL,
    at_utc TEXT NOT NULL,
    held   INTEGER NOT NULL
);
"""

# Each type's payload fields become one `value` (plus optional JSON `detail`); see TYPES below.


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Coach:
    def __init__(self, db_path: Path, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 model: ModelClient | None = None, timer: Callable[[], float] = time.monotonic,
                 rules=None, heartbeat: float = STREAM_HEARTBEAT, fetch: Callable[[str], str] = calendar.fetch,
                 issues=None, revision: str = "unknown"):
        self.clock = clock
        # The commit this code was deployed from (the REVISION file deploys write); "unknown" without one.
        self.revision = revision
        # Files bug reports as GitHub issues (coach.github.GitHub); None until the NAS has a token.
        self.issues = issues
        # One filing at a time, so a report sent from the app while the retry runs isn't filed twice.
        self._filing = threading.Lock()
        # Reads a calendar feed's text from its URL; tests swap in canned feeds.
        self.fetch = fetch
        self.model = model
        self.timer = timer
        # The coach's rules; tests swap in their own.
        self.rules = list(engine.RULES if rules is None else rules)
        self.heartbeat = heartbeat
        self._lock = threading.Lock()
        # Notified whenever a notification is stored, so open streams send it at once.
        self._new = threading.Condition()
        # One engine run at a time: the scheduler and an upload could otherwise both send the same prompt.
        self._ticking = threading.Lock()
        self._tone_logged = set()
        # Model-written text by message key (None: the model failed, use the template), so a message held back by the
        # cap doesn't ask the model again every tick.
        self._written = {}
        self._closed = False
        self._db = sqlite3.connect(db_path, check_same_thread=False, timeout=10)
        # WAL lets `python -m coach pair-code` write while the server is running.
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        # Databases from before the other health types (steps only) lack `detail`.
        if "detail" not in [r[1] for r in self._db.execute("PRAGMA table_info(sample)")]:
            self._db.execute("ALTER TABLE sample ADD COLUMN detail TEXT")
        # Databases from before meal corrections lack `deleted_at`.
        if "deleted_at" not in [r[1] for r in self._db.execute("PRAGMA table_info(meal)")]:
            self._db.execute("ALTER TABLE meal ADD COLUMN deleted_at TEXT")
        # Databases from before re-estimates lack `notes`.
        if "notes" not in [r[1] for r in self._db.execute("PRAGMA table_info(meal)")]:
            self._db.execute("ALTER TABLE meal ADD COLUMN notes TEXT")
        # Databases from before the wind-down reminder lack its check.
        if "wind_down_check" not in [r[1] for r in self._db.execute("PRAGMA table_info(sleep_setting)")]:
            self._db.execute("ALTER TABLE sleep_setting ADD COLUMN wind_down_check TEXT")
        # Databases from before read-only tokens lack `read_only`: every token and code then was a full one.
        for table in ("pairing_code", "app_token"):
            if "read_only" not in [r[1] for r in self._db.execute(f"PRAGMA table_info({table})")]:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN read_only INTEGER NOT NULL DEFAULT 0")

    def close(self) -> None:
        with self._new:
            self._closed = True
            self._new.notify_all()
        with self._lock:
            self._db.close()

    # Operator side (run on the NAS) -------------------------------------------------

    def new_pairing_code(self, read_only: bool = False) -> str:
        """A one-time code for the app's pairing screen, valid for PAIRING_CODE_LIFETIME. `read_only`: it pairs a
        token that can only read (see app_token)."""
        code = f"{secrets.randbelow(10**8):08d}"
        expires = self.clock() + PAIRING_CODE_LIFETIME
        with self._lock, self._db:
            self._db.execute("INSERT INTO pairing_code VALUES (?, ?, ?)",
                             (_hash(code), expires.isoformat(), int(read_only)))
        return code

    def send_test(self) -> dict:
        """A test notification, to check that messages reach the phone. Outside the engine and its daily cap."""
        return self._send(self._tone_checked(engine.Candidate("test", None, "Test from the coach",
                                           "Notifications reach this phone. Nothing to do.", "home")))

    # Bug reports ----------------------------------------------------------------------

    def file_bugs(self) -> None:
        """Files every report not yet filed, oldest first. The poller calls this; a new report is tried at once."""
        with self._lock:
            waiting = [r[0] for r in self._db.execute(
                "SELECT id FROM bug_report WHERE issue_number IS NULL ORDER BY created_utc, id")]
        for bug_id in waiting:
            self._file_bug(bug_id)

    def _file_bug(self, bug_id: str) -> None:
        with self._filing:
            with self._lock:
                row = self._db.execute("SELECT title, body FROM bug_report WHERE id = ? AND issue_number IS NULL",
                                       (bug_id,)).fetchone()
            if row is None:
                return
            number, url, error = None, None, None
            if self.issues is None:
                error = NO_GITHUB
            else:
                try:
                    issue = self.issues.create_issue(row[0], row[1], list(BUG_LABELS))
                    number, url = issue.number, issue.url
                except IssueError as e:
                    error = str(e)[:300]
                    print(f"bug report not filed: {error}", flush=True)
            with self._lock, self._db:
                self._db.execute("UPDATE bug_report SET issue_number = ?, issue_url = ?, error = ? WHERE id = ?",
                                 (number, url, error, bug_id))

    def _add_bug(self, payload: dict) -> dict:
        """Stores a bug report from the app and tries to file it as an issue. With an `id` a retry answers the stored
        report and files nothing more."""
        bug_id = payload.get("id", None)
        if bug_id is not None and not (isinstance(bug_id, str) and CLIENT_ID.fullmatch(bug_id)):
            raise ApiError(400, "id must be 1-64 letters, digits or dashes")
        text = payload.get("text")
        text = text.strip() if isinstance(text, str) else ""
        if not text:
            raise ApiError(400, "say what went wrong")
        if len(text) > BUG_TEXT_MAX:
            raise ApiError(400, f"at most {BUG_TEXT_MAX:,} characters")
        app = payload.get("app") or {}
        if not isinstance(app, dict) or not all(
                isinstance(app.get(f, ""), str) and len(app.get(f, "")) <= BUG_APP_MAX for f in BUG_APP_FIELDS):
            raise ApiError(400, f"app must be {{version, android, device}}, each at most {BUG_APP_MAX} characters")
        if bug_id is not None and (stored := self._bug(bug_id)):
            return {"bug": stored}
        bug_id = bug_id or secrets.token_hex(8)
        now = self.clock()
        details = ", ".join(f"{label}{app[f].strip()}" for f, label in
                            (("version", "version "), ("android", "Android "), ("device", ""))
                            if app.get(f, "").strip())
        body = (f"{text}\n\n---\nFiled from the coach app{f' ({details})' if details else ''}"
                f" on {now.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC.")
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO bug_report (id, title, body, created_utc) VALUES (?, ?, ?, ?)",
                             (bug_id, _bug_title(text), body, _utc_text(now)))
        self._file_bug(bug_id)
        return {"bug": self._bug(bug_id)}

    def _bug(self, bug_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT id, title, created_utc, issue_number, issue_url, error FROM bug_report"
                                   " WHERE id = ?", (bug_id,)).fetchone()
        return _bug_answer(row) if row else None

    def _bugs(self) -> dict:
        with self._lock:
            rows = self._db.execute("SELECT id, title, created_utc, issue_number, issue_url, error FROM bug_report"
                                    " ORDER BY created_utc DESC, rowid DESC LIMIT ?", (BUG_LIST,)).fetchall()
        return {"bugs": [_bug_answer(r) for r in rows]}

    # Calendars ----------------------------------------------------------------------

    def poll_calendars(self) -> None:
        """Reads every calendar the user added and replaces its stored busy blocks. A feed that fails keeps its last
        good blocks; the failure is recorded for /status."""
        with self._lock:
            feeds = self._db.execute("SELECT name, url FROM calendar_feed ORDER BY rowid").fetchall()
        for name, url in feeds:
            try:
                busy = self._read_feed(url)
            except Exception as e:
                # The reason without the URL (it's the calendar's secret).
                error = calendar.describe(e)
                print(f"calendar {name}: poll failed: {error}", flush=True)
                with self._lock, self._db:
                    self._db.execute("INSERT INTO calendar_poll VALUES (?, ?, NULL, ?) ON CONFLICT (calendar) DO"
                                     " UPDATE SET attempt_utc = excluded.attempt_utc, error = excluded.error",
                                     (name, _utc_text(self.clock()), error))
                continue
            with self._lock, self._db:
                # Unless the user removed or replaced it while it was being read.
                if self._db.execute("SELECT 1 FROM calendar_feed WHERE name = ? AND url = ?", (name, url)).fetchone():
                    self._store_busy(name, busy)

    def _read_feed(self, url: str) -> list[tuple[datetime, datetime]]:
        """A feed's busy blocks for the stored window: from CALENDAR_BEHIND ago to CALENDAR_AHEAD from now."""
        now = self.clock()
        return calendar.busy_blocks(self.fetch(url), now - CALENDAR_BEHIND, now + CALENDAR_AHEAD,
                                    _zone(self._phone_zone()))

    def _store_busy(self, name: str, busy: list[tuple[datetime, datetime]]) -> None:
        """Replaces a calendar's busy blocks with a good poll's. Call holding the lock, in a transaction."""
        now = _utc_text(self.clock())
        self._db.execute("DELETE FROM calendar_block WHERE calendar = ?", (name,))
        self._db.executemany("INSERT INTO calendar_block VALUES (?, ?, ?)",
                             [(name, _utc_text(a), _utc_text(b)) for a, b in busy])
        self._db.execute("INSERT OR REPLACE INTO calendar_poll VALUES (?, ?, ?, NULL)", (name, now, now))

    def _add_calendar(self, payload: dict) -> dict:
        """Adds a calendar from its private iCal link, or replaces the link of the one with that name. The feed is
        read first: a link that isn't a readable calendar is refused, with the reason, and nothing changes."""
        name, url = payload.get("name"), payload.get("url")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= CALENDAR_NAME_MAX:
            raise ApiError(400, f"name must be 1-{CALENDAR_NAME_MAX} characters")
        if not isinstance(url, str) or not CALENDAR_LINK.fullmatch(url.strip()):
            raise ApiError(400, "url must be the calendar's https:// (or webcal://) iCal link")
        name, url = name.strip(), "https://" + url.strip().split("://", 1)[1]
        try:
            busy = self._read_feed(url)
        except Exception as e:
            raise ApiError(400, f"couldn't read that link as a calendar: {calendar.describe(e)}")
        with self._lock, self._db:
            self._forget_calendar(name)
            self._db.execute("INSERT INTO calendar_feed VALUES (?, ?, ?)", (name, url, _utc_text(self.clock())))
            self._store_busy(name, busy)
            self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('calendars_asked', '1')")
        return {"calendar": next(c for c in self._calendars() if c["calendar"] == name)}

    def _remove_calendars(self, name: str | None) -> dict:
        """Removes the named calendar (404 if there is none), or with no name every calendar: "I have none", which
        answers onboarding's question too."""
        with self._lock, self._db:
            if name is None:
                self._db.execute("DELETE FROM calendar_feed")
                self._db.execute("DELETE FROM calendar_block")
                self._db.execute("DELETE FROM calendar_poll")
                self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('calendars_asked', '1')")
            elif not self._forget_calendar(name):
                raise ApiError(404, "no calendar by that name")
        return {"calendars": self._calendars()}

    def _forget_calendar(self, name: str) -> bool:
        """Deletes a calendar's link, busy blocks and poll record (names ignore case). Call holding the lock, in a
        transaction. Whether there was one."""
        found = self._db.execute("DELETE FROM calendar_feed WHERE name = ?", (name,)).rowcount
        self._db.execute("DELETE FROM calendar_block WHERE calendar = ?", (name,))
        self._db.execute("DELETE FROM calendar_poll WHERE calendar = ?", (name,))
        return bool(found)

    def _calendars(self) -> list[dict] | None:
        """Each calendar's name and polling, oldest added first, never its link. None if onboarding hasn't asked."""
        now = self.clock()
        with self._lock:
            rows = self._db.execute("SELECT f.name, p.attempt_utc, p.ok_utc, p.error FROM calendar_feed f"
                                    " LEFT JOIN calendar_poll p ON p.calendar = f.name ORDER BY f.rowid").fetchall()
            asked = self._db.execute("SELECT 1 FROM phone_state WHERE name = 'calendars_asked'").fetchone()
        if not rows and not asked:
            return None
        return [{"calendar": name, "last_poll": attempt, "last_ok": ok, "error": error,
                 "stale": ok is None or error is not None or datetime.fromisoformat(ok) < now - CALENDAR_STALE}
                for name, attempt, ok, error in rows]

    def _busy(self, start: datetime, end: datetime) -> tuple[engine.Busy, ...] | None:
        """Busy blocks from every calendar overlapping [start, end), merged where they overlap or touch. None when no
        calendar has been read yet: then nothing is known about the user's day."""
        with self._lock:
            known = self._db.execute("SELECT 1 FROM calendar_poll WHERE ok_utc IS NOT NULL").fetchone()
            rows = self._db.execute("SELECT start_utc, end_utc FROM calendar_block WHERE end_utc > ? AND start_utc < ?"
                                    " ORDER BY start_utc", (_utc_text(start), _utc_text(end))).fetchall()
        if known is None:
            return None
        return engine.merge_busy(engine.Busy(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in rows)

    def _calendar(self, query: dict) -> dict:
        """One day's busy blocks (`date`, default today, in `zone`), local to the zone."""
        zone = _zone(query.get("zone") or self._phone_zone())
        day, start, end = self._day(zone, _query_date(query))
        busy = self._busy(start, end)
        return {"date": day.isoformat(), "busy": None if busy is None else [
            {"start": b.start.astimezone(zone).isoformat(), "end": b.end.astimezone(zone).isoformat()} for b in busy]}

    # Notifications ------------------------------------------------------------------

    def tick(self) -> list[dict]:
        """Runs the coach engine once and sends what it decides; answers what was sent. The scheduler calls this
        every minute, and every upload of samples does too."""
        with self._ticking:
            self._schedule_reminders()
            zone = _zone(self._phone_zone())
            now = self.clock().astimezone(zone)
            today = now.date()
            with self._lock:
                rows = self._db.execute(
                    "SELECT kind, key, local_date, created_utc FROM notification WHERE local_date >= ? ORDER BY id",
                    ((today - timedelta(days=1)).isoformat(),),
                ).fetchall()
                quiet = self._db.execute("SELECT key, kind, title, body, screen, at_utc, held FROM quiet"
                                         " WHERE at_utc >= ?", (_utc_text(now - timedelta(days=2)),)).fetchall()
            # A held summary past its lifetime is no longer worth sending; its key still counts as used.
            held = tuple(engine.Candidate(kind, key, title, body, screen)
                         for key, kind, title, body, screen, at, is_held in quiet
                         if is_held and datetime.fromisoformat(at) + engine.LIFETIME[kind] > now)
            sleep = self._sleep_settings()
            sent_keys = frozenset([key for _, key, _, _ in rows if key is not None] + [q[0] for q in quiet])
            state = engine.State(
                now=now,
                sent_today=tuple(kind for kind, _, day, _ in rows if day == today.isoformat()),
                sent_keys=sent_keys,
                held=held,
                meal_windows=self._current_meal_windows()[1] or (),
                meals_today=self._meals_eaten(zone),
                sleep_window=_sleep_window(sleep),
                wind_down_check=sleep["wind_down_check"],
                morning=None if f"summary:{today}" in sent_keys else self._morning(now, zone),
                week=self._week(now, zone) if today.weekday() == weekly.WEEKLY_DAY
                and f"weekly:{today}" not in sent_keys else None,
                sleep_sessions=self._recent_sleep(now),
                recent_steps=self._recent_steps(now),
                weighed_lately=self._weighed_lately(zone),
                unlocks=self._recent_unlocks(now),
                busy=self._busy(now - timedelta(days=1), now + timedelta(days=1)),
                no_calendars=self._calendars() == [],
                recent_meals=self._recent_meals(now),
                walks_sent=tuple(datetime.fromisoformat(at) for kind, _, _, at in rows if kind == "walk"),
                **self._rise_state(now),
                reminders_due=tuple(engine.Reminder(r["id"], r["title"], r["body"]) for r in self._due_reminders(zone)),
            )
            decision = engine.decide(state, self.rules, self._write)
            self._keep_quiet(decision.hold, held=True)
            self._keep_quiet(decision.drop, held=False)
            return [n for c in decision.send if (n := self._send(c))]

    def _morning(self, now: datetime, zone: ZoneInfo) -> engine.Morning:
        """The morning summary's inputs (see engine.Morning): yesterday's budget, steps and meals in `zone`, glucose
        from FASTING_LOOKBACK ago and the sleep ending since NIGHT_FROM yesterday."""
        _, start, end = self._day(zone, now.date() - timedelta(days=1))
        budget = self._budget(start, end)
        night_from = datetime.combine(start.date(), engine.NIGHT_FROM, zone)
        with self._lock:
            steps = self._db.execute("SELECT SUM(value) FROM sample WHERE type = 'steps' AND start_utc >= ?"
                                     " AND start_utc < ? GROUP BY source", (_utc_text(start), _utc_text(end))).fetchall()
            meals = self._db.execute("SELECT eaten_utc FROM meal WHERE eaten_utc >= ? AND eaten_utc < ?"
                                     " AND deleted_at IS NULL", (_utc_text(start), _utc_text(end))).fetchall()
            glucose = self._db.execute("SELECT start_utc, value, source FROM sample WHERE type = 'blood_glucose'"
                                       " AND start_utc >= ? AND start_utc <= ?",
                                       (_utc_text(now - engine.FASTING_LOOKBACK), _utc_text(now))).fetchall()
            sleep = self._db.execute("SELECT start_utc, end_utc FROM sample WHERE type = 'sleep' AND end_utc > ?"
                                     " AND start_utc <= ?", (_utc_text(night_from), _utc_text(now))).fetchall()
        return engine.Morning(
            eaten_kcal=budget["eaten"], target_kcal=budget["target"],
            steps=max((int(total) for (total,) in steps), default=0),
            meals=tuple(datetime.fromisoformat(t) for (t,) in meals),
            glucose=tuple(engine.GlucoseReading(datetime.fromisoformat(t), v, src) for t, v, src in glucose),
            sleep=tuple(engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in sleep),
        )

    def _week(self, now: datetime, zone: ZoneInfo) -> weekly.Week:
        """The weekly report's inputs (see weekly.Week): the RECAL_LOOKBACK days before today in `zone`."""
        today = now.date()
        _, start, _ = self._day(zone, today - weekly.RECAL_LOOKBACK)
        _, end, _ = self._day(zone, today)
        days = []
        for n in range(weekly.RECAL_LOOKBACK.days, 0, -1):
            day, a, b = self._day(zone, today - timedelta(days=n))
            budget = self._budget(a, b)
            with self._lock:
                walked = self._db.execute("SELECT SUM(value) FROM sample WHERE type = 'steps' AND start_utc >= ?"
                                          " AND start_utc < ? GROUP BY source", (_utc_text(a), _utc_text(b))).fetchall()
                logged = self._db.execute("SELECT 1 FROM meal WHERE eaten_utc >= ? AND eaten_utc < ?"
                                          " AND deleted_at IS NULL", (_utc_text(a), _utc_text(b))).fetchone()
            days.append(weekly.Day(day, budget["eaten"], logged is not None, budget["target"], self._raw_burn(a, b)[0],
                                   max((int(t) for (t,) in walked), default=None)))
        span = (_utc_text(start), _utc_text(end))
        with self._lock:
            weights = self._db.execute("SELECT measured_utc, weight_kg FROM weight WHERE measured_utc >= ?"
                                       " AND measured_utc < ? ORDER BY measured_utc", span).fetchall()
            sleep = self._db.execute("SELECT start_utc, end_utc FROM sample WHERE type = 'sleep' AND start_utc >= ?"
                                     " AND start_utc < ?", (_utc_text(start - timedelta(days=1)), span[1])).fetchall()
            glucose = self._db.execute("SELECT start_utc, value, source FROM sample WHERE type = 'blood_glucose'"
                                       " AND start_utc >= ? AND start_utc < ?", span).fetchall()
            meals = self._db.execute("SELECT eaten_utc FROM meal WHERE eaten_utc >= ? AND eaten_utc < ?"
                                     " AND deleted_at IS NULL", span).fetchall()
        local = lambda t: datetime.fromisoformat(t).astimezone(zone)
        readings = engine.one_source([engine.GlucoseReading(datetime.fromisoformat(t), v, src)
                                      for t, v, src in glucose])
        settings = self._budget_settings()
        return weekly.Week(
            today=today, days=tuple(days),
            weights=tuple((local(t), kg) for t, kg in weights),
            sleep=tuple((local(a), local(b)) for a, b in sleep),
            glucose=tuple(metrics.Reading(r.at.astimezone(zone), r.mg_dl) for r in readings),
            meals=tuple(local(t) for (t,) in meals),
            deficit=settings["deficit"], floor=settings["floor"],
            correction=self._correction(today - timedelta(days=1)),
        )

    def _correction(self, day: date) -> int:
        """The burn correction in force on `day`: the latest set on or before it (0 before any)."""
        with self._lock:
            row = self._db.execute("SELECT correction FROM recalibration WHERE week <= ? ORDER BY week DESC LIMIT 1",
                                   (day.isoformat(),)).fetchone()
        return row[0] if row else 0

    def _recalibrated(self, c: engine.Candidate) -> None:
        """Stores the burn correction a weekly report states, once per report: from its day on, budgets use it."""
        r = c.facts["recalibration"]
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO recalibration VALUES (?, ?, ?, ?)",
                             (c.key.removeprefix("weekly:"), r["correction"], _utc_text(self.clock()),
                              json.dumps(r)))

    def _rise_state(self, now: datetime) -> dict:
        """What the engine needs to find missed meals: glucose readings, meals, declined rises and sleep, as far back as
        rises are looked for (and a rise's baseline, and a meal before it, further still)."""
        since = now - engine.RISE_LOOKBACK
        with self._lock:
            glucose = self._db.execute("SELECT start_utc, value, source FROM sample WHERE type = 'blood_glucose'"
                                       " AND start_utc >= ? AND start_utc <= ?",
                                       (_utc_text(since - engine.RISE_WITHIN), _utc_text(now))).fetchall()
            meals = self._db.execute("SELECT eaten_utc FROM meal WHERE eaten_utc >= ? AND deleted_at IS NULL",
                                     (_utc_text(since - engine.MEAL_BEFORE_RISE),)).fetchall()
            declined = self._db.execute("SELECT start_utc FROM rise_declined WHERE start_utc >= ?",
                                        (_utc_text(since - engine.SAME_RISE),)).fetchall()
            sleep = self._db.execute("SELECT start_utc, end_utc FROM sample WHERE type = 'sleep' AND end_utc > ?"
                                     " AND start_utc <= ?", (_utc_text(since), _utc_text(now))).fetchall()
        return {
            "glucose": tuple(engine.GlucoseReading(datetime.fromisoformat(t), v, src) for t, v, src in glucose),
            "meals_lately": tuple(datetime.fromisoformat(t) for (t,) in meals),
            "rises_declined": tuple(datetime.fromisoformat(t) for (t,) in declined),
            "sleep_lately": tuple(engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b))
                                  for a, b in sleep),
        }

    def _schedule_reminders(self) -> None:
        """Adds the reminders the data now calls for. So far one: review the missed-meal prompts against a Lingo export,
        MISSED_MEAL_REVIEW_AFTER the first prompt."""
        with self._lock, self._db:
            first = self._db.execute("SELECT MIN(created_utc) FROM notification WHERE kind = 'missed_meal'").fetchone()[0]
            if first is None:
                return
            due = datetime.fromisoformat(first) + MISSED_MEAL_REVIEW_AFTER
            self._db.execute(
                "INSERT OR IGNORE INTO reminder (id, title, body, due_utc) VALUES (?, ?, ?, ?)",
                ("missed-meal-review", "Check missed-meal detection",
                 "Three days of missed-meal prompts so far. Export your glucose as a CSV from the Lingo app, put it in "
                 "data/raw/cgm on the Mac, and ask Claude to review how well the prompts matched your meals.",
                 _utc_text(due)))

    def _due_reminders(self, zone: ZoneInfo) -> list[dict]:
        """The reminders due now and not done, oldest due first; `due` local to `zone`."""
        with self._lock:
            rows = self._db.execute("SELECT id, title, body, due_utc FROM reminder WHERE done_utc IS NULL AND due_utc <= ?"
                                    " ORDER BY due_utc, id", (_utc_text(self.clock()),)).fetchall()
        return [{"id": i, "title": t, "body": b, "due": datetime.fromisoformat(d).astimezone(zone).isoformat()}
                for i, t, b, d in rows]

    def _reminder_done(self, reminder_id: str) -> dict:
        with self._lock, self._db:
            found = self._db.execute("UPDATE reminder SET done_utc = COALESCE(done_utc, ?) WHERE id = ?",
                                     (_utc_text(self.clock()), reminder_id)).rowcount
        if not found:
            raise ApiError(404, "no such reminder")
        return {"done": reminder_id}

    def _rises(self, query: dict) -> dict:
        """The rises in glucose still waiting for an answer, newest first, local to `zone`: what the missed-meal
        screen asks about."""
        zone = _zone(query.get("zone") or self._phone_zone())
        now = self.clock().astimezone(zone)
        state = engine.State(now=now, sent_today=(), sent_keys=frozenset(), **self._rise_state(now))
        return {"rises": [{"start": r.start.astimezone(zone).isoformat(), "baseline_mg_dl": r.baseline,
                           "peak_mg_dl": r.peak} for r in engine.open_rises(state)]}

    def _decline_rise(self, payload: dict) -> dict:
        """"I didn't eat" for the rise that started at `start`: it, and any rise seen starting near it, is answered."""
        if not payload.get("start"):
            raise ApiError(400, "start is required")
        start = _time(payload["start"], "start")
        if start > self.clock() + CLOCK_SKEW:
            raise ApiError(400, "a rise can't start in the future")
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO rise_declined VALUES (?, ?)",
                             (_utc_text(start), _utc_text(self.clock())))
        return {"declined": start.astimezone(timezone.utc).isoformat()}

    def _keep_quiet(self, candidates: list[engine.Candidate], held: bool) -> None:
        """Records proposals kept back while the user sleeps: held for wake, or dropped."""
        at = _utc_text(self.clock())
        with self._lock, self._db:
            self._db.executemany("INSERT OR IGNORE INTO quiet VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 [(c.key, c.kind, c.title, c.body, c.screen, at, int(held)) for c in candidates])

    def _meals_eaten(self, zone: ZoneInfo) -> tuple[datetime, ...]:
        """When today's meals (in `zone`) were eaten, each on the clock where it was eaten: lunch at 12:30 in New York
        stays lunch after the phone moves to Chicago."""
        _, start, end = self._day(zone)
        with self._lock:
            rows = self._db.execute("SELECT eaten_utc, eaten_offset FROM meal WHERE eaten_utc >= ? AND eaten_utc < ?"
                                    " AND deleted_at IS NULL", (_utc_text(start), _utc_text(end))).fetchall()
        return tuple(_eaten_local(t, o) for t, o in rows)

    def _recent_meals(self, now: datetime) -> tuple[engine.RecentMeal, ...]:
        """The meals eaten within WALK_WITHIN of now: the ones a walk can follow."""
        with self._lock:
            rows = self._db.execute("SELECT id, eaten_utc FROM meal WHERE eaten_utc > ? AND eaten_utc <= ?"
                                    " AND deleted_at IS NULL",
                                    (_utc_text(now - engine.WALK_WITHIN), _utc_text(now))).fetchall()
        return tuple(engine.RecentMeal(i, datetime.fromisoformat(t)) for i, t in rows)

    def _recent_unlocks(self, now: datetime) -> tuple[datetime, ...]:
        with self._lock:
            rows = self._db.execute("SELECT at_utc FROM phone_unlock WHERE at_utc > ? AND at_utc <= ?",
                                    (_utc_text(now - engine.LOOKBACK), _utc_text(now))).fetchall()
        return tuple(datetime.fromisoformat(a) for (a,) in rows)

    def _add_unlock(self, payload: dict) -> dict:
        """Records that the phone was unlocked at `time`, then runs the engine: an unlock can be the sign of waking."""
        if not payload.get("time"):
            raise ApiError(400, "time is required")
        at = _time(payload["time"], "time")
        now = self.clock()
        if not now - UNLOCKS_KEPT <= at <= now + CLOCK_SKEW:
            raise ApiError(400, "an unlock's time must be in the last two days, not the future")
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO phone_unlock VALUES (?)", (_utc_text(at),))
            self._db.execute("DELETE FROM phone_unlock WHERE at_utc < ?", (_utc_text(now - UNLOCKS_KEPT),))
        try:
            self.tick()
        except Exception as e:
            # Recorded; a broken rule mustn't fail the report.
            print(f"engine tick failed: {e!r}", flush=True)
        return {"unlocked": _utc_text(at)}

    def _weighed_lately(self, zone: ZoneInfo) -> bool:
        """Whether a weight measured today or in the WEIGH_IN_EVERY - 1 days before (phone's zone) is logged."""
        today, _, end = self._day(zone)
        _, start, _ = self._day(zone, today - timedelta(days=engine.WEIGH_IN_EVERY - 1))
        with self._lock:
            return self._db.execute("SELECT 1 FROM weight WHERE measured_utc >= ? AND measured_utc < ?",
                                    (_utc_text(start), _utc_text(end))).fetchone() is not None

    def _recent_sleep(self, now: datetime) -> tuple[engine.SleepSession, ...]:
        """Sleep sessions running now or ended within LOOKBACK: the ones that can still mean the user is asleep, or
        that they woke this morning."""
        with self._lock:
            rows = self._db.execute("SELECT start_utc, end_utc FROM sample WHERE type = 'sleep' AND start_utc <= ?"
                                    " AND end_utc > ?",
                                    (_utc_text(now), _utc_text(now - engine.LOOKBACK))).fetchall()
        return tuple(engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in rows)

    def _recent_steps(self, now: datetime) -> tuple[engine.StepRecord, ...]:
        """Step records ending within LOOKBACK: what tells the engine the user is up."""
        with self._lock:
            rows = self._db.execute("SELECT start_utc, end_utc, value, source FROM sample WHERE type = 'steps'"
                                    " AND end_utc > ?", (_utc_text(now - engine.LOOKBACK),)).fetchall()
        return tuple(engine.StepRecord(datetime.fromisoformat(a), datetime.fromisoformat(b), v, src)
                     for a, b, v, src in rows)

    def _write(self, c: engine.Candidate) -> engine.Candidate | None:
        """The message as it goes out. A weekly report is templated; once it passes the tone check, the burn correction
        it states is stored (`_recalibrated`). One with `facts` (the morning summary) is written by the model, once per
        key, with its clinician flags added after whatever the model wrote so they can't be left out; its templated text is
        the fallback when the model fails or its text fails the tone check. Then the tone check."""
        if c.kind == "weekly":
            checked = self._tone_checked(c)
            if checked is not None:
                self._recalibrated(c)
            return checked
        if c.facts is None:
            return self._tone_checked(c)
        if c.key not in self._written:
            # One summary a day: yesterday's text is no longer needed.
            self._written = {c.key: self._model_summary({k: v for k, v in c.facts.items() if k != "flags"})}
        text = self._written[c.key]
        if text is None:
            return self._tone_checked(c)
        body = " ".join([text] + c.facts["flags"])
        return self._tone_checked(engine.Candidate(c.kind, c.key, c.title, body, c.screen, (c.title, c.body)))

    def _model_summary(self, facts: dict) -> str | None:
        """The model's summary from `facts` (without the flags: they go after its text), or None without a model, when it fails, or when it runs past SUMMARY_MAX.
        Only the outcome is logged, never the text."""
        if self.model is None:
            return None
        try:
            text = (self.model.write_summary(facts) or "").strip()
        except ModelError as e:
            print(f"summary: the model failed: {e}", flush=True)
            return None
        if not text or len(text) > SUMMARY_MAX:
            print(f"summary: the model's text was {'empty' if not text else 'too long'}", flush=True)
            return None
        return text

    def _tone_checked(self, c: engine.Candidate) -> engine.Candidate | None:
        """The message as it may go out: through the tone check, falling back to its template if model-written text
        fails. None if nothing passes."""
        for n, (title, body) in enumerate([(c.title, c.body)] + ([c.fallback] if c.fallback else [])):
            title, body = tone.clean(title), tone.clean(body)
            if title is not None and body is not None:
                return engine.Candidate(c.kind, c.key, title, body, c.screen)
            # Once per message (rules propose it every tick), and the kind only: no message text in the log.
            if (c.key, n) not in self._tone_logged:
                self._tone_logged.add((c.key, n))
                print(f"notification {c.kind}: {'template' if n else 'text'} failed the tone check", flush=True)
        return None

    def _send(self, c: engine.Candidate) -> dict | None:
        """Stores a notification for the phone and wakes the open streams. None if its key was sent before. Only
        messages that passed the tone check (`_tone_checked`) come here."""
        now = self.clock()
        day = now.astimezone(_zone(self._phone_zone())).date()
        with self._lock, self._db:
            row = self._db.execute(
                "INSERT OR IGNORE INTO notification (kind, key, title, body, screen, created_utc, local_date,"
                " expires_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                (c.kind, c.key, c.title, c.body, c.screen, _utc_text(now), day.isoformat(),
                 _utc_text(now + engine.LIFETIME[c.kind])),
            ).fetchone()
            if c.key is not None:
                # A held summary, now sent.
                self._db.execute("DELETE FROM quiet WHERE key = ?", (c.key,))
        if row is None:
            return None
        with self._new:
            self._new.notify_all()
        return self._notification(row[0])

    def _phone_notice(self, payload: dict) -> dict:
        """The phone asks to post a glucose stall alert it decided on (`key`, `title`, `body`). It may if the text
        passes the tone check and the phone's day is under the cap; the place is then taken, counted like any other
        and listed, but never streamed: the phone shows it, as the tone check wrote it (the answer's title and body). Asking again for a key already given answers yes."""
        key, title, body = payload.get("key"), payload.get("title"), payload.get("body")
        if not (isinstance(key, str) and key.startswith("data_stall:") and len(key) <= PHONE_KEY_MAX):
            raise ApiError(400, f"key must start with data_stall: and have at most {PHONE_KEY_MAX} characters")
        if key.endswith(":back"):
            # Glucose flowing again only takes the alert down, on the phone: housekeeping never costs a place.
            raise ApiError(400, "glucose back takes no place under the cap: the phone withdraws the alert itself")
        if not all(isinstance(t, str) and 0 < len(t) <= PHONE_TEXT_MAX for t in (title, body)):
            raise ApiError(400, f"title and body must be text of 1-{PHONE_TEXT_MAX} characters")
        written = self._tone_checked(engine.Candidate("data_stall", key, title, body))
        if written is None:
            return {"post": False}
        now = self.clock()
        day = now.astimezone(_zone(self._phone_zone())).date()
        with self._lock, self._db:
            given = self._db.execute("SELECT title, body FROM notification WHERE key = ?", (key,)).fetchone()
            if given:
                return {"post": True, "title": given[0], "body": given[1]}
            sent_today = [kind for (kind,) in self._db.execute(
                "SELECT kind FROM notification WHERE local_date = ?", (day.isoformat(),))]
            if engine.cap_left(sent_today) <= 0:
                return {"post": False}
            self._db.execute(
                "INSERT INTO notification (kind, key, title, body, screen, created_utc, local_date, expires_utc,"
                " delivered_utc) VALUES ('data_stall', ?, ?, ?, 'lingo', ?, ?, ?, ?)",
                (key, written.title, written.body, _utc_text(now), day.isoformat(), _utc_text(now), _utc_text(now)),
            )
        return {"post": True, "title": written.title, "body": written.body}

    def _notification(self, notification_id: int) -> dict:
        with self._lock:
            kind, title, body, screen, created, expires, delivered = self._db.execute(
                "SELECT kind, title, body, screen, created_utc, expires_utc, delivered_utc FROM notification"
                " WHERE id = ?", (notification_id,),
            ).fetchone()
        return {"id": notification_id, "kind": kind, "title": title, "body": body, "screen": screen,
                "time": created, "expires": expires, "delivered": delivered}

    def _confirm(self, payload: dict) -> dict:
        """The phone has shown every message up to `id`: they are delivered, and not replayed to a phone that
        reconnects without a Last-Event-ID."""
        last = payload.get("id")
        if isinstance(last, bool) or not isinstance(last, int):
            raise ApiError(400, "id must be a notification id")
        with self._lock, self._db:
            self._mark_delivered(last)
        return {"delivered": last}

    def _mark_delivered(self, last_id: int) -> None:
        """Call holding the lock, inside a transaction."""
        self._db.execute("UPDATE notification SET delivered_utc = ? WHERE id <= ? AND delivered_utc IS NULL",
                         (_utc_text(self.clock()), last_id))

    def _notifications(self, query: dict) -> dict:
        """The notifications sent on one day (`date`, default today, in `zone`), oldest first."""
        zone = _zone(query.get("zone") or self._phone_zone())
        day = _query_date(query) or self._day(zone)[0]
        with self._lock:
            ids = [i for (i,) in self._db.execute("SELECT id FROM notification WHERE local_date = ? ORDER BY id",
                                                  (day.isoformat(),))]
        return {"date": day.isoformat(), "notifications": [self._notification(i) for i in ids]}

    def events(self, headers) -> Iterator[bytes]:
        """The notification stream (server-sent events), for GET /events. Raises ApiError(401) without the app token.

        On connecting it replays what the phone hasn't had: with a Last-Event-ID header (the last id the phone
        showed) everything after it, which also confirms everything up to it as delivered; without one, everything
        not yet confirmed. Expired messages are skipped. Then a ": ready" comment, then new messages as they are
        stored, with a ": keepalive" comment every `heartbeat` seconds so the phone can tell a dead connection."""
        if self._authenticate(headers):
            raise ApiError(403, "this token can only read")
        last = (headers.get("Last-Event-ID") or "").strip()
        last_id = int(last) if last.isdigit() else None
        now = _utc_text(self.clock())
        with self._lock, self._db:
            if last_id is not None:
                self._mark_delivered(last_id)
                backlog = self._db.execute("SELECT id FROM notification WHERE id > ? AND expires_utc > ? ORDER BY id",
                                           (last_id, now)).fetchall()
            else:
                backlog = self._db.execute("SELECT id FROM notification WHERE delivered_utc IS NULL"
                                           " AND expires_utc > ? ORDER BY id", (now,)).fetchall()
            newest = self._db.execute("SELECT COALESCE(MAX(id), 0) FROM notification").fetchone()[0]
        return self._stream([i for (i,) in backlog], newest)

    def _stream(self, backlog: list[int], last_id: int) -> Iterator[bytes]:
        for i in backlog:
            yield _event(self._notification(i))
        yield b": ready\n\n"
        quiet_since = time.monotonic()
        while True:
            with self._new:
                if not self._closed:
                    # Also wakes every second for messages stored by another process (python -m coach notify-test).
                    self._new.wait(timeout=min(1.0, self.heartbeat))
                if self._closed:
                    return
            with self._lock:
                fresh = self._db.execute("SELECT id FROM notification WHERE id > ? AND expires_utc > ? ORDER BY id",
                                         (last_id, _utc_text(self.clock()))).fetchall()
            for (i,) in fresh:
                yield _event(self._notification(i))
                last_id = i
            if fresh:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= self.heartbeat:
                yield b": keepalive\n\n"
                quiet_since = time.monotonic()

    # API ------------------------------------------------------------------------------

    def handle(self, method: str, target: str, headers, body: bytes) -> tuple[int, object]:
        """Dispatches one request; returns (status, JSON-able body)."""
        url = urlsplit(target)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            if (method, url.path) == ("POST", "/pair"):
                return 200, self._pair(_json(body))
            if self._authenticate(headers) and method != "GET":
                raise ApiError(403, "this token can only read")
            if (method, url.path) == ("POST", "/notifications/test"):
                return 200, self.send_test()
            if (method, url.path) == ("POST", "/notifications/phone"):
                return 200, self._phone_notice(_json(body))
            if (method, url.path) == ("POST", "/notifications/delivered"):
                return 200, self._confirm(_json(body))
            if (method, url.path) == ("GET", "/notifications"):
                return 200, self._notifications(query)
            if (method, url.path) == ("POST", "/samples"):
                return 200, self._ingest(_json(body))
            if (method, url.path) == ("GET", "/today"):
                return 200, self._today(query)
            if (method, url.path) == ("GET", "/status"):
                return 200, self._status()
            if (method, url.path) == ("GET", "/samples"):
                return 200, self._samples(query)
            if (method, url.path) == ("POST", "/meals"):
                return 200, self._add_meal(_json(body))
            if (method, url.path) == ("GET", "/meals/recent"):
                return 200, self._recent_meals_distinct()
            if (method, url.path) == ("GET", "/meals"):
                return 200, self._meals(query)
            if method == "POST" and url.path.startswith("/meals/") and url.path.endswith("/estimate"):
                meal_id = url.path.removeprefix("/meals/").removesuffix("/estimate")
                return 200, self._re_estimate_meal(meal_id, _json(body))
            if method == "PUT" and url.path.startswith("/meals/"):
                return 200, self._edit_meal(url.path.removeprefix("/meals/"), _json(body))
            if method == "DELETE" and url.path.startswith("/meals/"):
                return 200, self._delete_meal(url.path.removeprefix("/meals/"), query)
            if (method, url.path) == ("POST", "/weights"):
                return 200, self._add_weight(_json(body))
            if (method, url.path) == ("GET", "/weights"):
                return 200, self._weights(query)
            if (method, url.path) == ("POST", "/phone/unlocks"):
                return 200, self._add_unlock(_json(body))
            if (method, url.path) == ("GET", "/settings/calendars"):
                return 200, {"calendars": self._calendars()}
            if (method, url.path) == ("POST", "/settings/calendars"):
                return 200, self._add_calendar(_json(body))
            if (method, url.path) == ("DELETE", "/settings/calendars"):
                return 200, self._remove_calendars(None)
            if method == "DELETE" and url.path.startswith("/settings/calendars/"):
                return 200, self._remove_calendars(unquote(url.path.removeprefix("/settings/calendars/")))
            if (method, url.path) == ("GET", "/calendar"):
                return 200, self._calendar(query)
            if (method, url.path) == ("GET", "/reminders"):
                return 200, {"reminders": self._due_reminders(_zone(query.get("zone") or self._phone_zone()))}
            if method == "POST" and url.path.startswith("/reminders/") and url.path.endswith("/done"):
                return 200, self._reminder_done(unquote(url.path.removeprefix("/reminders/").removesuffix("/done")))
            if (method, url.path) == ("GET", "/rises"):
                return 200, self._rises(query)
            if (method, url.path) == ("POST", "/rises/declined"):
                return 200, self._decline_rise(_json(body))
            if (method, url.path) == ("POST", "/bugs"):
                return 200, self._add_bug(_json(body))
            if (method, url.path) == ("GET", "/bugs"):
                return 200, self._bugs()
            if (method, url.path) == ("GET", "/estimates"):
                return 200, self._estimates()
            if (method, url.path) == ("PUT", "/profile"):
                return 200, self._set_profile(_json(body))
            if (method, url.path) == ("GET", "/profile"):
                return 200, self._profile()
            if (method, url.path) == ("PUT", "/settings/budget"):
                return 200, self._set_budget_settings(_json(body))
            if (method, url.path) == ("GET", "/settings/budget"):
                return 200, self._budget_settings_answer()
            if (method, url.path) == ("PUT", "/settings/meal-windows"):
                return 200, self._set_meal_windows(_json(body))
            if (method, url.path) == ("GET", "/settings/meal-windows"):
                return 200, self._meal_window_settings()
            if (method, url.path) == ("PUT", "/settings/sleep"):
                return 200, self._set_sleep_settings(_json(body))
            if (method, url.path) == ("GET", "/settings/sleep"):
                return 200, self._sleep_settings()
            raise ApiError(404, "not found")
        except ApiError as e:
            return e.status, {"error": e.message}

    def _pair(self, payload: dict) -> dict:
        code = str(payload.get("code", "")).strip()
        now = self.clock()
        with self._lock, self._db:
            row = self._db.execute(
                "DELETE FROM pairing_code WHERE code_hash = ? RETURNING expires_at, read_only", (_hash(code),)
            ).fetchone()
            if row is None or datetime.fromisoformat(row[0]) <= now:
                raise ApiError(403, "pairing code is wrong, used or expired")
            token = secrets.token_urlsafe(32)
            self._db.execute("INSERT INTO app_token VALUES (?, ?, ?)", (_hash(token), now.isoformat(), row[1]))
        return {"token": token}

    def _authenticate(self, headers) -> bool:
        """Raises ApiError(401) without a known app token; answers whether the token is read-only."""
        auth = headers.get("Authorization") or ""
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        with self._lock:
            found = token and self._db.execute(
                "SELECT read_only FROM app_token WHERE token_hash = ?", (_hash(token),)
            ).fetchone()
        if not found:
            raise ApiError(401, "missing or unknown app token")
        return bool(found[0])

    def _ingest(self, payload: dict) -> dict:
        """Stores a batch of samples and applies deletions. Idempotent: replaying a batch changes nothing."""
        samples = payload.get("samples", [])
        deleted = payload.get("deleted", [])
        if not isinstance(samples, list) or not isinstance(deleted, list):
            raise ApiError(400, "samples and deleted must be lists")
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        now = self.clock()
        rows = [_sample_row(s, now) for s in samples]
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO sample (key, record_id, type, source, start_utc, end_utc,"
                " start_offset, end_offset, value, received_at, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            if zone:
                self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('phone_zone', ?)", (zone.key,))
            self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('last_upload', ?)", (_utc_text(now),))
            # A record sent with its own deletion exists now: Fitbit deletes a night and writes it again under the same
            # id, and Health Connect reports both (no sleep arrived from 9 to 11 December 2026 for this).
            kept = {row[1] for row in rows}
            self._db.executemany("DELETE FROM sample WHERE record_id = ?",
                                 [(str(d),) for d in deleted if str(d) not in kept])
        try:
            self.tick()
        except Exception as e:
            # The samples are stored; a broken rule mustn't fail the upload (the phone would resend it forever).
            print(f"engine tick failed: {e!r}", flush=True)
        return {"stored": len(rows), "deleted": len(deleted)}

    def _phone_zone(self) -> str:
        """The zone from the phone's latest upload; UTC until the first one."""
        with self._lock:
            row = self._db.execute("SELECT value FROM phone_state WHERE name = 'phone_zone'").fetchone()
        return row[0] if row else "UTC"

    def _day(self, zone: ZoneInfo, day: date | None = None):
        """`day` (default today) in `zone`: (date, start, end)."""
        day = day or self.clock().astimezone(zone).date()
        start = datetime.combine(day, datetime.min.time(), zone)
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), zone)
        return day, start, end

    def _today(self, query: dict) -> dict:
        zone = _zone(query.get("zone") or self._phone_zone())
        day, start, end = self._day(zone)
        with self._lock:
            totals = self._db.execute(
                "SELECT source, SUM(value) FROM sample WHERE type = 'steps' AND start_utc >= ? AND start_utc < ?"
                " GROUP BY source",
                (_utc_text(start), _utc_text(end)),
            ).fetchall()
            glucose = self._db.execute(
                "SELECT value, start_utc, source FROM sample WHERE type = 'blood_glucose'"
                " ORDER BY start_utc DESC LIMIT 1"
            ).fetchone()
        # Fitbit and the phone both count steps; adding them would double-count, so take the busiest source.
        steps = max((int(total) for _, total in totals), default=0)
        # Newest glucose whenever it was taken: Lingo's arrives ~3 h late, so the app labels it with its time.
        latest = {"mg_dl": glucose[0], "time": glucose[1], "source": glucose[2]} if glucose else None
        return {"date": day.isoformat(), "zone": zone.key, "steps": steps, "glucose": latest,
                "budget": self._budget(start, end)}

    def _set_profile(self, payload: dict) -> dict:
        sex = payload.get("sex")
        if sex not in ("male", "female"):
            raise ApiError(400, "sex must be male or female")
        age = _bounded(payload, "age", 18, 110)
        height = _bounded(payload, "height_cm", 120, 230)
        weight = _bounded(payload, "weight_kg", *WEIGHT_KG)
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO profile VALUES (1, ?, ?, ?, ?, ?)",
                (sex, int(age), height, weight, _utc_text(self.clock())),
            )
        return self._profile()

    def _profile(self) -> dict:
        """The stored profile, or nulls before onboarding."""
        with self._lock:
            row = self._db.execute("SELECT sex, age, height_cm, weight_kg FROM profile").fetchone()
        sex, age, height, weight = row or (None, None, None, None)
        return {"sex": sex, "age": age, "height_cm": height, "weight_kg": weight}

    def _set_budget_settings(self, payload: dict) -> dict:
        """Changes any of deficit, floor and activity factor; fields left out keep their value. Nothing changes on a 400."""
        settings = self._budget_settings()
        for field, (read, low, high) in BUDGET_BOUNDS.items():
            if field in payload:
                settings[field] = read(payload, field, low, high)
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO budget_setting VALUES (1, ?, ?, ?, ?)",
                             (settings["deficit"], settings["floor"], settings["activity_factor"],
                              _utc_text(self.clock())))
        return self._budget_settings_answer()

    def _budget_settings(self) -> dict:
        with self._lock:
            row = self._db.execute("SELECT deficit, floor, activity_factor FROM budget_setting").fetchone()
        if not row:
            return dict(BUDGET_DEFAULTS)
        deficit, floor, factor = row
        return {"deficit": deficit, "floor": floor, "activity_factor": factor}

    def _budget_settings_answer(self) -> dict:
        """The settings as GET /settings/budget answers them: with today's burn correction, which the weekly report
        sets (not the user)."""
        day = self.clock().astimezone(_zone(self._phone_zone())).date()
        return {**self._budget_settings(), "burn_correction": self._correction(day)}

    def _set_meal_windows(self, payload: dict) -> dict:
        """Replaces the meal windows; an empty list turns meal prompts off. Nothing changes on a 400. A `zone` sent with
        them becomes the phone's zone, so prompts land on local time even before the first sync."""
        windows = _parse_meal_windows(payload.get("windows"))
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        with self._lock, self._db:
            self._set_phone_zone(zone)
            self._db.execute("DELETE FROM meal_window")
            self._db.executemany("INSERT INTO meal_window VALUES (?, ?, ?)",
                                 [(w["name"], w["start"], w["end"]) for w in windows])
            self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('meal_windows_set', ?)",
                             (_utc_text(self.clock()),))
        return self._meal_window_settings()

    def _meal_window_settings(self) -> dict:
        """The user's own meal windows, the ones prompts use now (learned or not) and on how many days meals were
        logged lately, towards learning."""
        own, current, days = self._current_meal_windows()
        return {"windows": own,
                "current": None if current is None else [
                    {"name": w.name, "start": f"{w.start:%H:%M}", "end": f"{w.end:%H:%M}", "ask": f"{w.asks_at():%H:%M}",
                     "learned": w.learned}
                    for w in current],
                "history_days": days}

    def _current_meal_windows(self) -> tuple[list[dict] | None, tuple[engine.MealWindow, ...] | None, int]:
        """The user's own meal windows; the ones prompts use (both None before the user has chosen any), learned from
        the meals eaten within LEARN_LOOKBACK, each on the clock where it was eaten, once there are enough; and on how
        many days those meals were."""
        own = self._meal_windows()
        with self._lock:
            rows = self._db.execute("SELECT eaten_utc, eaten_offset FROM meal WHERE eaten_utc >= ? AND deleted_at IS NULL",
                                    (_utc_text(self.clock() - engine.LEARN_LOOKBACK),)).fetchall()
        meals = [_eaten_local(t, o) for t, o in rows]
        if own is None:
            return None, None, engine.meal_days(meals)
        windows = tuple(engine.MealWindow(w["name"], _hhmm(w["start"]), _hhmm(w["end"])) for w in own)
        return own, engine.learn_meal_windows(windows, meals), engine.meal_days(meals)

    def _set_phone_zone(self, zone: ZoneInfo | None) -> None:
        """A zone sent with a setting becomes the phone's zone, so it applies on local time before the first sync.
        Call holding the lock, inside a transaction."""
        if zone:
            self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('phone_zone', ?)", (zone.key,))

    def _meal_windows(self) -> list[dict] | None:
        """The meal windows in time order, or None before the user has chosen any."""
        with self._lock:
            chosen = self._db.execute("SELECT 1 FROM phone_state WHERE name = 'meal_windows_set'").fetchone()
            rows = self._db.execute("SELECT name, start, end FROM meal_window ORDER BY start").fetchall()
        return [{"name": n, "start": a, "end": b} for n, a, b in rows] if chosen else None

    def _set_sleep_settings(self, payload: dict) -> dict:
        """Sets the usual bedtime and wake time (HH:MM, local to the phone; bedtime may be after wake, across midnight)
        and, when `wind_down_check` is sent, the check the wind-down reminder names (null or blank: none); left out, the
        stored check stays. A `zone` sent with them becomes the phone's zone, as with meal windows. Nothing changes on a
        400."""
        bedtime, wake = payload.get("bedtime"), payload.get("wake")
        if not all(isinstance(t, str) and HHMM.fullmatch(t) for t in (bedtime, wake)):
            raise ApiError(400, "bedtime and wake must be HH:MM, 00:00 to 23:59")
        if bedtime == wake:
            raise ApiError(400, "bedtime and wake time must differ")
        check = self._sleep_settings()["wind_down_check"]
        if "wind_down_check" in payload:
            check = payload["wind_down_check"]
            if check is not None and not (isinstance(check, str) and len(check.strip()) <= WIND_DOWN_CHECK_MAX):
                raise ApiError(400, f"wind_down_check must be text of at most {WIND_DOWN_CHECK_MAX} characters")
            check = (check or "").strip() or None
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        with self._lock, self._db:
            self._set_phone_zone(zone)
            self._db.execute("INSERT OR REPLACE INTO sleep_setting VALUES (1, ?, ?, ?, ?)",
                             (bedtime, wake, _utc_text(self.clock()), check))
        return self._sleep_settings()

    def _sleep_settings(self) -> dict:
        """The usual bedtime and wake time and the wind-down check, or nulls before the user has set them."""
        with self._lock:
            row = self._db.execute("SELECT bedtime, wake, wind_down_check FROM sleep_setting").fetchone()
        bedtime, wake, check = row or (None, None, None)
        return {"bedtime": bedtime, "wake": wake, "wind_down_check": check}

    def _profile_burn(self, factor: float):
        """Mifflin-St Jeor x activity factor from the profile, kcal/day unrounded; None before onboarding."""
        p = self._profile()
        if p["sex"] is None:
            return None
        bmr = 10 * p["weight_kg"] + 6.25 * p["height_cm"] - 5 * p["age"] + (5 if p["sex"] == "male" else -161)
        return bmr * factor

    def _fitbit_burn(self, start: datetime, end: datetime, profile_burn):
        """The day's burn from total-calories records, or None when no source has any for the day that run to within
        BURN_STALE_AFTER of now (of midnight, for a finished day). The day so far is the busiest fresh source's kcal
        (the part of each record inside the day). It covers the day up to that source's newest record, or now if that
        record is still running; the rest of the day goes at the profile's rate, or without a profile at the source's
        own rate since its first record."""
        with self._lock:
            rows = self._db.execute(
                "SELECT source, start_utc, end_utc, value FROM sample WHERE type = 'calories_burned'"
                " AND end_utc > ? AND start_utc < ?",
                (_utc_text(start), _utc_text(end)),
            ).fetchall()
        until = min(self.clock(), end)
        sources = {}  # source -> {"kcal": in the day so far, "first": first record's start, "covered": up to when}
        for source, rec_start, rec_end, kcal in rows:
            rec_start, rec_end = datetime.fromisoformat(rec_start), datetime.fromisoformat(rec_end)
            inside = (min(rec_end, end) - max(rec_start, start)).total_seconds()
            share = kcal * inside / (rec_end - rec_start).total_seconds() if rec_end > rec_start else kcal
            s = sources.setdefault(source, {"kcal": 0.0, "first": end, "covered": start})
            s["kcal"] += share
            s["first"] = min(s["first"], max(rec_start, start))
            s["covered"] = max(s["covered"], min(rec_end, until))
        fresh = [s for s in sources.values()
                 if s["covered"] > start and s["covered"] >= until - BURN_STALE_AFTER]
        if not fresh:
            return None
        best = max(fresh, key=lambda s: s["kcal"])
        if profile_burn is not None:
            per_second = profile_burn / 86400
        else:
            per_second = best["kcal"] / max((best["covered"] - best["first"]).total_seconds(), 1)
        return best["kcal"] + per_second * (end - best["covered"]).total_seconds()

    def _add_meal(self, payload: dict) -> dict:
        """Logs a meal and answers it with today's budget. Its estimate comes from one of: `same_as`, an earlier
        meal's id ("same again": its items, total, caption and notes copied, no model call); a photo, with an optional
        caption; or a caption alone, a few words when there's no plate left to photograph. Nothing is stored unless
        the estimate succeeds.

        With an `id` (the phone's, for a meal it may send more than once, e.g. queued offline) the upload is
        idempotent: a meal already stored under that id is answered as it is now, without calling the model again,
        and one deleted since is refused with 409 so a late retry can't bring it back."""
        meal_id = payload.get("id", None)
        if meal_id is not None and not (isinstance(meal_id, str) and CLIENT_ID.fullmatch(meal_id)):
            raise ApiError(400, "id must be 1-64 letters, digits or dashes")
        zone = _zone(payload.get("zone") or self._phone_zone())
        eaten = _time(payload["time"], "time") if payload.get("time") else self.clock().astimezone(zone)
        same_as = payload.get("same_as")
        photo, mime = None, None
        if same_as is not None:
            if not isinstance(same_as, str):
                raise ApiError(400, "same_as must be a meal id")
            with self._lock:
                copied = self._db.execute("SELECT caption, items, total_kcal, notes FROM meal WHERE id = ?"
                                          " AND deleted_at IS NULL", (same_as,)).fetchone()
            if copied is None:
                raise ApiError(404, "no such meal to log again")
            caption = copied[0]
        else:
            photo, mime = _photo(payload)
            caption = str(payload.get("caption") or "").strip()[:500] or None
            if photo is None and caption is None:
                raise ApiError(400, "a meal needs a photo or a few words about it")
        if meal_id is not None and (stored := self._stored_meal(meal_id)):
            return {"meal": stored, "budget": self._today_budget(zone)}
        ms = None
        if same_as is not None:
            listed, total = json.loads(copied[1]), copied[2]
        else:
            items, ms = self._timed_estimate(photo, mime, caption)
            listed = _listed(items)
            total = sum(i["kcal"] for i in listed)
        meal_id = meal_id or secrets.token_hex(8)
        with self._lock, self._db:
            # OR IGNORE: if a retry of the same meal finished first, keep that one.
            self._db.execute(
                "INSERT OR IGNORE INTO meal (id, eaten_utc, eaten_offset, caption, items, total_kcal, created_at,"
                " notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (meal_id, _utc_text(eaten), int(eaten.utcoffset().total_seconds()), caption,
                 json.dumps(listed), total, _utc_text(self.clock()), copied[3] if same_as is not None else None),
            )
        # Read back through _stored_meal: a retry may have stored this meal and the user deleted it meanwhile (409).
        meal = self._stored_meal(meal_id)
        return {"meal": meal if ms is None else {**meal, "estimate_ms": ms}, "budget": self._today_budget(zone)}

    def _recent_meals_distinct(self) -> dict:
        """The latest RECENT_MEALS distinct meals of the last RECENT_MEALS_DAYS, newest first: what "same again"
        offers. Meals with the same dishes (names, ignoring case and order) are one meal, shown as its newest."""
        since = self.clock() - timedelta(days=RECENT_MEALS_DAYS)
        with self._lock:
            rows = self._db.execute("SELECT id, items FROM meal WHERE eaten_utc >= ? AND deleted_at IS NULL"
                                    " ORDER BY eaten_utc DESC, created_at DESC", (_utc_text(since),)).fetchall()
        seen, ids = set(), []
        for meal_id, items in rows:
            dishes = tuple(sorted(i["name"].casefold() for i in json.loads(items)))
            if dishes not in seen:
                seen.add(dishes)
                ids.append(meal_id)
            if len(ids) == RECENT_MEALS:
                break
        return {"meals": [self._meal(i) for i in ids]}

    def _stored_meal(self, meal_id: str):
        """The live meal under `meal_id`, None if there is none; 409 if it was deleted."""
        with self._lock:
            row = self._db.execute("SELECT deleted_at FROM meal WHERE id = ?", (meal_id,)).fetchone()
        if row is None:
            return None
        if row[0] is not None:
            raise ApiError(409, "this meal was deleted")
        return self._meal(meal_id)

    def _meals(self, query: dict) -> dict:
        """One day's meals in the zone (`date`, default today), oldest first, with that day's budget. Earlier days are
        there so a meal moved to yesterday can still be found and corrected."""
        zone = _zone(query.get("zone") or self._phone_zone())
        today, _, _ = self._day(zone)
        asked = _query_date(query) or today
        if asked > today:
            raise ApiError(400, "date can't be later than today")
        day, start, end = self._day(zone, asked)
        with self._lock:
            ids = [r[0] for r in self._db.execute(
                "SELECT id FROM meal WHERE eaten_utc >= ? AND eaten_utc < ? AND deleted_at IS NULL"
                " ORDER BY eaten_utc, created_at",
                (_utc_text(start), _utc_text(end)),
            )]
        return {"date": day.isoformat(), "meals": [self._meal(i) for i in ids], "budget": self._budget(start, end)}

    def _edit_meal(self, meal_id: str, payload: dict) -> dict:
        """Corrects a meal's items, total or time; answers the meal and today's budget. Nothing changes on a 400."""
        zone = _zone(payload.get("zone") or self._phone_zone())
        changes = {}
        if "items" in payload:
            items = _meal_items(payload["items"])
            changes["items"] = json.dumps(items)
            changes["total_kcal"] = sum(i["kcal"] for i in items)
        # A total the user typed wins over the items' sum: "it was more like 800" without itemising.
        if "total_kcal" in payload:
            changes["total_kcal"] = _whole(payload["total_kcal"], "total_kcal", 0, 10000)
        # A meal logged late moves back to when it was eaten: earlier today or yesterday, in the phone's zone.
        if "time" in payload:
            eaten = _time(payload["time"], "time")
            day, _, _ = self._day(zone)
            earliest = datetime.combine(day - timedelta(days=1), datetime.min.time(), zone)
            if not earliest <= eaten <= self.clock() + CLOCK_SKEW:
                raise ApiError(400, "a meal's time must be earlier today or yesterday")
            changes["eaten_utc"] = _utc_text(eaten)
            changes["eaten_offset"] = int(eaten.utcoffset().total_seconds())
        with self._lock, self._db:
            if not self._db.execute("SELECT 1 FROM meal WHERE id = ? AND deleted_at IS NULL", (meal_id,)).fetchone():
                raise ApiError(404, "no such meal")
            # Column names come from the fixed keys above, never from the request.
            for column, value in changes.items():
                self._db.execute(f"UPDATE meal SET {column} = ? WHERE id = ?", (value, meal_id))
        return {"meal": self._meal(meal_id), "budget": self._today_budget(zone)}

    def _re_estimate_meal(self, meal_id: str, payload: dict) -> dict:
        """Estimates a logged meal again from what the user says was wrong (`note`), any number of times: the model gets
        every note so far, the meal's items as they stand (or `items`, edits the user hasn't saved) and the photo, sent
        again by the phone as the server keeps none (optional). The answer replaces the items and the total, one typed
        by hand too; if the model fails, nothing changes."""
        note = payload.get("note")
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= MEAL_NOTE_MAX:
            raise ApiError(400, f"note must be 1-{MEAL_NOTE_MAX} characters")
        note = note.strip()
        photo, mime = _photo(payload)
        zone = _zone(payload.get("zone") or self._phone_zone())
        items = _meal_items(payload["items"]) if "items" in payload else None
        with self._lock:
            if not self._db.execute("SELECT 1 FROM meal WHERE id = ? AND deleted_at IS NULL", (meal_id,)).fetchone():
                raise ApiError(404, "no such meal")
        meal = self._meal(meal_id)
        # The same note again is a retry whose answer got lost, not a second correction.
        notes = (meal["notes"] if meal["notes"][-1:] == [note] else meal["notes"] + [note])[-MEAL_NOTES_KEPT:]
        start = tuple(MealItem(i["name"], i["kcal"]) for i in (meal["items"] if items is None else items))
        estimate, ms = self._timed_estimate(photo, mime, meal["caption"], Revision(start, tuple(notes)))
        listed = _listed(estimate)
        with self._lock, self._db:
            changed = self._db.execute(
                "UPDATE meal SET items = ?, total_kcal = ?, notes = ? WHERE id = ? AND deleted_at IS NULL",
                (json.dumps(listed), sum(i["kcal"] for i in listed), json.dumps(notes), meal_id)).rowcount
        if not changed:
            raise ApiError(404, "no such meal")
        return {"meal": {**self._meal(meal_id), "estimate_ms": ms}, "budget": self._today_budget(zone)}

    def _delete_meal(self, meal_id: str, query: dict) -> dict:
        """Takes a meal out of the list and the budget; answers today's budget."""
        zone = _zone(query.get("zone") or self._phone_zone())
        with self._lock, self._db:
            gone = self._db.execute("UPDATE meal SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
                                    (_utc_text(self.clock()), meal_id)).rowcount
        if not gone:
            raise ApiError(404, "no such meal")
        return {"deleted": meal_id, "budget": self._today_budget(zone)}

    def _add_weight(self, payload: dict) -> dict:
        """Stores a weight the user typed in, measured now or at `time`; answers it and today's budget. With an `id`
        (the phone's, for an entry it may send more than once) a retry answers the stored entry, adding nothing."""
        weight_id = payload.get("id", None)
        if weight_id is not None and not (isinstance(weight_id, str) and CLIENT_ID.fullmatch(weight_id)):
            raise ApiError(400, "id must be 1-64 letters, digits or dashes")
        kg = _bounded(payload, "weight_kg", *WEIGHT_KG)
        zone = _zone(payload.get("zone") or self._phone_zone())
        measured = _time(payload["time"], "time") if payload.get("time") else self.clock().astimezone(zone)
        if measured > self.clock() + CLOCK_SKEW:
            raise ApiError(400, "a weight's time can't be in the future")
        weight_id = weight_id or secrets.token_hex(8)
        with self._lock, self._db:
            self._set_phone_zone(zone if payload.get("zone") else None)
            self._db.execute("INSERT OR IGNORE INTO weight VALUES (?, ?, ?, ?, ?)",
                             (weight_id, _utc_text(measured), int(measured.utcoffset().total_seconds()), float(kg),
                              _utc_text(self.clock())))
            # The profile's weight (the budget's fallback burn) is the latest the user gave, by when it was measured:
            # this one, unless a newer entry or a later profile save says otherwise. Before onboarding, no profile.
            newest = self._db.execute("SELECT id, measured_utc, weight_kg FROM weight"
                                      " ORDER BY measured_utc DESC, created_at DESC LIMIT 1").fetchone()
            if newest[0] == weight_id:
                self._db.execute("UPDATE profile SET weight_kg = ?, updated_at = ? WHERE updated_at <= ?",
                                 (newest[2], newest[1], newest[1]))
        return {"weight": self._weight(weight_id), "budget": self._today_budget(zone)}

    def _weight(self, weight_id: str) -> dict:
        with self._lock:
            measured, offset, kg = self._db.execute(
                "SELECT measured_utc, measured_offset, weight_kg FROM weight WHERE id = ?", (weight_id,)).fetchone()
        local = datetime.fromisoformat(measured).astimezone(timezone(timedelta(seconds=offset)))
        return {"id": weight_id, "weight_kg": kg, "time": local.isoformat()}

    def _weights(self, query: dict) -> dict:
        """The weights measured in the last `days` (default 30), oldest first."""
        days = query.get("days") or "30"
        if not days.isdigit() or not 1 <= int(days) <= WEIGHTS_DAYS_MAX:
            raise ApiError(400, f"days must be a whole number from 1 to {WEIGHTS_DAYS_MAX}")
        since = self.clock() - timedelta(days=int(days))
        with self._lock:
            ids = [i for (i,) in self._db.execute("SELECT id FROM weight WHERE measured_utc >= ?"
                                                  " ORDER BY measured_utc, created_at", (_utc_text(since),))]
        return {"weights": [self._weight(i) for i in ids]}

    def _timed_estimate(self, photo: bytes | None, mime: str | None, caption: str | None,
                        revision: Revision | None = None):
        """Calls the model and records how long it took, whether or not it worked."""
        if self.model is None:
            raise ApiError(503, "no model configured on the server (OPENROUTER_API_KEY)")
        started = self.timer()
        try:
            items = self.model.estimate_meal(photo, mime, caption, revision)
            error = None if items else "the model found no food"
        except ModelError as e:
            items, error = None, str(e)
        ms = round((self.timer() - started) * 1000)
        with self._lock, self._db:
            self._db.execute("INSERT INTO estimate_call VALUES (?, ?, ?, ?)",
                             (_utc_text(self.clock()), ms, error is None, error))
        # Timing only: no food, caption or calories in the log.
        print(f"meal estimate: {ms / 1000:.1f} s, " + (f"failed: {error}" if error else "ok"), flush=True)
        if error:
            raise ApiError(502, f"couldn't estimate the meal: {error}")
        return items, ms

    def _estimates(self) -> dict:
        """How long recent meal estimates took: nearest-rank median and 90th percentile of the successful ones."""
        with self._lock:
            rows = self._db.execute(
                "SELECT at_utc, ms, ok, error FROM estimate_call ORDER BY at_utc DESC, rowid DESC LIMIT ?",
                (ESTIMATE_WINDOW,),
            ).fetchall()
        times = sorted(ms for _, ms, ok, _ in rows if ok)
        rank = lambda q: times[math.ceil(q * len(times)) - 1] if times else None
        return {
            "count": len(rows),
            "failed": sum(1 for r in rows if not r[2]),
            "median_ms": rank(0.5),
            "p90_ms": rank(0.9),
            "max_ms": times[-1] if times else None,
            "over_15s": sum(1 for ms in times if ms > ESTIMATE_TARGET_MS),
            "recent": [{"time": at, "ms": ms, "ok": bool(ok), "error": error} for at, ms, ok, error in rows[:20]],
        }

    def _meal(self, meal_id: str) -> dict:
        with self._lock:
            eaten, offset, caption, items, total, notes = self._db.execute(
                "SELECT eaten_utc, eaten_offset, caption, items, total_kcal, notes FROM meal WHERE id = ?", (meal_id,)
            ).fetchone()
        local = datetime.fromisoformat(eaten).astimezone(timezone(timedelta(seconds=offset)))
        return {"id": meal_id, "time": local.isoformat(), "caption": caption, "items": json.loads(items),
                "total_kcal": total, "notes": json.loads(notes or "[]")}

    def _today_budget(self, zone: ZoneInfo) -> dict:
        """The budget for today in `zone`: what meal changes answer with."""
        _, start, end = self._day(zone)
        return self._budget(start, end)

    def _budget(self, start: datetime, end: datetime) -> dict:
        """The day's budget. `burn` includes the day's burn correction (weekly recalibration); the target is that burn
        less the deficit, never below the floor, and a correction never takes it below weekly.RECAL_FLOOR."""
        with self._lock:
            eaten = self._db.execute(
                "SELECT COALESCE(SUM(total_kcal), 0) FROM meal WHERE eaten_utc >= ? AND eaten_utc < ?"
                " AND deleted_at IS NULL",
                (_utc_text(start), _utc_text(end)),
            ).fetchone()[0]
        settings = self._budget_settings()
        burn, basis = self._raw_burn(start, end)
        if burn is None:
            return {"eaten": eaten, "target": None, "remaining": None, "basis": None, "burn": None}
        correction = self._correction(start.date())
        target = weekly.target(burn, correction, settings["deficit"], settings["floor"])
        return {"eaten": eaten, "target": target, "remaining": target - eaten, "basis": basis,
                "burn": round(burn) + correction}

    def _raw_burn(self, start: datetime, end: datetime) -> tuple[float | None, str | None]:
        """The day's burn estimate before any recalibration, and where it came from: (kcal, "fitbit" or "profile"), or
        (None, None) without a profile or fresh Fitbit burn."""
        profile_burn = self._profile_burn(self._budget_settings()["activity_factor"])
        burn = self._fitbit_burn(start, end, profile_burn)
        if burn is not None:
            return burn, "fitbit"
        return (profile_burn, "profile") if profile_burn is not None else (None, None)

    def _status(self) -> dict:
        """Newest sample per type and source, and each calendar's latest poll, so the app can show what has stopped
        flowing; and the revision running, so a deploy can be confirmed."""
        with self._lock:
            rows = self._db.execute(
                "SELECT type, source, MAX(COALESCE(end_utc, start_utc)), COUNT(*) FROM sample GROUP BY type, source"
            ).fetchall()
            last = self._db.execute("SELECT value FROM phone_state WHERE name = 'last_upload'").fetchone()
        order = list(TYPES)
        rows.sort(key=lambda r: (order.index(r[0]) if r[0] in order else len(order), r[1]))
        return {
            "revision": self.revision,
            "last_upload": last[0] if last else None,
            "types": [{"type": t, "source": src, "newest": newest, "count": n} for t, src, newest, n in rows],
            "calendars": self._calendars() or [],
        }

    def _samples(self, query: dict) -> dict:
        """Stored samples of one type, oldest first, from `since` (an ISO time) when given."""
        kind = query.get("type")
        if kind not in TYPES:
            raise ApiError(400, f"type must be one of {', '.join(TYPES)}")
        since = _utc_text(_time(query["since"], "since")) if query.get("since") else ""
        with self._lock:
            rows = self._db.execute(
                "SELECT record_id, source, start_utc, end_utc, start_offset, end_offset, value, detail FROM sample"
                " WHERE type = ? AND start_utc >= ? ORDER BY start_utc, key",
                (kind, since),
            ).fetchall()
        return {"samples": [
            {"id": rid, "type": kind, "source": src, "start": start, "end": end, "start_offset": so,
             "end_offset": eo, "value": value, "detail": json.loads(detail) if detail else None}
            for rid, src, start, end, so, eo, value, detail in rows
        ]}


def _bug_title(text: str) -> str:
    """The report's first line, cut at a word to at most BUG_TITLE_MAX characters (with an ellipsis when cut)."""
    line = " ".join(text.splitlines()[0].split())
    if len(line) <= BUG_TITLE_MAX:
        return line
    cut = line[:BUG_TITLE_MAX - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut) + "…"


def _bug_answer(row) -> dict:
    bug_id, title, created, number, url, error = row
    return {"id": bug_id, "title": title, "created": datetime.fromisoformat(created).isoformat(),
            "issue": {"number": number, "url": url} if number is not None else None, "error": error}


def _event(notification: dict) -> bytes:
    """One server-sent event: the notification's id as the event id, the rest as JSON data."""
    data = {k: v for k, v in notification.items() if k not in ("id", "delivered")}
    return f"id: {notification['id']}\ndata: {json.dumps(data)}\n\n".encode()


def _query_date(query: dict) -> date | None:
    """The `date` a request asks for (YYYY-MM-DD), or None when it doesn't say."""
    try:
        return date.fromisoformat(query["date"]) if query.get("date") else None
    except ValueError:
        raise ApiError(400, "date must be YYYY-MM-DD")


def _utc_text(t: datetime) -> str:
    """Fixed-width UTC text, so stored times sort and compare as strings."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _time(value, field: str) -> datetime:
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        raise ApiError(400, f"{field} is not an ISO time")
    if t.tzinfo is None:
        raise ApiError(400, f"{field} needs a UTC offset")
    return t


def _bounded(payload: dict, field: str, low: float, high: float) -> float:
    value = payload.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ApiError(400, f"{field} must be a number from {low} to {high}")
    return value


def _photo(payload: dict) -> tuple[bytes | None, str | None]:
    """The meal photo in a request and its type, or (None, None) without one."""
    try:
        photo = base64.b64decode(str(payload.get("photo") or ""), validate=True) or None
    except (binascii.Error, ValueError):
        raise ApiError(400, "photo must be base64")
    if photo is None:
        return None, None
    mime = str(payload.get("mime") or "image/jpeg")
    if mime not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(400, "photo must be JPEG, PNG or WebP")
    return photo, mime


def _listed(items: list) -> list:
    """The model's MealItems as a meal stores them."""
    return [{"name": i.name, "kcal": int(i.kcal)} for i in items]


def _meal_items(value) -> list:
    """A meal's items as the user corrected them: [{"name", "kcal"}], names non-empty, kcal 0-5000."""
    if not isinstance(value, list) or not all(isinstance(i, dict) for i in value):
        raise ApiError(400, "items must be a list of {name, kcal}")
    items = []
    for i in value:
        name = str(i.get("name") or "").strip()[:200]
        if not name:
            raise ApiError(400, "every item needs a name")
        items.append({"name": name, "kcal": _whole(i.get("kcal"), "kcal", 0, 5000)})
    return items


def _eaten_local(eaten_utc: str, offset: int) -> datetime:
    """A meal's stored time on the clock where it was eaten."""
    return datetime.fromisoformat(eaten_utc).astimezone(timezone(timedelta(seconds=offset)))


def _sleep_window(sleep: dict) -> engine.SleepWindow | None:
    """The usual night from the sleep settings, None before the user has set them."""
    return engine.SleepWindow(_hhmm(sleep["bedtime"]), _hhmm(sleep["wake"])) if sleep["bedtime"] else None


def _hhmm(text: str):
    return datetime.strptime(text, "%H:%M").time()


def _parse_meal_windows(value) -> list[dict]:
    """Meal windows as the user set them: [{"name", "start", "end"}], HH:MM with start before end (within one day),
    names unique ignoring case, no two overlapping."""
    if not isinstance(value, list) or not all(isinstance(w, dict) for w in value):
        raise ApiError(400, "windows must be a list of {name, start, end}")
    if len(value) > MEAL_WINDOWS_MAX:
        raise ApiError(400, f"at most {MEAL_WINDOWS_MAX} meal windows")
    windows = []
    for w in value:
        name = str(w.get("name") or "").strip()
        if not 1 <= len(name) <= MEAL_NAME_MAX:
            raise ApiError(400, f"every meal window needs a name of 1-{MEAL_NAME_MAX} characters")
        start, end = w.get("start"), w.get("end")
        if not all(isinstance(t, str) and HHMM.fullmatch(t) for t in (start, end)):
            raise ApiError(400, "start and end must be HH:MM, 00:00 to 23:59")
        if start >= end:
            raise ApiError(400, "a meal window must end after it starts, within the day")
        windows.append({"name": name, "start": start, "end": end})
    if len({w["name"].casefold() for w in windows}) < len(windows):
        raise ApiError(400, "meal window names must differ")
    windows.sort(key=lambda w: w["start"])
    if any(a["end"] > b["start"] for a, b in zip(windows, windows[1:])):
        raise ApiError(400, "meal windows can't overlap")
    return windows


def _whole(value, field: str, low: int, high: int) -> int:
    """A whole number from low to high; JSON true/false and decimals are refused."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiError(400, f"{field} must be a whole number from {low} to {high}")
    return value


def _offset(value, field: str):
    if value is None:
        return None
    if not isinstance(value, int) or abs(value) > 18 * 3600:
        raise ApiError(400, f"{field} must be seconds from UTC")
    return value


def _number(s: dict, field: str, kind: str):
    value = s.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(400, f"{kind} sample needs a numeric {field}")
    return value


def _minutes(start: datetime, end: datetime) -> float:
    return round((end - start).total_seconds() / 60, 1)


def _list(s: dict, field: str, kind: str) -> list:
    items = s.get(field)
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ApiError(400, f"{kind} sample needs a list of objects in {field}")
    return items


def _heart_rate(s, start, end):
    """value: mean bpm over the record; detail keeps every beat-rate reading."""
    series = [{"time": _utc_text(_time(p.get("time"), "series time")), "bpm": _number(p, "bpm", "heart_rate")}
              for p in _list(s, "series", "heart_rate")]
    if not series:
        raise ApiError(400, "heart_rate sample needs at least one reading in series")
    return round(sum(p["bpm"] for p in series) / len(series), 1), {"series": series}


def _sleep(s, start, end):
    """value: minutes from session start to end; detail keeps the stages (awake, light, deep, rem, ...)."""
    stages = [{"start": _utc_text(_time(p.get("start"), "stage start")),
               "end": _utc_text(_time(p.get("end"), "stage end")),
               "stage": str(p.get("stage", "unknown"))} for p in _list(s, "stages", "sleep")]
    return _minutes(start, end), {"stages": stages}


def _exercise(s, start, end):
    """value: minutes; detail keeps Health Connect's exercise type code."""
    return _minutes(start, end), {"exercise_type": int(_number(s, "exercise_type", "exercise"))}


INTERVAL, INSTANT = "interval", "instant"

# Sample type -> (interval records need `end`, instant ones must not have one; reader giving value and detail).
TYPES = {
    "steps": (INTERVAL, lambda s, a, b: (_number(s, "count", "steps"), None)),
    "heart_rate": (INTERVAL, _heart_rate),
    "resting_heart_rate": (INSTANT, lambda s, a, b: (_number(s, "bpm", "resting_heart_rate"), None)),
    "hrv": (INSTANT, lambda s, a, b: (_number(s, "rmssd_ms", "hrv"), None)),
    "sleep": (INTERVAL, _sleep),
    "exercise": (INTERVAL, _exercise),
    "calories_burned": (INTERVAL, lambda s, a, b: (_number(s, "kcal", "calories_burned"), None)),
    "blood_glucose": (INSTANT, lambda s, a, b: (_number(s, "mg_dl", "blood_glucose"), None)),
}


def _sample_row(s, now: datetime) -> tuple:
    if not isinstance(s, dict):
        raise ApiError(400, "each sample must be an object")
    kind = s.get("type")
    if kind not in TYPES:
        raise ApiError(400, f"unknown sample type: {kind!r}")
    shape, read = TYPES[kind]
    source = s.get("source")
    if not source or not isinstance(source, str):
        raise ApiError(400, "sample needs a source app")
    start = _time(s.get("start"), "start")
    end = _time(s["end"], "end") if s.get("end") is not None else None
    if shape == INTERVAL and (end is None or end < start):
        raise ApiError(400, f"{kind} sample needs an end no earlier than its start")
    if shape == INSTANT and end is not None:
        raise ApiError(400, f"{kind} sample is a single moment: send start only")
    value, detail = read(s, start, end)
    start_text = _utc_text(start)
    record_id = str(s["id"]) if s.get("id") else None
    key = record_id or f"{source}|{kind}|{start_text}"
    return (key, record_id, kind, source, start_text, _utc_text(end) if end else None,
            _offset(s.get("start_offset"), "start_offset"), _offset(s.get("end_offset"), "end_offset"),
            value, _utc_text(now), json.dumps(detail) if detail is not None else None)


def _zone(name) -> ZoneInfo:
    try:
        return ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError):
        raise ApiError(400, "zone must be an IANA time zone such as America/Chicago")


def _json(body: bytes) -> dict:
    try:
        value = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(400, "body is not JSON")
    if not isinstance(value, dict):
        raise ApiError(400, "body must be a JSON object")
    return value


MAX_BODY = 10 * 1024 * 1024


def make_http_server(coach: Coach, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _serve(self):
            if (self.command, urlsplit(self.path).path) == ("GET", "/events"):
                return self._stream()
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                status, payload = 413, {"error": "body too large"}
            else:
                status, payload = coach.handle(self.command, self.path, self.headers, self.rfile.read(length))
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _stream(self):
            try:
                events = coach.events(self.headers)
            except ApiError as e:
                data = json.dumps({"error": e.message}).encode()
                self.send_response(e.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                for chunk in events:
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, sqlite3.ProgrammingError):
                # The phone went away (it reconnects), or the server is shutting down.
                pass
            finally:
                events.close()

        do_GET = do_POST = do_PUT = do_DELETE = _serve

        def log_message(self, fmt, *args):
            # Silent: request lines carry no health data, but there's nothing useful to log either.
            pass

    return ThreadingHTTPServer((host, port), Handler)
