"""Coach server: a few circles, SQLite, JSON over HTTP. It is reachable only through the
HTTPS proxy beside it.

`Coach` is the server: who is calling, which circle they ask about and what they may do there. `CircleCoach` is the
coach for one circle: every route, prompt and report, on that circle's data only. Both are driven by an injectable
clock; `make_http_server` puts them on a socket.
"""
import base64
import binascii
import ipaddress
import json
import math
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO, Callable, Iterator
from urllib.parse import parse_qs, unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from coach import consent, engine, phones, tone, weekly
from coach import glucose as metrics
from coach.access import Access, about, is_private
from coach.alert_pages import ALERT_ROUTES, cards
from coach.alerts import BACK, OFFLINE, TITLE, Alerts
from coach.app_release import MOVED_KEYS, AppReleases, Release
from coach.blood_pressure import BloodPressure
from coach.blood_pressure_pages import BLOOD_PRESSURE_ROUTES
from coach.copy_pages import COPY_ROUTES
from coach.devices import Devices, device_type, timing
from coach.errors import ApiError
from coach.export import Export
from coach.first_up import FirstUp
from coach.first_up_pages import FIRST_UP_ROUTES
from coach.github import IssueError
from coach.lab_pages import LAB_ROUTES
from coach.labs import Labs
from coach.limits import GuessLimit, TooManyGuesses
from coach.local_time import Apart, days_apart, is_same_now
from coach.measuring import Measuring
from coach.medication import Medication
from coach.medicine_pages import MEDICINE_ROUTES
from coach.medicines import EVERY_DAY, PHONE_SILENT, STEPS
from coach.missing_sleep import MissingSleep
from coach.silent_device import SilentDevice
from coach.model import MealItem, MedicineLabel, ModelClient, ModelError, Revision
from coach.moving import NUMBERS, Moves
from coach.notifications_off import NotificationsOff
from coach.notifications_off_pages import NOTIFICATIONS_OFF_ROUTES
from coach.nudge_pages import NUDGE_ROUTES
from coach.overview import Overview
from coach.overview_pages import OVERVIEW_ROUTES
from coach.push import Gone, PushError
from coach.schema import CONFIRM_BIRTH_YEAR, HOMES, MODULES, NEW_BLOOD_PRESSURE, NEW_MEDICATION, PAIR, SIGN_IN, UNNAMED, utc_text
from coach.spending import Costs
from coach.speech import SpeechClient, cost, reading_in
from coach.store import ADMIN, CARES, CHANGES, OWNER, OWNS, VIEWS, Caregiver, CircleData, Store, hashed as _hash
from coach.suggest import CONDITIONS, GLUCOSE_SENSOR, REASONS, Feature, feature
from coach.turning_off import TurningOff
from coach.web import FORM_MAX, PEOPLE_ROUTES, Web
from coach.weights import WEIGHT_KG, Weight, Weights

PAIRING_CODE_LIFETIME = timedelta(minutes=10)
SIGN_IN_LINK_LIFETIME = timedelta(hours=48)
# Likewise of one to the app.
APP_LINK_LIFETIME = timedelta(hours=48)

# Budget: target = the day's burn - deficit, never below the floor. Burn is the calories measured for the day so far
# plus the rest of the day at the profile's rate; without any fresh enough, Mifflin-St Jeor x activity factor.
# Deficit, floor and factor are settings (GET/PUT /settings/budget); these are the defaults and the safe bounds.
BUDGET_DEFAULTS = {"deficit": 500, "floor": 1500, "activity_factor": 1.2}
# Settings outside these are refused: the deficit tops out at 1,000 kcal and the floor at 1,000-3,000 kcal.
# Field -> (reader, low, high).
BUDGET_BOUNDS = {
    "deficit": (lambda p, f, lo, hi: _whole(p[f], f, lo, hi), 0, 1000),
    "floor": (lambda p, f, lo, hi: _whole(p[f], f, lo, hi), 1000, 3000),
    "activity_factor": (lambda p, f, lo, hi: float(_bounded(p, f, lo, hi)), 1.0, 2.0),
}
# What the user says an estimate got wrong: the longest note, and how many of a meal's (the latest) are kept.
MEAL_NOTE_MAX = 500
MEAL_NOTES_KEPT = 10
# The calories a meal's item can have, and the longest answer to "who is with you?".
ITEM_KCAL = (0, 5000)
# A whole meal's total, logged or corrected: the app may send the total of any earlier meal, so both take the same.
MEAL_KCAL = (0, 10_000)
# What a meal is called whose calories were typed for a photo without words. It says nothing, so "same again" doesn't offer it.
PHOTO = "Photo"
PRESENT_MAX = 100
# The status for a circle whose owner hasn't agreed yet: one of its own, so the app can tell.
NOT_AGREED = 428
# A meal by its id, unless it was deleted; and what a deleted one loses.
LIVE_MEAL = "id = ? AND deleted_at IS NULL"
MEAL_CONTENT = ("eaten_utc", "eaten_offset", "caption", "items", "total_kcal", "created_at", "notes", "not_eaten", "changed_at", "estimate_id")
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
BUG_COLUMNS = "id, title, created_utc, issue_number, issue_url, error"
BUG_LABELS = ["bug", "needs-triage"]
NO_GITHUB = "no GitHub token on the server yet (server/cloud.sh set-github-token)"
# The record of settings changes: how many GET /settings/changes answers, and the settings it says only have changed.
CHANGES_LIST = 100
UNSAID_SETTINGS = {"profile", "conditions"}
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
# How many walk reminders a day the user can set.
WALK_TIMES_MAX = 8
# An app token a phone makes itself, as the server makes them.
PHONE_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
HHMM = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
AGES = (18, 110)
# How far back GET /weights reaches.
WEIGHTS_DAYS_MAX = 366
KG_PER_LB = 0.45359237
# How old an unlock the phone reports may be, and how long notifications are kept.
UNLOCK_MAX_AGE = timedelta(days=2)
NOTIFICATIONS_KEPT = timedelta(days=90)
# The stream sends a comment this often when there is nothing else, so the phone can tell a dead connection.
STREAM_HEARTBEAT = 30.0
# A phone uploads about every 15 minutes: after GAP without anything it may have missed some. Once back, it has CATCH_UP to send them.
GAP, CATCH_UP = timedelta(minutes=45), timedelta(minutes=15)
# How long after a phone that was silent for PHONE_SILENT is back a watch or band may take to send what it kept: a guess.
DEVICE_CATCH_UP = timedelta(hours=2)

class Coach:
    def __init__(self, db_path: Path, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 model: ModelClient | None = None, timer: Callable[[], float] = time.monotonic,
                 rules=None, heartbeat: float = STREAM_HEARTBEAT, issues=None, push=None, url: str | None = None,
                 revision: str = "unknown", hosting_usd: float = 0, web_push=None,
                 speech: SpeechClient | None = None):
        self.clock = clock
        # Writes down what owners say (coach.openai.OpenAI); None until the server has a key.
        self.speech = speech
        # The commit this code was deployed from (the REVISION file deploys write); "unknown" without one.
        self.revision = revision
        # Files bug reports as GitHub issues (coach.github.GitHub); None until the server has a token.
        self.issues = issues
        # Tells the admin's phone that someone wants a sign-in link (coach.ntfy.Ntfy); None until the server has a topic.
        self.push = push
        # Sends caregivers' alerts to their browsers (coach.push.WebPush); None where the pages aren't on HTTPS, which it needs.
        self.web_push = web_push
        self._pushed = set()  # (message, browser) sent, while another of that person's browsers is still to be tried
        # Where the web pages are, as sign-in links say it ("http://host:port"); None: wherever the admin has them open.
        self.url = url
        # One filing at a time, so a report sent from the app while the retry runs isn't filed twice.
        self.filing = threading.Lock()
        # This month's running costs, as last checked; `hosting_usd` is the server's own, a month.
        self.costs = Costs(hosting_usd)
        self._costs_told = None  # the month the admin was told in
        self._costs_message_due = False  # the phone message about it hasn't been sent yet
        self.model = model
        self.timer = timer
        # The coach's rules; tests swap in their own.
        self.rules = list(engine.RULES if rules is None else rules)
        self.heartbeat = heartbeat
        # Notified whenever a notification is stored, so open streams send it at once.
        self.new = threading.Condition()
        self.closed = False
        self.store = Store(db_path, clock())
        # Who joins and leaves the circles.
        self.access = Access(self)
        # Owners moving to a new phone.
        self.moves = Moves(self)
        # The build of the app that phones update to, kept beside the database so a deploy doesn't remove it.
        self.app = AppReleases(db_path.parent / "app")
        # Each its own count: wrong codes to move don't stop a phone from pairing.
        self._guesses, self._scans = GuessLimit(clock), GuessLimit(clock)
        self._circles = {}
        self._circles_lock = threading.Lock()

    def close(self) -> None:
        with self.new:
            self.closed = True
            self.new.notify_all()
        self.store.close()

    # Circles --------------------------------------------------------------------------

    def new_circle(self, owner_name: str = UNNAMED, owner: int | None = None) -> int:
        """Makes a circle for `owner`, or a new person; returns its id. The database starts with one, whose owner is the
        admin."""
        return self.store.add_circle(self.clock(), owner_name, owner)

    def new_person(self, account_name: str, admin: bool = False) -> int:
        """Someone with no circle of their own; returns their person id. `admin`: they run the server."""
        return self.store.add_person(account_name, admin)

    def add_caregiver(self, circle: int, person: int, name: str, primary: bool = False,
                      owner_alias: str | None = None) -> None:
        """Gives a person a place in a circle, which calls them `name`; `owner_alias` is what they call its owner. They
        see nothing until the owner allows them (`allow_caregiver`)."""
        self.store.add_caregiver(circle, person, name, self.clock(), primary, owner_alias)

    def allow_caregiver(self, circle: int, person: int) -> None:
        """Lets them in. `Access.let_in` does it and tells whoever has to know."""
        self.store.allow(circle, person, self.clock())

    def circle(self, circle_id: int | None = None) -> "CircleCoach":
        """The coach for one circle, by default the first. KeyError if there is no such circle."""
        with self._circles_lock:
            if circle_id not in self._circles:
                owners = dict(self.store.circles())
                circle_id = min(owners) if circle_id is None else circle_id
                if circle_id not in self._circles:
                    self._circles[circle_id] = CircleCoach(self, CircleData(self.store, circle_id, owners[circle_id]))
            return self._circles[circle_id]

    def tick(self) -> list[dict]:
        """Runs the coach engine once for every circle; answers what was sent. The scheduler calls this every minute."""
        self.store.housekeeping(self.clock())
        for circle_id in self.store.to_delete(self.clock()):
            try:
                self._delete(circle_id)
            except Exception as e:
                print(f"deleting a circle failed: {e!r}", flush=True)
        sent = []
        for circle_id, _ in self.store.circles():
            try:
                sent += self.circle(circle_id).tick()
            except Exception as e:
                # The other circles still get their prompts; the next tick tries this one again.
                print(f"engine tick failed: {e!r}", flush=True)
        return sent

    def _delete(self, circle_id: int) -> None:
        """Deletes a circle that has been off for long enough."""
        if not self.store.delete_circle(circle_id, self.clock()):
            return
        with self._circles_lock:
            # Its id may be used again.
            self._circles.pop(circle_id, None)
        self._end_unpaired_streams()
        self.store.compact()

    def send_pushes(self) -> None:
        """Sends the alerts waiting for someone's browser. Called every few seconds: one no push service took is tried again until
        it expires. One that is no longer worth sending isn't."""
        if self.web_push is None:
            return
        waiting = self.store.alerts_to_push(self.clock())
        self._pushed &= {(message, endpoint) for message, *_, endpoint in waiting}
        done, failed = set(), set()
        for message, circle, person, key, endpoint in waiting:
            if not self.circle(circle).alerts.is_waiting(key, person):
                continue
            try:
                if (message, endpoint) not in self._pushed:
                    self.web_push.send(endpoint)
                    self._pushed.add((message, endpoint))
                done.add(message)
            except Gone:
                self.store.unsubscribe(endpoint)
            except PushError as e:
                failed.add(message)
                print(f"alert not sent yet: {e}", flush=True)
        for message in done - failed:
            self.store.pushed(message, self.clock())

    def file_bugs(self) -> None:
        """Files every report not yet filed. The bug filer calls this; a new report is tried at once."""
        for circle_id, _ in self.store.circles():
            try:
                self.circle(circle_id).file_bugs()
            except Exception as e:
                # The other circles' are still filed; the next round tries these again.
                print(f"filing bug reports failed: {e!r}", flush=True)

    # Operator side (run on the server) -------------------------------------------------

    def new_pairing_code(self, read_only: bool = False, circle: int | None = None, person: int | None = None) -> str:
        """A one-time code for the app's pairing screen, valid for PAIRING_CODE_LIFETIME, for `person`, or for the owner
        of `circle` (default the first). `read_only`: it pairs a token that can only read, which only an admin with a
        circle of their own can have (ValueError; see `phone` in coach/schema.py)."""
        person = self.circle(circle).data.owner_id if person is None else person
        if read_only and not self._may_read_only(person, self.store.own_circle(person)):
            raise ValueError("a read-only token is for the admin's own circle")
        code = f"{secrets.randbelow(10**8):08d}"
        self.store.add_code(PAIR, _hash(code), person, self.clock() + PAIRING_CODE_LIFETIME, read_only)
        return code

    def new_sign_in_link(self, person: int) -> str:
        """The secret of a link that signs `person` in, once, within SIGN_IN_LINK_LIFETIME: `/in/<secret>`."""
        secret = secrets.token_urlsafe(32)
        self.store.add_code(SIGN_IN, _hash(secret), person, self.clock() + SIGN_IN_LINK_LIFETIME)
        return secret

    def new_app_link(self) -> str:
        """The secret of a link to the page with the app, `/start/<secret>`. It works as often as needed within APP_LINK_LIFETIME: it gives
        the app and nothing else, and a download that stops half way is started again."""
        secret = secrets.token_urlsafe(32)
        self.store.add_app_link(_hash(secret), self.clock() + APP_LINK_LIFETIME)
        return secret

    def is_app_link(self, secret: str) -> bool:
        return self.store.has_app_link(_hash(secret), self.clock())

    def reset_authenticator(self) -> str:
        """The way back in for an admin who lost their authenticator: signs them out everywhere, and answers a new link's
        secret, which sets up a new one."""
        admin = self.store.admin()
        self.store.reset_totp(admin)
        return self.new_sign_in_link(admin)

    def tell_admin(self) -> None:
        """Tells the admin's phone that someone asks for a sign-in link. Never who, nor a link: anyone who knows the topic
        can read it. An exception if it can't be sent; its message may name the topic."""
        if self.push is not None:
            self.push.send("Family coach", "Someone is asking to sign in.")

    def check_spending(self) -> None:
        """Asks what AI cost this month, and tells the admin, once a month, when it and hosting near the ceiling: a to-do
        in their app and a message to their phone. The admin page shows it from then on."""
        try:
            self.costs = Costs(self.costs.hosting, (self.model.spent_this_month() if self.model else 0.0) + self.store.speech_cost(self._month()))
        except ModelError as e:
            print(f"running costs: {e}", flush=True)
            return
        month = self._month()
        if not self.costs.near_ceiling:
            self._costs_message_due = False
        elif self._costs_told != month:
            self._costs_told, self._costs_message_due = month, self._add_costs_to_do(month)
        if self._costs_message_due and self.push is not None:
            try:
                self.push.send("Family coach", f"{self.costs.title}.")
                self._costs_message_due = False
            except Exception as e:
                # Tried again at the next check. The kind only: the message may name the topic, which is a secret.
                print(f"running costs: ntfy didn't take the message ({type(e).__name__})", flush=True)

    def _month(self) -> str:
        """The month costs count in now, "2026-12"."""
        return self.clock().astimezone(timezone.utc).strftime("%Y-%m")

    def write_down(self, recording: bytes) -> str:
        """The words in a recording, which is then forgotten. Counted before it is sent: one whose answer is lost may be paid for too. Call
        through `CircleCoach.words_in`, which asks for the owner's yes. ApiError if it can't be."""
        if self.speech is None:
            raise ApiError(503, "no transcription configured on the server (OPENAI_API_KEY)")
        self.store.add_speech_cost(self._month(), cost(recording))
        try:
            return self.speech.write_down(recording)
        except ModelError as e:
            print(f"speech: failed: {e}", flush=True)
            raise ApiError(502, "what you said couldn't be written down") from None

    def _add_costs_to_do(self, month: str) -> bool:
        """The admin's to-do about this month's costs. False if it was there: they were told before a restart. Before the
        admin agreed, or without a circle of their own, nothing is stored, so then a restart tells them again."""
        own = self.store.own_circle(self.store.admin())
        if own is None:
            return True
        circle = self.circle(own).data
        return not circle.agreed or circle.add(
            "to_do", "IGNORE", id=f"running-costs-{month}", title=self.costs.title, due_utc=utc_text(self.clock()),
            body=f"{self.costs.breakdown}. The activity pages of OpenRouter and OpenAI show what the AI was used for.") is not None

    def _may_read_only(self, person: int, circle: int | None) -> bool:
        """Whether a read-only token of this person reaches this circle: only the admin's own."""
        return circle is not None and {OWNER, ADMIN} <= self.store.roles(person, circle)

    def send_test(self) -> dict:
        """A test notification to the first circle's owner, to check that messages reach the phone.
        ValueError if they haven't agreed to anything being stored yet."""
        if not self.circle().data.agreed:
            raise ValueError("the owner hasn't agreed yet")
        return self.circle().send_test()

    # API ------------------------------------------------------------------------------

    def handle(self, method: str, target: str, headers, body: bytes, caller: str = "") -> tuple[int, object]:
        """Dispatches one request; returns (status, JSON-able body). `caller`: the address it came from.

        A path alone is about the caller's own circle; `/circles/<id>` before it names another they are in."""
        url = urlsplit(target)
        try:
            if (method, url.path) == ("POST", "/pair"):
                return 200, self._pair(_json(body), caller)
            if (method, url.path) == ("POST", "/phone/move/scan"):
                return 200, self._scan(_json(body), caller)
            phone, person, read_only = self._authenticate(headers)
            if read_only and method != "GET":
                raise ApiError(403, "this token can only read")
            if (method, url.path) == ("GET", "/app"):
                # For every paired phone, whatever circles its person is in: it says nothing about any of them. The
                # admin's gets builds on trial too.
                latest = self.app.latest(trials=self.store.is_admin(person))
                return 200, {"latest": latest.for_phones() if latest else None}
            if (method, url.path) == ("GET", "/alerts") and not read_only:
                # An older app would offer the answers to missed medicines for a kind it doesn't know.
                shows = parse_qs(url.query).get("shows", [""])[-1].split(",")
                return 200, {"alerts": [{**a, **_said_in_app(a)} for a in self.alerts_for(person, with_back=True) if a["kind"] not in (OFFLINE, BACK) or a["kind"] in shows]}
            named = re.fullmatch(r"/circles/([0-9]{1,18})(/.*)", url.path)
            circle_id, path = (int(named[1]), named[2]) if named else (self.store.own_circle(person), url.path)
            for route_method, pattern, who, answer in ROUTES:
                # `<id>` is whatever is there; the route decides whether it names anything.
                match = method == route_method and re.fullmatch(pattern.replace("<id>", "(.*)"), path)
                if match:
                    roles = self._allowed(person, read_only, circle_id, who)
                    if path not in BEFORE_AGREEING and not (path in WHILE_OFF and self.store.off_since(circle_id)):
                        self._check_agreed(circle_id)
                    query = {k: v[-1] for k, v in parse_qs(url.query).items()}
                    return 200, answer(self.circle(circle_id),
                                       Request(query, body, match[1] if match.groups() else None, OWNER in roles, person, phone))
            raise ApiError(404, "not found")
        except ApiError as e:
            return e.status, {"error": e.message}

    def alerts_for(self, person: int, with_back: bool = False) -> list[dict]:
        """The open alerts about anyone a person is a caregiver for (`Alerts.shown_to`). `with_back`: also whose phone is back; "Your people" has
        that among what they were told."""
        circles = [c for c in (self.circle(c) for c, _, own in self.store.places(person) if not own) if c.data.agreed]
        return [alert for c in circles for alert in (*c.alerts.open_for(person), c.alerts.back_for(person) if with_back else None) if alert]

    def _allowed(self, person: int, read_only: bool, circle_id: int | None, who: frozenset[str]) -> frozenset[str]:
        """The person's roles in a circle, once one of them is among `who` may use the route. ApiError(404) for someone
        with no role, whether or not the circle exists; ApiError(403) for one whose role isn't enough."""
        if circle_id is None:
            raise ApiError(404, "you have no circle of your own")
        roles = self.store.roles(person, circle_id)
        if not roles or read_only and not self._may_read_only(person, circle_id):
            raise ApiError(404, "no such circle")
        if not roles & who:
            raise ApiError(403, "you can't do this in this circle")
        return roles

    def _check_agreed(self, circle_id: int) -> None:
        if not self.circle(circle_id).data.agreed:
            raise ApiError(NOT_AGREED, "coach is turned off" if self.store.off_since(circle_id) else "the owner hasn't agreed to this yet")

    def events(self, headers) -> Iterator[bytes]:
        """The notification stream (server-sent events), for GET /events: see CircleCoach.events. Only a person's own
        circle has one, and it ends when their phone is unpaired. ApiError as in `handle`."""
        token, person, read_only = self._authenticate(headers)
        if read_only:
            raise ApiError(403, "this token can only read")
        circle_id = self.store.own_circle(person)
        self._allowed(person, read_only, circle_id, OWNS)
        # Turned off, it carries only that the data is about to be deleted, and alerts about whom the owner cares for.
        if self.store.off_since(circle_id) is None:
            self._check_agreed(circle_id)
        return self.circle(circle_id).events(headers.get("Last-Event-ID"), lambda: self.store.phone(token) is not None)

    def app_build(self, headers, move: str | None = None, link: str | None = None) -> tuple[Release, BinaryIO]:
        """The published build of the app and its open APK, for a paired phone, or for whoever has the code of a `move` under
        way or the admin's `link` to the app; ApiError(404) with nothing published."""
        if move is None and link is None:
            trials = self.store.is_admin(self._authenticate(headers)[1])
        elif self.moves.is_open(move) if link is None else self.is_app_link(link):
            trials = False  # a new phone: once it is paired, the admin's updates itself to the one on trial
        else:
            raise ApiError(404, "not found")
        build = self.app.open(trials)
        if build is None:
            raise ApiError(404, "no version of the app is published")
        return build

    def _pair(self, payload: dict, caller: str) -> dict:
        code = str(payload.get("code", "")).strip()
        token = secrets.token_urlsafe(32)
        if not _guess(self._guesses, caller, lambda: self.store.pair(_hash(code), _hash(token), self.clock())):
            raise ApiError(403, "pairing code is wrong, used or expired")
        self._end_unpaired_streams()
        return {"token": token}

    def _scan(self, payload: dict, caller: str) -> dict:
        """A new phone scanned the code on the old one, and asks again until it is paired: the number to show, null from then
        on. `token`: the new phone's own, which works once its number is picked."""
        code, token = str(payload.get("code", "")), str(payload.get("token", ""))
        if not PHONE_TOKEN.fullmatch(token):
            raise ApiError(400, "token must be 32 random bytes, base64url")
        number = None

        def right() -> bool:
            nonlocal number
            number = self.moves.scan(code, token)
            # In this order: a pick in between leaves it paired.
            return number is not None or self.store.phone(_hash(token)) is not None

        if not _guess(self._scans, caller, right):
            raise ApiError(410, "this move was cancelled or took too long")
        return {"number": number}

    def replace_phone(self, person: int, token_hash: str) -> None:
        """An owner moved to a new phone by themselves: it is paired, the old one unpaired, and those who should know told."""
        with self.store.transaction():
            self.store.replace_phone(person, token_hash, self.clock())
            self.access.phone_moved(self.store.own_circle(person))
        self._end_unpaired_streams()

    def unpair(self, phone_id: int) -> None:
        self.store.unpair(phone_id, self.clock())
        self._end_unpaired_streams()

    def _end_unpaired_streams(self) -> None:
        """An open stream to a phone just unpaired ends now, not at its next message."""
        with self.new:
            self.new.notify_all()

    def refused(self, headers) -> ApiError | None:
        """Why a request without a paired phone's token gets no further; None with one."""
        try:
            self._authenticate(headers)
        except ApiError as e:
            return e

    def _authenticate(self, headers) -> tuple[str, int, bool]:
        """A request's token (its hash), whose it is, and whether it is read-only. ApiError(401) without a token of a
        paired phone."""
        auth = headers.get("Authorization") or ""
        token = _hash(auth.removeprefix("Bearer ").strip()) if auth.startswith("Bearer ") else ""
        found = self.store.phone(token)
        if not found:
            raise ApiError(401, "missing or unknown app token")
        return token, *found


class CircleCoach:
    """The coach for one circle: its owner's data (`data`), prompts and settings. Nothing here can reach another's."""

    def __init__(self, server: Coach, data: CircleData):
        self.data = data
        self.clock = server.clock
        self._server = server
        # One engine run at a time: the scheduler and an upload could otherwise both send the same prompt.
        self._ticking = threading.Lock()
        # The new estimates the model is making now, by meal and the phone's id for the request: one sent again meanwhile isn't made twice.
        self._estimating, self._estimating_lock = set(), threading.Lock()
        self._tone_logged = set()
        # Model-written text by message key (None: the model failed, use the template), so a message held back by the
        # cap doesn't ask the model again every tick.
        self._written = {}
        # When the phone was last in touch, since when without a gap over GAP, and when it was last found in another time zone. Not kept:
        # after a restart the phone connects again.
        self._touched_at = self._back_at = self._zone_changed_at = None
        # Since when this server has listened for the phone.
        self._listening_since = server.clock()
        self.medication = Medication(self, server)
        self.devices = Devices(self)
        self.first_up = FirstUp(self)
        self.missing_sleep = MissingSleep(self)
        self.blood_pressure = BloodPressure(self, server.clock)
        self.silent_device = SilentDevice(self)
        self.notifications_off = NotificationsOff(self, server.store)
        self.measuring = Measuring(self, server.clock)
        self.weights = Weights(self, server.clock)
        self.alerts = Alerts(self, server)
        self.labs = Labs(self.data, server.clock)
        self.turning_off = TurningOff(self, server)
        self.export = Export(self, server.clock)
        self.overview = Overview(self)

    @property
    def zone(self) -> ZoneInfo:
        """Where the owner is."""
        return _zone(self.data.time_zone)

    @property
    def is_zone_known(self) -> bool:
        """Whether the owner's phone has said where they are; it is UTC until then."""
        return self.data.time_zone != "UTC" or self.data.about("last_upload_at") is not None

    def apart(self, reader: int) -> Apart:
        """The owner's clock next to a reader's (#93). Someone who hasn't said where they are may be anywhere, so then it isn't the same."""
        now, zone = self.clock(), self.data.time_zone
        if reader == self.data.owner_id or not self.is_zone_known:
            return Apart(True, False, now.astimezone(self.zone))
        own = self._server.store.own_time(reader)
        is_same = own.is_known and is_same_now(zone, own.zone, now)
        return Apart(is_same, not own.is_known or days_apart(zone, own.zone, now) != 0, now.astimezone(self.zone))

    def heard_at(self) -> datetime | None:
        """When the owner's phone was last in touch: connected, or sending something."""
        uploaded = self.data.about("last_upload_at")
        return max([at for at in (self._touched_at, self._server.store.doses_synced_at(self.data.owner_id),
                                  datetime.fromisoformat(uploaded) if uploaded else None) if at], default=None)

    def silent_since(self) -> datetime | None:
        """Since when the owner's phone hasn't been in touch, in any way, if that is long; else None, as for one that never was."""
        heard = self.heard_at()
        return heard if heard and self.clock() - heard >= PHONE_SILENT else None

    @property
    def has_listened(self) -> bool:
        """Whether this server has run for long enough that a phone which could reach it would have: silence from before that may be its own."""
        return self.clock() - self._listening_since >= CATCH_UP

    def _touch(self) -> None:
        """The phone is in touch now."""
        now = self.clock()
        if self._touched_at is None or now - self._touched_at > GAP:
            if self.silent_since():
                self.data.set_about("phone_back_at", utc_text(now))
            self._back_at = now
        self._touched_at = now

    @property
    def is_in_touch(self) -> bool:
        """Whether the owner's phone is in touch, and has been for long enough that a watch or band that sends nothing is what is wrong."""
        back = self.data.about("phone_back_at")
        return (self.heard_at() is not None and self.silent_since() is None
                and (back is None or self.clock() - datetime.fromisoformat(back) >= DEVICE_CATCH_UP))

    @property
    def is_heard(self) -> bool:
        """Whether the owner's phone is in touch, and has been for long enough to send what it had, so that no sign from it means there
        was none."""
        now = self.clock()
        return self._touched_at is not None and now - self._touched_at <= GAP and now - self._back_at >= CATCH_UP

    @property
    def here_since(self) -> datetime | None:
        """Since when the days are counted where the owner is now, if that changed lately: a morning elsewhere was another day's."""
        return self._zone_changed_at

    def is_quiet(self, now: datetime) -> bool:
        """Whether it is in the owner's quiet hours."""
        return self._server.store.preferences(self.data.owner_id).is_quiet(now)

    def caregivers(self) -> list[Caregiver]:
        """Those who can see the circle now."""
        return [c for c in self._server.store.caregivers(self.data.circle_id) if c.is_allowed]

    def alert_from(self, circle: int, key: str) -> None:
        """Tells this circle's owner, on their phone, about an alert in one they are a caregiver in. It doesn't say what about:
        that is the other circle's. Also while their own is turned off: they are still a caregiver."""
        if self.data.agreed or self.turning_off.since:
            self._send(engine.Candidate("alert", f"elsewhere:{circle}:{key}", TITLE, "Open the coach to see it."))

    def send_test(self) -> dict:
        """A test notification, to check that messages reach the phone. Outside the engine and its daily cap."""
        return self._send(self._tone_checked(engine.Candidate("test", None, "Test from the coach",
                                           "Notifications reach this phone. Nothing to do.", "home")))

    # Consent --------------------------------------------------------------------------

    def _consent(self) -> dict:
        """The questions with the owner's answers (null: not asked yet), who can see the data, the privacy notice, and whether coach
        is turned off (`TurningOff.state`). `circle` tells the phone, paired again, whether it is still the same owner's."""
        return {
            "circle": self._server.store.circle_name(self.data.circle_id),
            **self.turning_off.state(),
            "agreed": self.data.agreed,
            "questions": [{
                "about": q.about, "version": q.version, "name": q.name, "required": q.is_required,
                "answer": self.data.consent(q.about),
                "screens": [{"title": s.title, "text": list(s.text), "if_no": s.if_no, "lists_people": s.lists_people}
                            for s in q.screens],
            } for q in consent.QUESTIONS],
            "people": self.data.people(),
            "notice": [{"heading": p.heading, "text": list(p.text), "points": list(p.points)} for p in consent.NOTICE],
        }

    def answer_consent(self, payload: dict) -> dict:
        """Stores the owner's answers. The first time they come all together, at "I agree", with who was `present` and the
        `people` they were shown, and the required ones must be yes: until then nothing is stored. Later, any choice on its own. Nothing changes on an
        error."""
        answers = payload.get("answers")
        well_formed = lambda a: (isinstance(a, dict) and isinstance(a.get("about"), str) and a["about"] in consent.VERSIONS
                                 and isinstance(a.get("agreed"), bool))
        if not isinstance(answers, list) or not answers or not all(map(well_formed, answers)):
            raise ApiError(400, "answers must be a list of {about, agreed, version}")
        said = {a["about"]: a for a in answers}
        if any(not said[about]["agreed"] for about in consent.REQUIRED & set(said)):
            raise ApiError(400, "the app can't work without this")
        present = payload.get("present")
        present = present.strip() if isinstance(present, str) else ""
        if len(present) > PRESENT_MAX:
            raise ApiError(400, f"present must be at most {PRESENT_MAX} characters")
        with self.data.transaction():
            if self.turning_off.since:
                raise ApiError(409, "coach is turned off")
            if not self.data.agreed:
                if set(said) != set(consent.VERSIONS):
                    raise ApiError(400, "every question needs an answer")
                if not present:
                    raise ApiError(400, "say who is with you, or nobody")
                if payload.get("people") != self.data.people():
                    raise ApiError(409, "who can see it has changed: read it again")
            for about, a in said.items():
                # A yes can always be taken back, whatever the text says by now.
                if a.get("version") != consent.VERSIONS[about] and (a["agreed"] or not self.data.consent(about)):
                    raise ApiError(409, "the question has changed: read it again")
                self.data.record_consent(about, a["agreed"], consent.VERSIONS[about], present, self.clock())
        self.medication.changed()
        return self._consent()

    def model_if_agreed(self) -> ModelClient | None:
        """The model client, None if the server has none. ApiError(403) unless the owner said yes to AI reading their
        photos and writing their messages. The only way to the model, so each call asks again."""
        if not self.data.consent(consent.AI_PHOTOS):
            raise ApiError(403, "AI is off for photos and messages: type the calories, or turn it on under Privacy")
        return self._server.model

    # What the owner says ----------------------------------------------------------------

    @property
    def can_speak(self) -> bool:
        """Whether the owner can say things to the app: they said yes to it, and the server can have it written down."""
        return self._server.speech is not None and bool(self.data.consent(consent.AI_SPEECH))

    def words_in(self, recording: bytes) -> str:
        """What the owner says in a recording. ApiError(403) unless they said yes to AI writing it down. The only way to it, so each call asks
        again."""
        if not self.data.consent(consent.AI_SPEECH):
            raise ApiError(403, "AI is off for what you say: type it, or turn it on under Privacy")
        return self._server.write_down(recording)

    def _can_say_pressure(self) -> dict:
        """Whether the app may record a reading: it asks before each recording."""
        return {"can": self.blood_pressure.is_on and self.can_speak}

    def _hear_pressure(self, payload: dict) -> dict:
        """The reading in a recording, for the owner to check; nothing is stored. `say`: what the phone says out loud, null for someone who
        chose text."""
        self._pressure_on()
        try:
            recording = base64.b64decode(str(payload.get("audio") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise ApiError(400, "audio must be base64")
        at = self.clock()
        heard = reading_in(self.words_in(recording))
        if heard is None:
            return {"heard": None, "say": None}
        upper, lower = heard
        speaks = self._server.store.preferences(self.data.owner_id).voice
        return {"heard": {"systolic": upper, "diastolic": lower, "at": utc_text(at)},
                "say": f"I heard {upper} over {lower}. Is that right?" if speaks else None}

    def _add_spoken_pressure(self, payload: dict, person: int) -> dict:
        """Stores a reading the owner said, once they said it is right. `very_high`: the app then shows what to do."""
        self._pressure_on()
        numbers = [payload.get(k) for k in ("systolic", "diastolic")]
        if any(isinstance(n, bool) or not isinstance(n, int) for n in numbers):
            raise ApiError(400, "systolic and diastolic must be whole numbers")
        reading = self.blood_pressure.add(person, *numbers, _time(payload.get("at"), "at").astimezone(self.zone), is_spoken=True)
        newest = self.blood_pressure.very_high()
        return {"very_high": newest is not None and newest.at == reading.at}

    def _pressure_on(self) -> None:
        if not self.blood_pressure.is_on:
            raise ApiError(409, "blood pressure is turned off")

    # Bug reports ----------------------------------------------------------------------

    def file_bugs(self) -> None:
        """Files the owner's reports not yet filed, oldest first, if they are the admin's: the tracker is public, so anyone
        else's wait on the admin page (`coach/web.py`)."""
        if not self._bugs_public():
            return
        for (bug_id,) in self.data.rows("bug_report", "id", "issue_number IS NULL", then="ORDER BY created_utc, id"):
            self._file_bug(bug_id)

    def _bugs_public(self) -> bool:
        """Whether the owner's reports become public issues: only the admin's own."""
        return ADMIN in self._server.store.roles(self.data.owner_id, self.data.circle_id)

    def _file_bug(self, bug_id: str) -> None:
        with self._server.filing:
            row = self.data.row("bug_report", "title, body", "id = ? AND issue_number IS NULL", (bug_id,))
            if row is None:
                return
            number, url, error = None, None, None
            if self._server.issues is None:
                error = NO_GITHUB
            else:
                try:
                    issue = self._server.issues.create_issue(row[0], row[1], list(BUG_LABELS))
                    number, url = issue.number, issue.url
                except IssueError as e:
                    error = str(e)[:300]
                    print(f"bug report not filed: {error}", flush=True)
            self.data.change("bug_report", {"issue_number": number, "issue_url": url, "error": error}, "id = ?", (bug_id,))

    def _add_bug(self, payload: dict) -> dict:
        """Stores a bug report from the app and, if it is the admin's, tries to file it as an issue. With an `id` a retry answers the stored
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
        self.data.add("bug_report", "IGNORE", id=bug_id, title=_bug_title(text), body=body, created_utc=utc_text(now))
        if self._bugs_public():
            self._file_bug(bug_id)
        return {"bug": self._bug(bug_id)}

    def _bug(self, bug_id: str) -> dict | None:
        row = self.data.row("bug_report", BUG_COLUMNS, "id = ?", (bug_id,))
        return _bug_answer(row) if row else None

    def _bugs(self) -> dict:
        rows = self.data.rows("bug_report", BUG_COLUMNS, args=(BUG_LIST,), then="ORDER BY created_utc DESC, rowid DESC LIMIT ?")
        return {"bugs": [_bug_answer(r) for r in rows], "public": self._bugs_public()}

    # Notifications ------------------------------------------------------------------

    def tick(self) -> list[dict]:
        """Runs the coach engine once and sends what it decides; answers what was sent. The scheduler does this every
        minute (Coach.tick), and every upload of samples does too. Nothing before the owner agrees."""
        if not self.data.agreed:
            return self.turning_off.tick()
        with self._ticking:
            self.data.remove("notification", "created_utc <= ?", (utc_text(self.clock() - NOTIFICATIONS_KEPT),))
            # First, so nothing that fails below can stop them.
            reminded = self.medication.tick()
            self.alerts.tick()
            self._schedule_reminders()
            self.missing_sleep.take_back()
            self.silent_device.tick()
            zone = _zone(self.data.time_zone)
            now = self.clock().astimezone(zone)
            today = now.date()
            with self.data.transaction():
                rows = self._sent("kind, key, local_date", "local_date >= ?", ((today - timedelta(days=1)).isoformat(),))
                kept_back = self.data.rows("notification", "key, kind, title, body, screen, created_utc, status",
                                           "status <> 'sent' AND recipient_id = ? AND created_utc >= ?",
                                           (self.data.owner_id, utc_text(now - timedelta(days=2))))
            # A held summary past its lifetime is no longer worth sending; its key still counts as used.
            held = tuple(engine.Candidate(kind, key, title, body, screen)
                         for key, kind, title, body, screen, at, status in kept_back
                         if status == "held" and datetime.fromisoformat(at) + engine.LIFETIME[kind] > now)
            sleep = self._sleep_settings()
            modules = self._modules_on()
            sent_keys = frozenset([key for _, key, _ in rows if key is not None] + [k[0] for k in kept_back])
            state = engine.State(
                now=now,
                sent_today=tuple(kind for kind, _, day in rows if day == today.isoformat()),
                sent_keys=sent_keys,
                held=held,
                meal_windows=self._current_meal_windows()[1] or (),
                meals_today=self._meals_eaten(zone),
                sleep_window=_sleep_window(sleep),
                wind_down_check=sleep["wind_down_check"],
                morning=None if engine.flags_told(sent_keys, today) or not modules & {"sleep", "glucose"}
                else self._morning(now, zone),
                modules=modules,
                week=self._week(now, zone) if today.weekday() == weekly.WEEKLY_DAY
                and f"weekly:{today}" not in sent_keys else None,
                sleep_sessions=self._recent_sleep(now),
                recent_steps=self._recent_steps(now),
                weighed_lately=self._weighed_lately(zone),
                first_unlock=self._first_unlock(now),
                walk_times=tuple(_hhmm(t) for t in self._walk_times() or ()),
                to_measure=self.measuring.to_measure(),
                quiet=self.measuring.is_quiet,
                ai_photos=bool(self.data.consent(consent.AI_PHOTOS)),
                about_sleep=self.missing_sleep.message(now),
                **self._rise_state(now),
                reminders_due=tuple(engine.Reminder(r["id"], r["title"], r["body"])
                                    for r in self._due_reminders(zone, now - NOTIFICATIONS_KEPT)),
            )
            decision = engine.decide(state, self._server.rules, self._write)
            self._keep_back(decision.hold, "held")
            self._keep_back(decision.drop, "dropped")
            if (look := engine.morning_flags(state)) and not look.body:
                self._keep_back([look], "dropped")
            sent = reminded + [n for c in decision.send if (n := self._send(c))]
            self.measuring.look()
            # Last: the model may take its time.
            self.medication.write_sentences()
            return sent

    def _morning(self, now: datetime, zone: ZoneInfo) -> engine.Morning:
        """The morning summary's inputs (see engine.Morning): yesterday's budget, steps and meals in `zone`, glucose
        from FASTING_LOOKBACK ago and the sleep ending since NIGHT_FROM yesterday."""
        _, start, end = self._day(zone, now.date() - timedelta(days=1))
        budget = self._budget(start, end)
        night_from = datetime.combine(start.date(), engine.NIGHT_FROM, zone)
        with self.data.transaction():
            steps = self._steps_between(start, end)
            meals = self._meals_between("eaten_utc", start, end)
            glucose = self._glucose_since(now - engine.FASTING_LOOKBACK, now)
            sleep = self._sleep_between(night_from, now)
        return engine.Morning(
            eaten_kcal=budget["eaten"], target_kcal=budget["target"],
            steps=steps or 0,
            meals=tuple(datetime.fromisoformat(t) for (t,) in meals),
            glucose=tuple(engine.GlucoseReading(datetime.fromisoformat(t), v, src) for t, v, src in glucose),
            sleep=tuple(engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in sleep),
            has_watch=self.devices.has_watch, has_glucose_sensor=self.devices.has_glucose_sensor,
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
            with self.data.transaction():
                walked = self._steps_between(a, b)
                logged = bool(self._meals_between("1", a, b))
            days.append(weekly.Day(day, budget["eaten"], logged, budget["target"], self._raw_burn(a, b)[0],
                                   walked))
        span = (utc_text(start), utc_text(end))
        with self.data.transaction():
            weights = self.weights.between(start, end)
            sleep = self.data.rows("health_record", "start_utc, end_utc", "type = 'sleep' AND start_utc >= ? AND start_utc < ?",
                                   (utc_text(start - timedelta(days=1)), span[1]))
            glucose = self.data.rows("health_record", "start_utc, value, source",
                                     "type = 'blood_glucose' AND start_utc >= ? AND start_utc < ?", span)
            meals = self._meals_between("eaten_utc", start, end)
        local = lambda t: datetime.fromisoformat(t).astimezone(zone)
        readings = engine.one_source([engine.GlucoseReading(datetime.fromisoformat(t), v, src)
                                      for t, v, src in glucose])
        settings = self._budget_settings()
        return weekly.Week(
            today=today, days=tuple(days),
            weights=tuple((w.at.astimezone(zone), w.kg) for w in weights),
            sleep=tuple((local(a), local(b)) for a, b in sleep),
            glucose=tuple(metrics.Reading(r.at.astimezone(zone), r.mg_dl) for r in readings),
            meals=tuple(local(t) for (t,) in meals),
            deficit=settings["deficit"], floor=settings["floor"],
            correction=self._correction(today - timedelta(days=1)), has_watch=self.devices.has_watch,
            has_glucose_sensor=self.devices.has_glucose_sensor,
        )

    def _steps_between(self, start: datetime, end: datetime) -> int | None:
        """The steps taken from `start` until `end`, None without any record. Fitbit and the phone both count them; adding
        them would double-count, so take the busiest source. The app has this rule too (`HomeRules`; tests/fixtures/home.json)."""
        totals = self.data.rows("health_record", "SUM(value)", "type = 'steps' AND start_utc >= ? AND start_utc < ?",
                                (utc_text(start), utc_text(end)), "GROUP BY source")
        return max((int(total) for (total,) in totals), default=None)

    def _meals_between(self, columns: str, start: datetime, end: datetime, then: str = "") -> list[tuple]:
        """The live meals eaten from `start` until `end`."""
        return self.data.rows("meal", columns, "eaten_utc >= ? AND eaten_utc < ? AND deleted_at IS NULL",
                              (utc_text(start), utc_text(end)), then)

    def _meals_since(self, columns: str, since: datetime, then: str = "") -> list[tuple]:
        return self.data.rows("meal", columns, "eaten_utc >= ? AND deleted_at IS NULL", (utc_text(since),), then)

    def _glucose_since(self, since: datetime, now: datetime) -> list[tuple]:
        return self.data.rows("health_record", "start_utc, value, source",
                              "type = 'blood_glucose' AND start_utc >= ? AND start_utc <= ?", (utc_text(since), utc_text(now)))

    def _sleep_between(self, since: datetime, now: datetime, columns: str = "start_utc, end_utc") -> list[tuple]:
        """Sleep sessions begun by `now` that ended after `since`."""
        return self.data.rows("health_record", columns, "type = 'sleep' AND end_utc > ? AND start_utc <= ?",
                              (utc_text(since), utc_text(now)))

    def _correction(self, day: date) -> int:
        """The burn correction in force on `day`: the latest set on or before it (0 before any)."""
        row = self.data.row("burn_correction", "correction", "week <= ?", (day.isoformat(),), "ORDER BY week DESC LIMIT 1")
        return row[0] if row else 0

    def _recalibrated(self, c: engine.Candidate) -> None:
        """Stores the burn correction a weekly report states, once per report: from its day on, budgets use it."""
        r = c.facts["recalibration"]
        self.data.add("burn_correction", "IGNORE", week=c.key.removeprefix("weekly:"), correction=r["correction"],
                      detail=json.dumps(r))

    def _rise_state(self, now: datetime, lookback: timedelta = engine.RISE_LOOKBACK) -> dict:
        """What the engine needs to find missed meals: glucose readings, meals, declined rises and sleep, as far back as
        rises are looked for (and a rise's baseline, and a meal before it, further still)."""
        since = now - lookback
        with self.data.transaction():
            glucose = self._glucose_since(since - engine.RISE_WITHIN, now)
            meals = self._meals_since("eaten_utc", since - engine.MEAL_BEFORE_RISE)
            declined = self.data.rows("glucose_rise_dismissed", "start_utc", "start_utc >= ?",
                                      (utc_text(since - engine.SAME_RISE),))
            sleep = self._sleep_between(since, now)
        return {
            "glucose": tuple(engine.GlucoseReading(datetime.fromisoformat(t), v, src) for t, v, src in glucose),
            "meals_lately": tuple(datetime.fromisoformat(t) for (t,) in meals),
            "rises_declined": tuple(datetime.fromisoformat(t) for (t,) in declined),
            "sleep_lately": tuple(engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b))
                                  for a, b in sleep),
        }

    def _schedule_reminders(self) -> None:
        """Adds the to-dos the data now calls for: for the admin, once a build of the app is published, back up its
        signing key; choose features, or answer about a new sensor; and review the missed-meal prompts,
        MISSED_MEAL_REVIEW_AFTER the first."""
        self._ask_about_features()
        published = self._server.app.latest(trials=True)
        if published and published.signer != MOVED_KEYS[0] and ADMIN in self._server.store.roles(self.data.owner_id, self.data.circle_id):
            # The one about the key before (#111), which this one names too.
            self.data.remove("to_do", "id = 'back-up-app-key' AND done_utc IS NULL")
            self.data.add("to_do", "IGNORE", id="back-up-signing-key", title="Back up the app's signing key",
                          body="Phones only take updates signed with the key in ~/.config/coach on the Mac. If it is "
                               "lost, every phone has to uninstall the app, install it again and pair again. Copy the files "
                               "whose names start with app-signing, and ~/.android/debug.keystore, somewhere safe, away from "
                               "the Mac. Never put them in git.",
                          due_utc=utc_text(self.clock()))
        [(first,)] = self._sent("MIN(created_utc)", "kind = 'missed_meal'")
        if first is None or not engine.goes("missed_meal", self._modules_on()):
            return
        due = datetime.fromisoformat(first) + MISSED_MEAL_REVIEW_AFTER
        self.data.add("to_do", "IGNORE", id="missed-meal-review", title="Check missed-meal detection",
                      body="Three days of missed-meal prompts so far. Ask Claude to review how well they matched your meals.",
                      due_utc=utc_text(due))

    def _due_reminders(self, zone: ZoneInfo, since: datetime | None = None) -> list[dict]:
        """The reminders due now and not done, oldest due first; `due` local to `zone`. `since`: only those that fell due
        after it. The engine asks for NOTIFICATIONS_KEPT: once a reminder's notification is deleted, nothing else says
        it was sent."""
        rows = self.data.rows("to_do", "id, title, body, due_utc", "done_utc IS NULL AND due_utc <= ? AND due_utc > ?",
                              (utc_text(self.clock()), utc_text(since) if since else ""), "ORDER BY due_utc, id")
        return [{"id": i, "title": t, "body": b, "due": datetime.fromisoformat(d).astimezone(zone).isoformat()}
                for i, t, b, d in rows]

    def _to_dos(self, zone: ZoneInfo, by_owner: bool) -> dict:
        """What GET /reminders answers. A to-do about a caregiver also says who, so the app can offer to act; only the
        owner sees those."""
        listed = [r for r in self._due_reminders(zone) if by_owner or not is_private(r["id"])]
        for r in listed:
            if (person := about(r["id"])) is not None:
                r["caregiver"] = {"id": person, "name": self._server.store.alias(self.data.circle_id, person)}
        return {"reminders": listed}

    def _stop_sharing(self, person_id: str) -> dict:
        person = _id(person_id)
        if not self._server.access.end(self.data.circle_id, person, self.data.owner_id):
            raise ApiError(404, "they can't see your data")
        return {"stopped": person}

    def _reminder_done(self, reminder_id: str) -> dict:
        if not self.data.row("to_do", "1", "id = ?", (reminder_id,)):
            raise ApiError(404, "no such reminder")
        self.data.change("to_do", {"done_utc": utc_text(self.clock())}, "id = ? AND done_utc IS NULL", (reminder_id,))
        return {"done": reminder_id}

    def _rises(self, query: dict) -> dict:
        """The rises in glucose still waiting for an answer, newest first, local to `zone`: what the missed-meal
        screen asks about."""
        if not engine.goes("missed_meal", self._modules_on()):
            return {"rises": []}
        zone = _zone(query.get("zone") or self.data.time_zone)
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
        self.data.add("glucose_rise_dismissed", "IGNORE", start_utc=utc_text(start), answered_at=utc_text(self.clock()))
        return {"declined": start.astimezone(timezone.utc).isoformat()}

    def _keep_back(self, candidates: list[engine.Candidate], status: str) -> None:
        """Records proposals kept back while the user sleeps: held for wake, or dropped."""
        at = utc_text(self.clock())
        with self.data.transaction():
            for c in candidates:
                self.data.add("notification", "IGNORE", recipient_id=self.data.owner_id, status=status, kind=c.kind,
                              key=c.key, title=c.title, body=c.body, screen=c.screen, created_utc=at)

    def _meals_eaten(self, zone: ZoneInfo) -> tuple[datetime, ...]:
        """When today's meals (in `zone`) were eaten, each on the clock where it was eaten: lunch at 12:30 in New York
        stays lunch after the phone moves to Chicago."""
        _, start, end = self._day(zone)
        return tuple(_eaten_local(t, o) for t, o in self._meals_between("eaten_utc, eaten_offset", start, end))

    def _first_unlock(self, now: datetime) -> datetime | None:
        """The phone's first unlock after today's set wake time, if there has been one."""
        stored, wake = self.data.about("first_unlock_at"), self._wake_time(now)
        at = datetime.fromisoformat(stored) if stored else None
        return at if at and wake and wake <= at <= now else None

    def _wake_time(self, now: datetime) -> datetime | None:
        """Today's set wake time, None before the owner has set one. `now` is local to the phone."""
        window = _sleep_window(self._sleep_settings())
        return datetime.combine(now.date(), window.wake, now.tzinfo) if window else None

    def _add_unlock(self, payload: dict) -> dict:
        """The phone was unlocked at `time`. Only today's first unlock since the morning began (`coach/first_up.py`) and its first
        after the set wake time are kept, signs the owner is up; any other is forgotten. A `zone` sent with it is where the phone is now: after
        a flight the unlock can come before any upload does. Runs the engine and answers the first after the set wake
        time, before that this one, or null if it didn't count."""
        if not payload.get("time"):
            raise ApiError(400, "time is required")
        at = _time(payload["time"], "time")
        now = self.clock()
        if not now - UNLOCK_MAX_AGE <= at <= now + CLOCK_SKEW:
            raise ApiError(400, "an unlock's time must be in the last two days, not the future")
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        with self.data.transaction():
            self._set_time_zone(zone)
            # By the phone's clock, when that runs ahead of the server's.
            local = max(now, at).astimezone(_zone(self.data.time_zone))
            wake, first = self._wake_time(local), self._first_unlock(local)
            if wake and at >= wake and (first is None or at < first):
                self.data.set_about("first_unlock_at", utc_text(at))
                first = at
            at = at.astimezone(local.tzinfo)
            if at.date() == local.date() and self.first_up.add_unlock(at):
                first = first or at
        try:
            self.tick()
        except Exception as e:
            # Recorded; a broken rule mustn't fail the report.
            print(f"engine tick failed: {e!r}", flush=True)
        return {"unlocked": utc_text(first) if first else None}

    def _weighed_lately(self, zone: ZoneInfo) -> bool:
        """Whether a weight measured today or in the WEIGH_IN_EVERY - 1 days before (phone's zone) was typed in or synced."""
        today, _, end = self._day(zone)
        _, start, _ = self._day(zone, today - timedelta(days=engine.WEIGH_IN_EVERY - 1))
        return bool(self.weights.between(start, end))

    def _recent_sleep(self, now: datetime) -> tuple[engine.SleepSession, ...]:
        """Sleep sessions running now or ended within LOOKBACK: the ones that can still mean the user is asleep, or
        that they woke this morning."""
        rows = self._sleep_between(now - engine.LOOKBACK, now, "start_utc, end_utc, source")
        return tuple(engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b), source) for a, b, source in rows)

    def _recent_steps(self, now: datetime) -> tuple[engine.StepRecord, ...]:
        """Step records ending within LOOKBACK: what tells the engine the user is up."""
        rows = self.data.rows("health_record", "start_utc, end_utc, value, source", "type = 'steps' AND end_utc > ?",
                              (utc_text(now - engine.LOOKBACK),))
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
        """The model's summary from `facts` (without the flags: they go after its text), or None without a model or the owner's yes, when it fails, or when it runs past SUMMARY_MAX.
        Only the outcome is logged, never the text."""
        try:
            model = self.model_if_agreed()
        except ApiError:
            return None
        if model is None:
            return None
        try:
            text = (model.write_summary(facts) or "").strip()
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

    def send_as_written(self, c: engine.Candidate) -> dict | None:
        """Sends a message that is fixed words and what the owner's circle entered: nothing to check the tone of, and a medicine
        reminder mustn't be lost to its name."""
        return self._send(c)

    def send_to_do_now(self, to_do: str, title: str, body: str) -> None:
        """Sends a to-do's message at once, whatever the hour or the day's cap. The engine, which would send it later, finds it sent."""
        self._send(engine.reminder(to_do, title, body))

    def _send(self, c: engine.Candidate) -> dict | None:
        """Stores a notification for the phone and wakes the open streams. None if its key was sent before. Only
        messages that passed the tone check (`_tone_checked`), or have no need of it, come here."""
        now = self.clock()
        day = now.astimezone(_zone(self.data.time_zone)).date()
        with self.data.transaction():
            # A held summary, now sent: a new row, so its id comes after any the phone has shown.
            self.data.remove("notification", "key = ? AND status = 'held'", (c.key,))
            sent = self.data.add("notification", "IGNORE", recipient_id=self.data.owner_id, status="sent", kind=c.kind,
                                 key=c.key, title=c.title, body=c.body, screen=c.screen, created_utc=utc_text(now),
                                 local_date=day.isoformat(), expires_utc=utc_text(now + engine.LIFETIME[c.kind]))
        if sent is None:
            return None
        with self._server.new:
            self._server.new.notify_all()
        return self._notification(sent)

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
        if written is None or not engine.goes("data_stall", self._modules_on()):
            return {"post": False}
        now = self.clock()
        day = now.astimezone(_zone(self.data.time_zone)).date()
        with self.data.transaction():
            given = self.data.row("notification", "title, body", "key = ?", (key,))
            if given:
                return {"post": True, "title": given[0], "body": given[1]}
            sent_today = [kind for (kind,) in self._sent("kind", "local_date = ?", (day.isoformat(),))]
            if engine.cap_left(sent_today) <= 0:
                return {"post": False}
            self.data.add("notification", recipient_id=self.data.owner_id, status="sent", kind="data_stall", key=key,
                          title=written.title, body=written.body, screen="lingo", created_utc=utc_text(now),
                          local_date=day.isoformat(), expires_utc=utc_text(now), delivered_utc=utc_text(now))
        return {"post": True, "title": written.title, "body": written.body}

    def _notification(self, notification_id: int) -> dict:
        kind, title, body, screen, created, expires, delivered, key = self.data.row(
            "notification", "kind, title, body, screen, created_utc, expires_utc, delivered_utc, key", "id = ?",
            (notification_id,))
        # Which dose a reminder is about, so the phone can answer it from the notification.
        return {**({"dose": key.split(":")[1]} if kind == "medicine" else {}), "id": notification_id, "kind": kind, "title": title, "body": body, "screen": screen,
                "time": created, "expires": expires, "delivered": delivered}

    def _confirm(self, payload: dict) -> dict:
        """The phone has shown every message up to `id`: they are delivered, and not replayed to a phone that
        reconnects without a Last-Event-ID."""
        last = payload.get("id")
        if isinstance(last, bool) or not isinstance(last, int):
            raise ApiError(400, "id must be a notification id")
        self._mark_delivered(last)
        return {"delivered": last}

    def _mark_delivered(self, last_id: int) -> None:
        self.data.change("notification", {"delivered_utc": utc_text(self.clock())},
                         "status = 'sent' AND recipient_id = ? AND id <= ? AND delivered_utc IS NULL", (self.data.owner_id, last_id))

    def _notifications(self, query: dict) -> dict:
        """The notifications sent on one day (`date`, default today, in `zone`), oldest first."""
        zone = _zone(query.get("zone") or self.data.time_zone)
        day = _query_date(query) or self._day(zone)[0]
        ids = [i for (i,) in self._sent("id", "local_date = ?", (day.isoformat(),))]
        return {"date": day.isoformat(), "notifications": [self._notification(i) for i in ids]}

    def events(self, last_shown: str | None, paired: Callable[[], bool]) -> Iterator[bytes]:
        """The notification stream. On connecting it replays what the phone hasn't had: with `last_shown` (the
        Last-Event-ID header, the last id the phone showed) everything after it, which also confirms everything up to it
        as delivered; without one, everything not yet confirmed. Expired messages are skipped. Then a ": ready"
        comment, then new messages as they are stored, ": doses" when the medicines or how they are reminded of changed, and a ": keepalive" comment every `heartbeat` seconds so the
        phone can tell a dead connection. Ends once the phone is no longer `paired`."""
        last = (last_shown or "").strip()
        now = utc_text(self.clock())
        with self.data.transaction():
            if last.isdigit():
                self._mark_delivered(int(last))
                backlog = self._sent("id", "id > ? AND expires_utc > ?", (int(last), now))
            else:
                backlog = self._sent("id", "delivered_utc IS NULL AND expires_utc > ?", (now,))
            newest = self._sent("COALESCE(MAX(id), 0)")[0][0]
        return self._stream([i for (i,) in backlog], newest, paired)

    def _sent(self, columns: str, where: str = "1", args: tuple = ()) -> list[tuple]:
        """Messages that went out to the owner, oldest first; not those kept back while they slept, nor what caregivers
        were told."""
        return self.data.rows("notification", columns, f"status = 'sent' AND recipient_id = ? AND ({where})",
                              (self.data.owner_id, *args), "ORDER BY id")

    def _stream(self, backlog: list[int], last_id: int, paired: Callable[[], bool]) -> Iterator[bytes]:
        for i in backlog:
            if not paired():
                return
            yield _event(self._notification(i))
        doses = self.medication.version
        yield b": ready\n\n"
        quiet_since = time.monotonic()
        while True:
            self._touch()
            with self._server.new:
                if not self._server.closed:
                    # Also wakes every second for messages stored by another process (python -m coach notify-test).
                    self._server.new.wait(timeout=min(1.0, self._server.heartbeat))
                if self._server.closed:
                    return
            if not paired():
                return
            fresh = self._sent("id", "id > ? AND expires_utc > ?", (last_id, utc_text(self.clock())))
            for (i,) in fresh:
                yield _event(self._notification(i))
                last_id = i
            if doses != self.medication.version:
                doses = self.medication.version
                # For the phone to sync its medicines. A comment, so an app that doesn't know it ignores it.
                yield b": doses\n\n"
            if fresh:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= self._server.heartbeat:
                yield b": keepalive\n\n"
                quiet_since = time.monotonic()

    def _ingest(self, payload: dict) -> dict:
        """Stores a batch of samples and applies deletions. Idempotent: replaying a batch changes nothing. `sleep_missing` false: the phone
        takes down the message that sleep stopped arriving."""
        samples = payload.get("samples", [])
        deleted = payload.get("deleted", [])
        if not isinstance(samples, list) or not isinstance(deleted, list):
            raise ApiError(400, "samples and deleted must be lists")
        follows = payload.get("follows")
        if follows is not None and not (isinstance(follows, list) and all(isinstance(t, str) for t in follows)):
            raise ApiError(400, "follows must be a list of types")
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        now = self.clock()
        rows = [_sample_row(s, now) for s in samples]
        with self.data.transaction():
            self._still_agreed()
            stored = self.turning_off.without_days_off(rows)
            for row in stored:
                self.data.add("health_record", "REPLACE", **row)
            self._set_time_zone(zone)
            self._touch()  # first: it looks at when the last upload was
            self.data.set_about("last_upload_at", utc_text(now))
            # A record sent with its own deletion exists now: Fitbit deletes a night and writes it again under the same
            # id, and Health Connect reports both (no sleep arrived from 9 to 11 December 2026 for this).
            kept = {row["key"] for row in rows}
            # An app that writes a record again under a new id deletes the old one, but the phone doesn't hear of that if it starts
            # over in between, after pairing say. Two records sent together the phone has now, so both stay.
            for row in stored:
                for (key,) in self.data.rows("health_record", "key", "type = ? AND source = ? AND start_utc = ? AND end_utc IS ?",
                                             (row["type"], row["source"], row["start_utc"], row["end_utc"])):
                    if key not in kept:
                        self.data.remove("health_record", "key = ?", (key,))
            for key in {str(d) for d in deleted} - kept:
                self.data.remove("health_record", "key = ?", (key,))
        self.missing_sleep.follows(follows)
        sleep_missing = True  # if it can't be told, a message that shows stays
        try:
            self.tick()
            # After the tick: it may have just told them of another outage, and that message stays.
            sleep_missing = self.missing_sleep.is_missing()
            if signs := [row["start_utc"] for row in stored if row["type"] in ("steps", "sleep")]:
                self.first_up.look(datetime.fromisoformat(min(signs)))
        except Exception as e:
            # The samples are stored; a broken rule mustn't fail the upload (the phone would resend it forever).
            print(f"engine tick failed: {e!r}", flush=True)
        return {"stored": len(rows), "deleted": len(deleted), "sleep_missing": sleep_missing}

    def _still_agreed(self) -> None:
        """Call where what a request sent is stored: the owner may have turned off coach since it came in."""
        self._server._check_agreed(self.data.circle_id)

    def _day(self, zone: ZoneInfo, day: date | None = None):
        """`day` (default today) in `zone`: (date, start, end)."""
        day = day or self.clock().astimezone(zone).date()
        start = datetime.combine(day, datetime.min.time(), zone)
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), zone)
        return day, start, end

    def _today(self, query: dict) -> dict:
        zone = _zone(query.get("zone") or self.data.time_zone)
        day, start, end = self._day(zone)
        with self.data.transaction():
            steps = self._steps_between(start, end)
            glucose = self.data.row("health_record", "value, start_utc, source", "type = 'blood_glucose' AND start_utc > ?",
                                    (self.devices.since,), then="ORDER BY start_utc DESC LIMIT 1")
        # Newest glucose, unless it is from a sensor they no longer have: Lingo's arrives ~3 h late, so the app labels it with its time.
        latest = {"mg_dl": glucose[0], "time": glucose[1], "source": glucose[2]} if glucose else None
        return {"date": day.isoformat(), "zone": zone.key, "steps": steps or 0, "steps_delay": self.devices.steps_delay(),
                "has_watch": self.devices.has_watch, "glucose": latest,
                "budget": self._budget(start, end)}

    def _activity(self, query: dict) -> dict:
        """Today's steps so far and last night's sleep, each next to the owner's usual (`coach/usual.py`). A day without
        enough data doesn't count towards it (the phone was left at home), nor does a night under weekly.NIGHT."""
        zone = _zone(query.get("zone") or self.data.time_zone)
        today, start, end = self._day(zone)
        with self.data.transaction():
            so_far = self._steps_between(start, end) or 0
            steps, same_weekday = self.overview.usual_steps(zone, today)
            nights = self.overview.nights(zone, today)
        last_night, night = nights.get(today), self.overview.usual_sleep(nights, today)
        minutes = lambda length: None if length is None else round(length / timedelta(minutes=1))
        return {"date": today.isoformat(), "steps": {"today": so_far, "usual": steps, "same_weekday": same_weekday},
                "sleep": {"minutes": minutes(last_night), "usual": minutes(night)}}

    def _charts(self, query: dict) -> dict:
        with self.data.transaction():
            return self.overview.usual_for_charts(_zone(query.get("zone") or self.data.time_zone))

    # Settings -------------------------------------------------------------------------

    def change_setting(self, setting: str, payload: dict, person: int) -> dict:
        """The only way to change a setting: does it, and records who did (`person`), once per save that changes anything.
        Refused (ApiError), nothing is changed or recorded."""
        read, write = {
            "modules": (self._modules, self._set_modules),
            "home": (lambda: {"home": self.data.home}, self._set_home),
            "conditions": (self.conditions, lambda payload: self._set_conditions(payload, person)),
            "budget": (self._budget_settings, self._set_budget_settings),
            "meal_windows": (self._meal_windows, self._set_meal_windows),
            "walk_times": (self._walk_times, self._set_walk_times),
            "sleep": (self._sleep_settings, self._set_sleep_settings),
            "not_up": (lambda: {"hours": self.data.about("not_up_after")}, self._set_not_up),
            "blood_pressure_target": (self.blood_pressure.target_setting, self.blood_pressure.set_target),
            "measure_reminders": (self.measuring.reminders, self.measuring.set_reminders),
            "medicine_reminders": (self.medication.reminders, self.medication.set_reminders),
            "profile": (self._profile, self._set_profile),
        }[setting]
        with self.data.transaction():
            old = read()
            answer = write(payload)
            new = read()
            if old != new:
                if setting in UNSAID_SETTINGS:
                    old = new = None
                elif isinstance(new, dict):
                    old, new = ({k: v[k] for k in new if old[k] != new[k]} for v in (old, new))
                self.record(person, setting, old, new)
        if setting in ("medicine_reminders", "measure_reminders", "modules"):
            self.medication.changed()
        return answer

    def record(self, person: int, setting: str, old, new) -> int:
        """Adds to the record of settings changes, which everyone in the circle can read. Returns the entry's id."""
        said = lambda value: None if value is None else json.dumps(value)
        return self.data.add("settings_change", person_id=person, setting=setting, old_value=said(old), new_value=said(new),
                             at_utc=utc_text(self.clock()))

    # Medicines ------------------------------------------------------------------------

    @property
    def speaks(self) -> bool:
        """Whether the owner lets messages speak."""
        return self._server.store.preferences(self.data.owner_id).voice

    def _sync_doses(self, payload: dict, person: int) -> dict:
        """What the owner's phone holds about its reminders, for what it needs to go on (`Medication.sync`, and `measuring`:
        `Measuring.for_phone`). `shows`: the kinds of `Reminder` its app can show besides those about blood pressure."""
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        sent = lambda field: _dicts(payload.get(field, []), field)
        step = lambda s: None if s.get("step") is None else _whole(s["step"], "step", STEPS[0], STEPS[-1])
        for s in sent("answers"):
            if not isinstance(s.get("dose"), str) or not isinstance(s.get("taken"), bool):
                raise ApiError(400, "an answer needs dose and taken")
        for s in sent("reached"):
            if not isinstance(s.get("dose"), str) or s.get("step") is None:
                raise ApiError(400, "how far a reminder got needs dose and step")
        for s in sent("skipped"):
            if not isinstance(s.get("reminder"), str) or not isinstance(s.get("skipped"), bool):
                raise ApiError(400, "a skip needs reminder and skipped")
        shows = payload.get("shows", [])
        if not isinstance(shows, list) or not all(isinstance(kind, str) for kind in shows):
            raise ApiError(400, "shows must be a list of kinds")
        answers = [(s["dose"], s["taken"], _time(s.get("at"), "at"), step(s)) for s in sent("answers")]
        reached = [(s["dose"], step(s)) for s in sent("reached")]
        with self.data.transaction():
            self._still_agreed()
            self._set_time_zone(zone)
            self._touch()  # first: it looks at when the last sync was
            plan = self.medication.sync(person, answers, reached)
            # First: what an answer means depends on what the app's button says.
            self.measuring.shows(shows)
            for s in sent("skipped"):
                self.measuring.skip(s["reminder"], s["skipped"])
                self.silent_device.put_off(s["reminder"], s["skipped"])
            self.silent_device.shows(shows)
            return {**plan, "measuring": self.measuring.for_phone()}

    def read_medicines(self, photo: bytes, mime: str, person: int) -> list[int]:
        """Reads a photo of a prescription or pack into drafts, one per medicine on it, and answers their ids. The photo isn't kept.
        ApiError(403) if the owner said no to AI, 502 if nothing could be read."""
        model = self.model_if_agreed()
        if model is None:
            raise ApiError(503, "no model configured on the server (OPENROUTER_API_KEY)")
        try:
            labels = model.read_medicines(photo, mime)
        except ModelError as e:
            print(f"medicine photo: failed: {e}", flush=True)
            raise ApiError(502, "The photo couldn’t be read") from None
        with self.data.transaction():
            return [self._draft(label, person) for label in labels]

    def _draft(self, label: MedicineLabel, person: int) -> int:
        """What the model read, as far as it can be right; whatever can't be is left for the person to fill in."""
        said = {"name": label.name, "strength": label.strength, "amount": label.amount, "unit": label.unit, "times": label.times,
                "weekdays": label.weekdays, "directions": label.directions}
        for blank in ({}, {"amount": None, "unit": ""}, {"amount": None, "unit": "", "times": (), "weekdays": EVERY_DAY}):
            try:
                return self.medication.add(person, **{**said, **blank})
            except ApiError:
                continue
        return self.medication.add(person)

    def changes(self, reader: int) -> dict:
        """The latest CHANGES_LIST settings changes, newest first, with names as `reader` knows them."""
        rows = self.data.rows("settings_change", "id, person_id, setting, old_value, new_value, at_utc",
                              args=(CHANGES_LIST,), then="ORDER BY id DESC LIMIT ?")
        said = lambda value: None if value is None else json.loads(value)
        return {"changes": [
            {"id": i, "time": at, "by": self._server.store.name_then(self.data.circle_id, person, at, reader),
             "by_you": person == reader, "by_owner": person == self.data.owner_id, "setting": setting, "old": said(old), "new": said(new)}
            for i, person, setting, old, new, at in rows]}

    def home(self, reader: int) -> dict:
        """Which Home the owner's app shows, and what it calls them there: null until someone has named them."""
        name = self._server.store.owner_name(self.data.circle_id, reader)
        return {"home": self.data.home, "name": None if name == UNNAMED else name}

    def _set_home(self, payload: dict) -> dict:
        if payload.get("home") not in HOMES:
            raise ApiError(400, f"home must be one of {', '.join(HOMES)}")
        self.data.home = payload["home"]
        return {"home": self.data.home}

    def _modules(self) -> dict[str, bool]:
        return self._server.store.modules(self.data.circle_id)

    def _modules_on(self) -> frozenset[str]:
        return frozenset(module for module, on in self._modules().items() if on)

    def _set_modules(self, payload: dict) -> dict:
        """Switches the modules named; the others stay as they are. Nothing changes on a 400."""
        if not payload or not all(m in MODULES and isinstance(on, bool) for m, on in payload.items()):
            raise ApiError(400, f"send any of {', '.join(MODULES)}, each true or false")
        with self.data.transaction():
            reasons = self.suggesting()
            for module, on in payload.items():
                self.data.add("circle_module", "REPLACE", module=module, is_on=int(on),
                              suggested_by=",".join(r for r in REASONS[module] if r in reasons) or None)
            for module, told in (("medication", NEW_MEDICATION), ("blood_pressure", NEW_BLOOD_PRESSURE)):
                if module in payload:
                    self.data.change("to_do", {"done_utc": utc_text(self.clock())}, "id = ? AND done_utc IS NULL", (told,))
            self._ask_about_features()
        return self._modules()

    def conditions(self) -> list[str]:
        """The owner's conditions (ids from `coach/suggest.py`), in the order they are asked."""
        there = {c for (c,) in self.data.rows("circle_condition", "condition")}
        return [c for c in CONDITIONS if c in there]

    def _set_conditions(self, payload: dict, person: int) -> None:
        """Replaces the conditions. One taken back is forgotten everywhere, so ticking it again suggests afresh."""
        conditions = payload.get("conditions")
        if not isinstance(conditions, list) or not all(isinstance(c, str) and c in CONDITIONS for c in conditions):
            raise ApiError(400, f"conditions must be a list of any of {', '.join(CONDITIONS)}")
        with self.data.transaction():
            for gone in set(self.conditions()) - set(conditions):
                self.data.remove("circle_condition", "condition = ?", (gone,))
                for module, by in self._decided().items():
                    if gone in by:
                        self.data.change("circle_module", {"suggested_by": ",".join(b for b in by if b != gone) or None},
                                         "module = ?", (module,))
            for condition in conditions:
                self.data.add("circle_condition", "IGNORE", condition=condition, entered_by=person, entered_at=utc_text(self.clock()))

    def _decided(self) -> dict[str, list[str]]:
        """The modules someone has decided on -> what suggested each then."""
        return {module: by.split(",") if by else [] for module, by in self.data.rows("circle_module", "module, suggested_by")}

    def suggesting(self) -> frozenset[str]:
        """What may suggest a module now: the owner's conditions and devices."""
        return frozenset([*self.conditions(), *([GLUCOSE_SENSOR] if self.devices.has_glucose_sensor else [])])

    def features(self) -> list[Feature]:
        """The modules as the setup pages list them: not Glucose, unless it is on or a sensor has sent data."""
        with self.data.transaction():
            reasons, decided = self.suggesting(), self._decided()
            return [feature(module, on, reasons, frozenset(decided.get(module, ()))) for module, on in self._modules().items()
                    if module != "glucose" or on or GLUCOSE_SENSOR in reasons]

    def _to_set_up(self) -> bool:
        """Whether nobody has confirmed the list of features yet."""
        return not set(MODULES) - {"glucose"} <= self._decided().keys()

    def sensor_waiting(self) -> bool:
        """Whether to ask about a glucose sensor that has started sending. Before the first setup, that asks instead."""
        with self.data.transaction():
            return not self._to_set_up() and any(f.module == "glucose" and f.is_suggested for f in self.features())

    def _ask_about_features(self) -> None:
        """The to-dos about features, there for as long as the question is: until someone, on any screen, has answered, or
        the sensor goes quiet. Removed rather than done, so a sensor that comes back can ask again."""
        with self.data.transaction():
            for to_do, waiting, title, body in (
                    ("choose-features", self._to_set_up(), "Choose your features",
                     "A few questions about your health, then you pick what the coach helps with. Nothing is on until then."),
                    ("glucose-sensor", self.sensor_waiting(), "Your glucose sensor is sending data",
                     "Do you want to turn on Glucose? It shows the readings, and asks about a meal when glucose rises and none was logged.")):
                if waiting:
                    self.data.add("to_do", "IGNORE", id=to_do, title=title, body=body, due_utc=utc_text(self.clock()))
                else:
                    self.data.remove("to_do", "id = ? AND done_utc IS NULL", (to_do,))

    def _set_profile(self, payload: dict) -> dict:
        """Saves sex, height, birth year (or, from an older app, an age) and weight. A weight that isn't the current one
        is one measured now."""
        sex = payload.get("sex")
        if sex not in ("male", "female"):
            raise ApiError(400, "sex must be male or female", "sex")
        now = self.clock().astimezone(_zone(self.data.time_zone))
        if "birth_year" in payload:
            born = _whole(payload["birth_year"], "birth_year", now.year - AGES[1], now.year - AGES[0])
        else:
            born = now.year - int(_bounded(payload, "age", *AGES))
        height = _bounded(payload, "height_cm", 120, 230)
        weight = _bounded(payload, "weight_kg", *WEIGHT_KG)
        with self.data.transaction():
            self.data.add("body_profile", "REPLACE", sex=sex, birth_year=born, height_cm=height)
            current = self.weights.current()
            if current is None or not _same_weight(weight, current):
                self.weights.type_in(secrets.token_hex(8), now, weight)
            if "birth_year" in payload:
                self.data.change("to_do", {"done_utc": utc_text(now)}, "id = ? AND done_utc IS NULL", (CONFIRM_BIRTH_YEAR,))
        return self._profile()

    def measurements(self) -> dict:
        """The body profile as it is entered: {"sex", "birth_year", "height_cm", "weight_kg"}, each None until then."""
        with self.data.transaction():
            sex, born, height = self.data.row("body_profile", "sex, birth_year, height_cm") or (None, None, None)
            return {"sex": sex, "birth_year": born, "height_cm": height, "weight_kg": self.weights.current()}

    def _profile(self) -> dict:
        """The stored profile with the current weight, or nulls before onboarding, and again once the only weight there was is deleted in
        Health Connect: the app then asks for them. `age` is this year's: the birth year
        is this year less it."""
        with self.data.transaction():
            row = self.data.row("body_profile", "sex, birth_year, height_cm")
            weight = self.weights.current()
        if row is None or weight is None:
            return {"sex": None, "age": None, "height_cm": None, "weight_kg": None}
        sex, born, height = row
        year = self.clock().astimezone(_zone(self.data.time_zone)).year
        return {"sex": sex, "age": year - born, "height_cm": height, "weight_kg": weight}

    def _set_budget_settings(self, payload: dict) -> dict:
        """Changes any of deficit, floor and activity factor; fields left out keep their value. Nothing changes on a 400."""
        settings = self._budget_settings()
        for field, (read, low, high) in BUDGET_BOUNDS.items():
            if field in payload:
                settings[field] = read(payload, field, low, high)
        self.data.add("calorie_budget", "REPLACE", **settings)
        return self._budget_settings_answer()

    def _budget_settings(self) -> dict:
        row = self.data.row("calorie_budget", "deficit, floor, activity_factor")
        if not row:
            return dict(BUDGET_DEFAULTS)
        deficit, floor, factor = row
        return {"deficit": deficit, "floor": floor, "activity_factor": factor}

    def _budget_settings_answer(self) -> dict:
        """The settings as GET /settings/budget answers them: with today's burn correction, which the weekly report
        sets (not the user)."""
        day = self.clock().astimezone(_zone(self.data.time_zone)).date()
        return {**self._budget_settings(), "burn_correction": self._correction(day)}

    def _set_meal_windows(self, payload: dict) -> dict:
        """Replaces the meal windows; an empty list turns meal prompts off. Nothing changes on a 400. A `zone` sent with
        them becomes the phone's zone, so prompts land on local time even before the first sync."""
        windows = _parse_meal_windows(payload.get("windows"))
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        with self.data.transaction():
            self._set_time_zone(zone)
            self.data.remove("meal_window")
            for window in windows:
                self.data.add("meal_window", **window)
            self.data.set_about("meal_times_chosen", 1)
        return self._meal_window_settings()

    def _meal_window_settings(self) -> dict:
        """The user's own meal windows, the ones prompts use now (learned or not), and on how many days lately meals were
        logged, and logged or seen in glucose (what counts towards learning)."""
        own, current, logged, eaten = self._current_meal_windows()
        return {"windows": own,
                "current": None if current is None else [
                    {"name": w.name, "start": f"{w.start:%H:%M}", "end": f"{w.end:%H:%M}", "ask": f"{w.asks_at():%H:%M}",
                     "learned": w.learned, "from_glucose": w.from_glucose}
                    for w in current],
                "history_days": logged, "eaten_days": eaten}

    def _current_meal_windows(self) -> tuple[list[dict] | None, tuple[engine.MealWindow, ...] | None, int, int]:
        """The user's own meal windows; the ones prompts use (both None before the user has chosen any), learned from
        the meals eaten within LEARN_LOOKBACK, logged or seen in glucose, each on the clock where it was eaten, once
        there are enough; on how many days meals were logged; and on how many they were logged or seen."""
        now = self.clock()
        own = self._meal_windows()
        rows = self._meals_since("eaten_utc, eaten_offset", now - engine.LEARN_LOOKBACK)
        meals = [_eaten_local(t, o) for t, o in rows]
        # With no prompts to time, there is nothing to look through four weeks of readings for.
        rises = self._unlogged_meals(now, meals) if own and "glucose" in self._modules_on() else []
        days = engine.meal_days(meals), engine.meal_days(meals + rises)
        if own is None:
            return None, None, *days
        windows = tuple(engine.MealWindow(w["name"], _hhmm(w["start"]), _hhmm(w["end"])) for w in own)
        return own, engine.learn_meal_windows(windows, meals, rises), *days

    def _unlogged_meals(self, now: datetime, meals: list[datetime]) -> list[datetime]:
        """When glucose says the user ate without logging it, within LEARN_LOOKBACK, each on the clock where they were:
        that of the sleep, workout or meal nearest in time. A reading's own offset is where the phone was when it was
        sent, which can be days later and another zone, so it counts only when there is nothing else."""
        since = now - engine.LEARN_LOOKBACK
        with self.data.transaction():
            found = self._rise_state(now, engine.LEARN_LOOKBACK)
            stays = self.data.rows("health_record", "type, start_utc, start_offset, end_utc, end_offset",
                                   "type IN ('sleep', 'exercise') AND end_utc > ? AND start_utc <= ?",
                                   (utc_text(since - engine.AFTER_WORKOUT), utc_text(now)))
            workouts = [(datetime.fromisoformat(a), datetime.fromisoformat(b))
                        for kind, a, _, b, _ in stays if kind == "exercise"]
            starts = [t for t in engine.unlogged_meals(found["glucose"], found["meals_lately"], found["sleep_lately"],
                                                       found["rises_declined"], workouts) if t >= since]
            offsets = [(m, m.utcoffset()) for m in meals] + [
                (datetime.fromisoformat(t), timedelta(seconds=offset))
                for _, a, a_offset, b, b_offset in stays for t, offset in ((a, a_offset), (b, b_offset)) if offset is not None]
            if starts and not offsets:
                stamped = self.data.rows("health_record", "start_utc, start_offset", "type = 'blood_glucose' AND "
                                         "start_offset IS NOT NULL AND start_utc >= ?", (utc_text(since),))
                offsets = [(datetime.fromisoformat(t), timedelta(seconds=o)) for t, o in stamped]
        phone = _zone(self.data.time_zone)
        return [t.astimezone(timezone(min(offsets, key=lambda known: abs(known[0] - t))[1]) if offsets else phone)
                for t in starts]

    def _set_time_zone(self, zone: ZoneInfo | None) -> None:
        """A zone the phone sent, with an upload or a setting, is where its owner is now."""
        if zone:
            if zone.key != self.data.time_zone:
                self._zone_changed_at = self.clock()
            self.data.time_zone = zone.key

    def _meal_windows(self) -> list[dict] | None:
        """The meal windows in time order, or None before the user has chosen any."""
        with self.data.transaction():
            chosen = self.data.about("meal_times_chosen")
            rows = self.data.rows("meal_window", "name, start, end", then="ORDER BY start")
        return [{"name": n, "start": a, "end": b} for n, a, b in rows] if chosen else None

    def _set_walk_times(self, payload: dict) -> dict:
        """Replaces the times of day (HH:MM, local to the phone) for the walk reminder; an empty list means none. A
        `zone` sent with them becomes the phone's zone, as with meal windows. Nothing changes on a 400."""
        times = payload.get("times")
        if not isinstance(times, list) or not all(isinstance(t, str) and HHMM.fullmatch(t) for t in times):
            raise ApiError(400, "times must be a list of HH:MM, 00:00 to 23:59")
        times = sorted(set(times))
        if len(times) > WALK_TIMES_MAX:
            raise ApiError(400, f"at most {WALK_TIMES_MAX} walking times")
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        with self.data.transaction():
            self._set_time_zone(zone)
            self.data.remove("walk_time")
            for t in times:
                self.data.add("walk_time", time=t)
            self.data.set_about("walk_times_chosen", 1)
        return {"times": self._walk_times()}

    def _walk_times(self) -> list[str] | None:
        """The walk reminder's times in order, or None before the user has chosen."""
        with self.data.transaction():
            chosen = self.data.about("walk_times_chosen")
            rows = self.data.rows("walk_time", "time", then="ORDER BY time")
        return [t for (t,) in rows] if chosen else None

    def _set_sleep_settings(self, payload: dict) -> dict:
        """Sets the set bedtime and wake time (HH:MM, local to the phone; bedtime may be after wake, across midnight)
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
        with self.data.transaction():
            self._set_time_zone(zone)
            self.data.add("sleep_schedule", "REPLACE", bedtime=bedtime, wake=wake, wind_down_check=check)
        return self._sleep_settings()

    def _set_not_up(self, payload: dict) -> None:
        """How many `hours` after their usual time caregivers are told that the owner isn't up yet, 0 for never."""
        self.data.set_about("not_up_after", _whole(payload.get("hours"), "hours", 0, 12))

    def _sleep_settings(self) -> dict:
        """The set bedtime and wake time and the wind-down check, or nulls before the user has set them."""
        row = self.data.row("sleep_schedule", "bedtime, wake, wind_down_check")
        bedtime, wake, check = row or (None, None, None)
        return {"bedtime": bedtime, "wake": wake, "wind_down_check": check}

    def _profile_burn(self, factor: float):
        """Mifflin-St Jeor x activity factor from the profile, kcal/day unrounded; None without one (`_profile`)."""
        p = self._profile()
        if p["sex"] is None:
            return None
        bmr = 10 * p["weight_kg"] + 6.25 * p["height_cm"] - 5 * p["age"] + (5 if p["sex"] == "male" else -161)
        return bmr * factor

    def _measured_burn(self, start: datetime, end: datetime, profile_burn):
        """The day's burn from total-calories records, or None when no source has any for the day that run to within
        its device's `Timing.burn` of now (of midnight, for a finished day). The day so far is the busiest fresh source's kcal
        (the part of each record inside the day). It covers the day up to that source's newest record, or now if that
        record is still running; the rest of the day goes at the profile's rate, or without a profile at the source's
        own rate since its first record."""
        rows = self.data.rows("health_record", "source, start_utc, end_utc, value",
                              "type = 'calories_burned' AND end_utc > ? AND start_utc < ?", (utc_text(start), utc_text(end)))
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
        fresh = [s for source, s in sources.items()
                 if s["covered"] > start and s["covered"] >= until - timing(source).burn]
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
        meal's id ("same again": its items, total, caption, notes and what wasn't eaten copied, no model call); a
        photo, with an optional caption; or a caption alone, a few words when there's no plate left to photograph. With `total_kcal`
        those are its calories, whatever it comes with, and there is no model call: the photo is let go, and without a caption the meal is
        called PHOTO. Likewise with `items` (and `not_eaten`), as the owner corrected them before it was sent. Nothing is stored unless the
        estimate succeeds.

        With an `id` (the phone's, for a meal it may send more than once, e.g. queued offline) the upload is
        idempotent: a meal already stored under that id is answered as it is now, without calling the model again,
        and one deleted since is refused with 409 so a late retry can't bring it back."""
        meal_id = payload.get("id", None)
        if meal_id is not None and not (isinstance(meal_id, str) and CLIENT_ID.fullmatch(meal_id)):
            raise ApiError(400, "id must be 1-64 letters, digits or dashes")
        zone = _zone(payload.get("zone") or self.data.time_zone)
        eaten = _time(payload["time"], "time") if payload.get("time") else self.clock().astimezone(zone)
        same_as = payload.get("same_as")
        photo, mime, marked = None, None, False
        corrected = _meal_items(payload["items"]) if "items" in payload else None
        off = _meal_items(payload["not_eaten"]) if "not_eaten" in payload else None
        typed = "total_kcal" in payload
        kcal = _whole(payload["total_kcal"], "total_kcal", *MEAL_KCAL) if typed else None
        if same_as is not None:
            if not isinstance(same_as, str):
                raise ApiError(400, "same_as must be a meal id")
            copied = self.data.row("meal", "caption, items, total_kcal, notes, not_eaten", LIVE_MEAL, (same_as,))
            if copied is None:
                raise ApiError(404, "no such meal to log again")
            caption = copied[0]
        else:
            photo, mime, marked = _photo(payload)
            caption = str(payload.get("caption") or "").strip()[:500] or None
            if photo is None and caption is None and corrected is None:
                raise ApiError(400, "a meal needs a photo or a few words about it")
        if meal_id is not None and (stored := self._stored_meal(meal_id)):
            return {"meal": stored, "budget": self._today_budget(zone)}
        ms = None
        if same_as is not None:
            listed, total = json.loads(copied[1]), copied[2]
        elif corrected is not None:
            listed, total = corrected, kcal if typed else sum(i["kcal"] for i in corrected)
        elif typed:
            listed, total = _meal_items([{"name": caption or PHOTO, "kcal": min(kcal, ITEM_KCAL[1])}]), kcal
        else:
            items, ms = self._timed_estimate(photo, mime, caption, marked=marked)
            listed = _listed(items)
            total = sum(i["kcal"] for i in listed)
        meal_id = meal_id or secrets.token_hex(8)
        notes, not_eaten = copied[3:] if same_as is not None else (None, json.dumps(off) if off else None)
        # IGNORE: if a retry of the same meal finished first, keep that one.
        with self.data.transaction():
            self._still_agreed()
            self.data.add("meal", "IGNORE", id=meal_id, eaten_utc=utc_text(eaten),
                          eaten_offset=int(eaten.utcoffset().total_seconds()), caption=caption, items=json.dumps(listed),
                          total_kcal=total, created_at=utc_text(self.clock()), notes=notes, not_eaten=not_eaten)
        # Read back through _stored_meal: a retry may have stored this meal and the user deleted it meanwhile (409).
        meal = self._stored_meal(meal_id)
        return {"meal": meal if ms is None else {**meal, "estimate_ms": ms}, "budget": self._today_budget(zone)}

    def _recent_meals_distinct(self) -> dict:
        """The latest RECENT_MEALS distinct meals of the last RECENT_MEALS_DAYS, newest first: what "same again"
        offers. Meals with the same dishes (names, ignoring case and order) are one meal, shown as its newest."""
        since = self.clock() - timedelta(days=RECENT_MEALS_DAYS)
        with self.data.transaction():
            rows = self._meals_since("id, items", since, "ORDER BY eaten_utc DESC, created_at DESC")
            seen, ids = set(), []
            for meal_id, items in rows:
                dishes = tuple(sorted(i["name"].casefold() for i in json.loads(items)))
                if dishes not in seen and dishes != (PHOTO.casefold(),):
                    seen.add(dishes)
                    ids.append(meal_id)
                if len(ids) == RECENT_MEALS:
                    break
            return {"meals": [self._meal(i) for i in ids]}

    def _stored_meal(self, meal_id: str):
        """The live meal under `meal_id`, None if there is none; 409 if it was deleted."""
        row = self.data.row("meal", "deleted_at", "id = ?", (meal_id,))
        if row is None:
            return None
        if row[0] is not None:
            raise ApiError(409, "this meal was deleted")
        return self._meal(meal_id)

    def _meals(self, query: dict) -> dict:
        """One day's meals in the zone (`date`, default today), oldest first, with that day's budget. Earlier days are
        there so a meal moved to yesterday can still be found and corrected. `later_target`: for a phone without a connection on a later
        day, the target from the profile alone; null without one."""
        zone = _zone(query.get("zone") or self.data.time_zone)
        today, _, _ = self._day(zone)
        asked = _query_date(query) or today
        if asked > today:
            raise ApiError(400, "date can't be later than today")
        day, start, end = self._day(zone, asked)
        with self.data.transaction():
            meals = [self._meal(i) for (i,) in self._meals_between("id", start, end, "ORDER BY eaten_utc, created_at")]
            settings = self._budget_settings()
            burn = self._profile_burn(settings["activity_factor"])
            later = None if burn is None else weekly.target(burn, self._correction(today), settings["deficit"], settings["floor"])
        return {"date": day.isoformat(), "zone": zone.key, "meals": meals, "budget": self._budget(start, end), "later_target": later}

    def _edit_meal(self, meal_id: str, payload: dict) -> dict:
        """Corrects a meal's items, total or time; answers the meal and today's budget. Nothing changes on a 400.
        `not_eaten` replaces the list of items taken off because the user didn't eat them; without it, an item added
        back by hand leaves that list.

        `changed_at`: when the owner did it, as it can arrive days later; 409 if the meal was changed after that. `time_changed_at`: when they
        set the time, if that was before the rest."""
        zone = _zone(payload.get("zone") or self.data.time_zone)
        made = self._made(payload)
        changes = {}
        if "items" in payload:
            items = _meal_items(payload["items"])
            changes["items"] = json.dumps(items)
            changes["total_kcal"] = sum(i["kcal"] for i in items)
        if "not_eaten" in payload:
            changes["not_eaten"] = json.dumps(_meal_items(payload["not_eaten"]))
        # A total the user typed wins over the items' sum: "it was more like 800" without itemising.
        if "total_kcal" in payload:
            changes["total_kcal"] = _whole(payload["total_kcal"], "total_kcal", *MEAL_KCAL)
        # A meal logged late moves back to when it was eaten: earlier today or yesterday, in the phone's zone. That day is the one on which the
        # owner set the time, however late it arrives.
        if "time" in payload:
            eaten = _time(payload["time"], "time")
            set_at = next((_time(payload[f], f) for f in ("time_changed_at", "changed_at") if payload.get(f)), self.clock())
            earliest = datetime.combine(set_at.astimezone(zone).date() - timedelta(days=1), datetime.min.time(), zone)
            if not earliest <= eaten <= set_at + CLOCK_SKEW:
                raise ApiError(400, "a meal's time must be earlier today or yesterday")
            changes["eaten_utc"] = utc_text(eaten)
            changes["eaten_offset"] = int(eaten.utcoffset().total_seconds())
        with self.data.transaction():
            stored = self.data.row("meal", "items, not_eaten, changed_at", LIVE_MEAL, (meal_id,))
            if not stored:
                raise ApiError(404, "no such meal")
            _refuse_older(made, stored[2])
            if "items" in changes and "not_eaten" not in changes:
                changes["not_eaten"] = json.dumps(_still_off(json.loads(stored[1] or "[]"), json.loads(stored[0]), items))
            # Column names come from the fixed keys above, never from the request.
            if changes:
                self.data.change("meal", {**changes, "changed_at": made}, "id = ?", (meal_id,))
        return {"meal": self._meal(meal_id), "budget": self._today_budget(zone)}

    def _re_estimate_meal(self, meal_id: str, payload: dict) -> dict:
        """Estimates a logged meal again from what the user says was wrong (`note`), any number of times: the model gets
        every note so far, the meal's items as they stand (or `items`, edits the user hasn't saved), what the user took
        off as not eaten, and the photo, sent again by the phone as the server keeps none (optional). The answer
        replaces the items and the total, one typed by hand too; if the model fails, nothing changes.

        `changed_at`: as for a correction, and a change made later also wins if it comes while the model is busy. `id`: the phone's for this
        request; one that was answered already gets the meal as it is now, without the model. `earlier_notes`: what the owner said before
        `note`, in requests this one replaces."""
        note, earlier = payload.get("note"), payload.get("earlier_notes", [])
        if not isinstance(earlier, list) or not all(isinstance(n, str) and 1 <= len(n.strip()) <= MEAL_NOTE_MAX for n in (*earlier, note)):
            raise ApiError(400, f"note must be 1-{MEAL_NOTE_MAX} characters")
        said = [n.strip() for n in (*earlier, note)]
        request = payload.get("id")
        if request is not None and not (isinstance(request, str) and CLIENT_ID.fullmatch(request)):
            raise ApiError(400, "id must be 1-64 letters, digits or dashes")
        made = self._made(payload)
        photo, mime, marked = _photo(payload)
        zone = _zone(payload.get("zone") or self.data.time_zone)
        items = _meal_items(payload["items"]) if "items" in payload else None
        with self._only_estimate(meal_id, request):
            return self._estimate_again(meal_id, request, made, said, items, photo, mime, marked, zone)

    @contextmanager
    def _only_estimate(self, meal_id: str, request: str | None):
        """503 while the same request is with the model already: the phone asks again later."""
        key = (meal_id, request)
        with self._estimating_lock:
            if request is not None and key in self._estimating:
                raise ApiError(503, "this meal is still being estimated")
            self._estimating.add(key)
        try:
            yield
        finally:
            with self._estimating_lock:
                self._estimating.discard(key)

    def _estimate_again(self, meal_id: str, request: str | None, made: str, said: list[str], items: list | None, photo: bytes | None,
                        mime: str | None, marked: bool, zone: ZoneInfo) -> dict:
        with self.data.transaction():
            stored = self.data.row("meal", "changed_at, estimate_id", LIVE_MEAL, (meal_id,))
            if not stored:
                raise ApiError(404, "no such meal")
            meal = self._meal(meal_id)
        if request is not None and stored[1] == request:
            return {"meal": meal, "budget": self._today_budget(zone)}
        _refuse_older(made, stored[0])
        notes = _with_notes(meal["notes"], said)[-MEAL_NOTES_KEPT:]
        start = meal["items"] if items is None else items
        off = _still_off(meal["not_eaten"], meal["items"], start)
        revision = Revision(_model_items(start), tuple(notes), _model_items(off))
        estimate, ms = self._timed_estimate(photo, mime, meal["caption"], revision, marked)
        # What the user took off comes back only if this note names it: the model's word isn't enough.
        listed = _without(_listed(estimate), [i for i in off if not any(_named_in(n, i) for n in said)], start)
        if not listed:
            raise ApiError(502, "couldn't estimate the meal: the model listed only what wasn't eaten")
        off = _still_off(off, start, listed)
        with self.data.transaction():
            # Deleted or changed while the model was busy.
            now = self.data.row("meal", "changed_at", LIVE_MEAL, (meal_id,))
            if not now:
                raise ApiError(404, "no such meal")
            _refuse_older(made, now[0])
            self.data.change("meal", {"items": json.dumps(listed), "total_kcal": sum(i["kcal"] for i in listed), "notes": json.dumps(notes),
                                      "not_eaten": json.dumps(off), "changed_at": made, "estimate_id": request}, LIVE_MEAL, (meal_id,))
        return {"meal": {**self._meal(meal_id), "estimate_ms": ms}, "budget": self._today_budget(zone)}

    def _delete_meal(self, meal_id: str, query: dict) -> dict:
        """Forgets a meal but for its id, which stays so a late retry can't bring it back; answers today's budget. With `changed_at`, as for a
        correction, the id of a meal that isn't here is kept too: the phone tried to send it, and it may still be with the model."""
        zone = _zone(query.get("zone") or self.data.time_zone)
        made, deleted = self._made(query), {"deleted_at": utc_text(self.clock())}
        with self.data.transaction():
            stored = self.data.row("meal", "changed_at", LIVE_MEAL, (meal_id,))
            if stored:
                _refuse_older(made, stored[0])
                self.data.change("meal", {**dict.fromkeys(MEAL_CONTENT), **deleted}, LIVE_MEAL, (meal_id,))
            elif query.get("changed_at") and CLIENT_ID.fullmatch(meal_id):
                self.data.add("meal", "IGNORE", id=meal_id, **deleted)
        if not stored:
            raise ApiError(404, "no such meal")
        self.data.empty_log()
        return {"deleted": meal_id, "budget": self._today_budget(zone)}

    def _made(self, asked: dict) -> str:
        """When the owner made the change in a request: its `changed_at`, or now. Never later than now, as a phone's clock that is ahead would
        otherwise keep out the changes after it."""
        now = self.clock()
        return utc_text(min(_time(asked["changed_at"], "changed_at"), now) if asked.get("changed_at") else now)

    def _add_weight(self, payload: dict) -> dict:
        """Stores a weight the user typed in, measured now or at `time`; answers it and today's budget. With an `id`
        (the phone's, for an entry it may send more than once) a retry answers the stored entry, adding nothing."""
        weight_id = payload.get("id", None)
        if weight_id is not None and not (isinstance(weight_id, str) and CLIENT_ID.fullmatch(weight_id)):
            raise ApiError(400, "id must be 1-64 letters, digits or dashes")
        kg = _bounded(payload, "weight_kg", *WEIGHT_KG)
        zone = _zone(payload.get("zone") or self.data.time_zone)
        measured = _time(payload["time"], "time") if payload.get("time") else self.clock().astimezone(zone)
        if measured > self.clock() + CLOCK_SKEW:
            raise ApiError(400, "a weight's time can't be in the future")
        weight_id = weight_id or secrets.token_hex(8)
        with self.data.transaction():
            self._set_time_zone(zone if payload.get("zone") else None)
            self.weights.type_in(weight_id, measured, kg)
        return {"weight": _weight(self.weights.typed(weight_id)), "budget": self._today_budget(zone)}

    def _weights(self, query: dict) -> dict:
        """The weights measured in the last `days` (default 30), typed in or synced, oldest first."""
        days = query.get("days") or "30"
        if not days.isdigit() or not 1 <= int(days) <= WEIGHTS_DAYS_MAX:
            raise ApiError(400, f"days must be a whole number from 1 to {WEIGHTS_DAYS_MAX}")
        since = self.clock() - timedelta(days=int(days))
        return {"weights": [_weight(w) for w in self.weights.between(since)]}

    def _timed_estimate(self, photo: bytes | None, mime: str | None, caption: str | None,
                        revision: Revision | None = None, marked: bool = False):
        """Calls the model, if the owner agreed to it, and logs how long it took, whether or not it worked."""
        model = self.model_if_agreed()
        if model is None:
            raise ApiError(503, "no model configured on the server (OPENROUTER_API_KEY)")
        started = self._server.timer()
        try:
            items = model.estimate_meal(photo, mime, caption, revision, marked)
            error = None if items else "the model found no food"
        except ModelError as e:
            items, error = None, str(e)
        ms = round((self._server.timer() - started) * 1000)
        # Timing only: no food, caption or calories in the log.
        print(f"meal estimate: {ms / 1000:.1f} s, " + (f"failed: {error}" if error else "ok"), flush=True)
        if error:
            raise ApiError(502, f"couldn't estimate the meal: {error}")
        return items, ms

    def _meal(self, meal_id: str) -> dict:
        """A live meal as the routes answer it; 404 if it is gone, which it can be since the caller last looked."""
        row = self.data.row("meal", "eaten_utc, eaten_offset, caption, items, total_kcal, notes, not_eaten", LIVE_MEAL,
                            (meal_id,))
        if row is None:
            raise ApiError(404, "no such meal")
        eaten, offset, caption, items, total, notes, not_eaten = row
        local = datetime.fromisoformat(eaten).astimezone(timezone(timedelta(seconds=offset)))
        return {"id": meal_id, "time": local.isoformat(), "caption": caption, "items": json.loads(items),
                "total_kcal": total, "notes": json.loads(notes or "[]"), "not_eaten": json.loads(not_eaten or "[]")}

    def _today_budget(self, zone: ZoneInfo) -> dict:
        """The budget for today in `zone`: what meal changes answer with."""
        _, start, end = self._day(zone)
        return self._budget(start, end)

    def _budget(self, start: datetime, end: datetime) -> dict:
        """The day's budget. `burn` includes the day's burn correction (weekly recalibration); the target is that burn
        less the deficit, never below the floor, and a correction never takes it below weekly.RECAL_FLOOR."""
        [(eaten,)] = self._meals_between("COALESCE(SUM(total_kcal), 0)", start, end)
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
        (None, None) without a profile or fresh measured burn. "fitbit" means measured, by any device: apps know it by that name."""
        profile_burn = self._profile_burn(self._budget_settings()["activity_factor"])
        burn = self._measured_burn(start, end, profile_burn)
        if burn is not None:
            return burn, "fitbit"
        return (profile_burn, "profile") if profile_burn is not None else (None, None)

    def _status(self) -> dict:
        """Newest sample per type and source, so the app can show what has stopped flowing, but not of a device that is no longer
        theirs; how late the devices they have usually are; and the revision running, so a deploy can be confirmed."""
        rows = self.data.rows("health_record", "type, source, MAX(COALESCE(end_utc, start_utc)) AS newest, COUNT(*)",
                              then="GROUP BY type, source HAVING newest > ?", args=(self.devices.since,))
        order = list(TYPES)
        rows.sort(key=lambda r: (order.index(r[0]) if r[0] in order else len(order), r[1]))
        return {
            "revision": self._server.revision,
            "last_upload": self.data.about("last_upload_at"),
            "types": [{"type": t, "source": src, "newest": newest, "count": n} for t, src, newest, n in rows],
            "has_watch": self.devices.has_watch,
            "delays": self.devices.delays(),
        }

    def _setup(self) -> dict:
        """Whether the circle works, for whoever runs the server: times and the app's versions only, and nothing about the
        owner's health, not even which kinds of data there are."""
        report = self._server.store.phone_report(self.data.circle_id)
        return {"last_upload": self.data.about("last_upload_at"),
                "phone_paired": self._server.store.paired_at(self.data.owner_id),
                "app": report and report.app_state()}

    def _phone_report(self, payload: dict, phone: str) -> dict:
        """Keeps what the owner's phone says about itself, in place of what it said before. One that a newer report of that phone overtook
        changes nothing. `phone`: the hash of its token."""
        report = phones.read(payload, self.clock())
        with self.data.transaction():
            self._still_agreed()
            # Nor may a phone just replaced leave one: the new phone counts its own from 1, so its reports would look older.
            if self._server.store.phone(phone) is None:
                raise ApiError(401, "this phone was just unpaired")
            kept = self._server.store.phone_report(self.data.circle_id)
            if kept and kept.number > report.number:
                return {"reported": kept.reported_at}
            self.data.add("phone_report", "REPLACE", **report.row())
            if report.can_notify:
                self.notifications_off.is_over()
        return {"reported": report.reported_at}

    def _start_move(self) -> dict:
        """A code for the owner's phone to show their new one."""
        code, expires = self._server.moves.start(self.data.owner_id)
        return {"code": code, "expires": utc_text(expires)}

    def _move(self) -> dict:
        """The numbers to pick from, null until the new phone has scanned the code; `expires` null with no move under way."""
        numbers, expires = self._server.moves.choices(self.data.owner_id)
        return {"numbers": numbers, "expires": utc_text(expires) if expires else None}

    def _pick_number(self, payload: dict) -> dict:
        number = _whole(payload.get("number"), "number", NUMBERS[0], NUMBERS[-1])
        return {"result": self._server.moves.pick(self.data.owner_id, number)}

    def _samples(self, query: dict) -> dict:
        """Stored samples of one type, oldest first, from `since` (an ISO time) when given."""
        kind = query.get("type")
        if kind not in TYPES:
            raise ApiError(400, f"type must be one of {', '.join(TYPES)}")
        since = utc_text(_time(query["since"], "since")) if query.get("since") else ""
        rows = self.data.rows("health_record", "key, source, start_utc, end_utc, start_offset, end_offset, value, detail, device_type",
                              "type = ? AND start_utc >= ?", (kind, since), "ORDER BY start_utc, key")
        return {"samples": [
            {"id": None if key == _own_key(src, kind, start) else key, "type": kind, "source": src, "start": start, "end": end, "start_offset": so,
             "end_offset": eo, "value": value, "detail": json.loads(detail) if detail else None, "device_type": device}
            for key, src, start, end, so, eo, value, detail, device in rows
        ]}


def _guess(limit: GuessLimit, caller: str, right: Callable[[], bool]) -> bool:
    """Whether a code sent from outside is `right`; ApiError(429) after too many wrong ones."""
    try:
        return limit.guess(caller, right)
    except TooManyGuesses as e:
        raise ApiError(429, f"too many wrong codes; try again in {math.ceil(e.wait / timedelta(minutes=1))} min")


@dataclass(frozen=True)
class Request:
    query: dict
    body: bytes
    id: str | None  # what stands for `<id>` in the route's path
    by_owner: bool
    person: int  # who asks
    phone: str  # the hash of the token they ask with

    @property
    def json(self) -> dict:
        payload = _json(self.body)
        if not self.by_owner:
            # A `zone` says where the owner is; a caregiver's phone may be in another country.
            payload.pop("zone", None)
        return payload


def _asked_zone(c: CircleCoach, r: Request) -> ZoneInfo:
    return _zone(r.query.get("zone") or c.data.time_zone)


# Who may use a route (`coach/store.py`): holding one of the roles is enough. The admin
# role alone reaches only SEES_SETUP, never health data.
SEES_SETUP = VIEWS | {ADMIN}

# The only paths that answer before the owner has agreed (`coach/consent.py`): everything else would store or need their data.
BEFORE_AGREEING = frozenset({"/consent", "/setup"})
# Those that also answer while coach is turned off.
WHILE_OFF = frozenset({"/turn-off", "/turn-on", "/notifications/delivered"})

# Every route about one circle: (method, path, who may use it, answer(circle, request)). The first that matches answers.
# A new one also goes in tests/test_circles.py, which checks that it can't reach another circle, and tests/test_roles.py,
# which checks who can use it.
ROUTES = (
    ("GET", "/consent", OWNS, lambda c, r: c._consent()),
    ("POST", "/consent", OWNS, lambda c, r: c.answer_consent(r.json)),
    ("POST", "/turn-off", OWNS, lambda c, r: c.turning_off.turn_off()),
    ("POST", "/turn-on", OWNS, lambda c, r: c.turning_off.turn_on()),
    ("POST", "/days-off", OWNS, lambda c, r: c.turning_off.add_days(r.json)),
    ("POST", "/notifications/test", OWNS, lambda c, r: c.send_test()),
    ("POST", "/notifications/phone", OWNS, lambda c, r: c._phone_notice(r.json)),
    ("POST", "/notifications/delivered", OWNS, lambda c, r: c._confirm(r.json)),
    ("GET", "/notifications", OWNS, lambda c, r: c._notifications(r.query)),
    ("POST", "/samples", OWNS, lambda c, r: c._ingest(r.json)),
    ("GET", "/samples", VIEWS, lambda c, r: c._samples(r.query)),
    ("GET", "/home", VIEWS, lambda c, r: c.home(r.person)),
    ("GET", "/activity", VIEWS, lambda c, r: c._activity(r.query)),
    ("GET", "/charts", VIEWS, lambda c, r: c._charts(r.query)),
    ("GET", "/today", VIEWS, lambda c, r: c._today(r.query)),
    ("GET", "/setup", SEES_SETUP, lambda c, r: c._setup()),
    ("GET", "/status", VIEWS, lambda c, r: c._status()),
    ("POST", "/meals", OWNS, lambda c, r: c._add_meal(r.json)),
    ("GET", "/meals/recent", VIEWS, lambda c, r: c._recent_meals_distinct()),
    ("GET", "/meals", VIEWS, lambda c, r: c._meals(r.query)),
    ("POST", "/meals/<id>/estimate", OWNS, lambda c, r: c._re_estimate_meal(r.id, r.json)),
    ("PUT", "/meals/<id>", OWNS, lambda c, r: c._edit_meal(r.id, r.json)),
    ("DELETE", "/meals/<id>", OWNS, lambda c, r: c._delete_meal(r.id, r.query)),
    ("POST", "/weights", OWNS, lambda c, r: c._add_weight(r.json)),
    ("GET", "/weights", VIEWS, lambda c, r: c._weights(r.query)),
    ("GET", "/blood-pressure/say", OWNS, lambda c, r: c._can_say_pressure()),
    ("POST", "/blood-pressure/say", OWNS, lambda c, r: c._hear_pressure(r.json)),
    ("POST", "/blood-pressure/said", OWNS, lambda c, r: c._add_spoken_pressure(r.json, r.person)),
    ("POST", "/phone/unlocks", OWNS, lambda c, r: c._add_unlock(r.json)),
    ("POST", "/phone/report", OWNS, lambda c, r: c._phone_report(r.json, r.phone)),
    ("POST", "/phone/move", OWNS, lambda c, r: c._start_move()),
    ("GET", "/phone/move", OWNS, lambda c, r: c._move()),
    ("POST", "/phone/move/pick", OWNS, lambda c, r: c._pick_number(r.json)),
    ("GET", "/reminders", VIEWS, lambda c, r: c._to_dos(_asked_zone(c, r), r.by_owner)),
    ("POST", "/reminders/<id>/done", OWNS, lambda c, r: c._reminder_done(unquote(r.id))),
    ("POST", "/caregivers/<id>/stop", OWNS, lambda c, r: c._stop_sharing(r.id)),
    ("GET", "/rises", VIEWS, lambda c, r: c._rises(r.query)),
    ("POST", "/rises/declined", OWNS, lambda c, r: c._decline_rise(r.json)),
    ("GET", "/medicines", VIEWS, lambda c, r: c.medication.today()),
    ("POST", "/medicines/sync", OWNS, lambda c, r: c._sync_doses(r.json, r.person)),
    ("POST", "/doses/<id>/taken", OWNS, lambda c, r: c.medication.answer(r.id, r.person, taken=True)),
    ("POST", "/doses/<id>/undo", OWNS, lambda c, r: c.medication.answer(r.id, r.person, taken=False)),
    ("POST", "/alerts/<id>/answer", CARES, lambda c, r: {"alert": c.alerts.answer(_id(r.id), r.person, r.json.get("answer"),
                                                                                  r.json.get("count"))}),
    ("POST", "/bugs", OWNS, lambda c, r: c._add_bug(r.json)),
    ("GET", "/bugs", OWNS, lambda c, r: c._bugs()),
    ("PUT", "/profile", CHANGES, lambda c, r: c.change_setting("profile", r.json, r.person)),
    ("GET", "/profile", VIEWS, lambda c, r: c._profile()),
    ("PUT", "/settings/budget", CHANGES, lambda c, r: c.change_setting("budget", r.json, r.person)),
    ("GET", "/settings/budget", VIEWS, lambda c, r: c._budget_settings_answer()),
    ("PUT", "/settings/meal-windows", CHANGES, lambda c, r: c.change_setting("meal_windows", r.json, r.person)),
    ("GET", "/settings/meal-windows", VIEWS, lambda c, r: c._meal_window_settings()),
    ("PUT", "/settings/walk-times", CHANGES, lambda c, r: c.change_setting("walk_times", r.json, r.person)),
    ("GET", "/settings/walk-times", VIEWS, lambda c, r: {"times": c._walk_times()}),
    ("PUT", "/settings/sleep", CHANGES, lambda c, r: c.change_setting("sleep", r.json, r.person)),
    ("GET", "/settings/sleep", VIEWS, lambda c, r: {**c._sleep_settings(), "has_watch": c.devices.has_watch}),
    ("PUT", "/settings/modules", CHANGES, lambda c, r: c.change_setting("modules", r.json, r.person)),
    ("PUT", "/settings/home", CHANGES, lambda c, r: c.change_setting("home", r.json, r.person)),
    ("GET", "/settings/modules", VIEWS, lambda c, r: c._modules()),
    ("GET", "/settings/changes", VIEWS, lambda c, r: c.changes(r.person)),
)


def _id(text: str) -> int:
    """A number in a path; -1, which is nothing's, for anything else."""
    return int(text) if re.fullmatch("[0-9]{1,18}", text, re.ASCII) else -1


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
        raise ApiError(400, f"{field} must be a number from {low} to {high}", field)
    return value


def _photo(payload: dict) -> tuple[bytes | None, str | None, bool]:
    """The meal photo in a request, its type and whether the user marked what they ate on it; (None, None, False)
    without one."""
    marked = payload.get("marked", False)
    if not isinstance(marked, bool):
        raise ApiError(400, "marked must be true or false")
    try:
        photo = base64.b64decode(str(payload.get("photo") or ""), validate=True) or None
    except (binascii.Error, ValueError):
        raise ApiError(400, "photo must be base64")
    if photo is None:
        return None, None, False
    mime = str(payload.get("mime") or "image/jpeg")
    if mime not in ("image/jpeg", "image/png", "image/webp"):
        raise ApiError(400, "photo must be JPEG, PNG or WebP")
    return photo, mime, marked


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
        items.append({"name": name, "kcal": _whole(i.get("kcal"), "kcal", *ITEM_KCAL)})
    return items


def _model_items(items: list) -> tuple[MealItem, ...]:
    """A meal's stored items as the model gets them."""
    return tuple(MealItem(i["name"], i["kcal"]) for i in items)


def _refuse_older(made: str, changed_at: str | None) -> None:
    """The change the owner made last wins, whichever arrives first. The same moment is the same change, sent again."""
    if changed_at is not None and made < changed_at:
        raise ApiError(409, "the meal was changed after that")


def _with_notes(notes: list[str], said: list[str]) -> list[str]:
    """A meal's `notes` and then those `said` now, but for the first of them that it ends with: that is a retry whose answer got lost."""
    again = next(n for n in range(len(said), -1, -1) if notes[len(notes) - n:] == said[:n])
    return notes + said[again:]


def _still_off(not_eaten: list, before: list, after: list) -> list:
    """The `not_eaten` items still off once a meal's items went from `before` to `after`: one whose dish is new among
    the items was put back. A dish that was there all along is another helping of the same food."""
    back = {_dish(i) for i in after} - {_dish(i) for i in before}
    return [i for i in not_eaten if _dish(i) not in back]


def _without(estimate: list, off: list, before: list) -> list:
    """The `estimate` without the dishes in `off`, except any the meal had `before` it (another helping)."""
    gone = {_dish(i) for i in off} - {_dish(i) for i in before}
    return [i for i in estimate if _dish(i) not in gone]


def _dish(item: dict) -> str:
    """The food an item names, without its portion: "Pounded yam, 1 wrap" is "pounded yam"."""
    return item["name"].split(",")[0].strip().casefold()


def _named_in(note: str, item: dict) -> bool:
    """Whether the user's `note` mentions the item's dish, by any word of its name."""
    words = lambda text: {w for w in re.findall(r"\w+", text.casefold()) if len(w) > 2}
    return bool(words(note) & words(_dish(item)))


def _said_in_app(alert: dict) -> dict[str, list[str]]:
    """What an alert is about as the app shows it, a line each; the web pages set the owner's time apart. `lines` is for an app that shows
    `since_said` below them. `about` is for one from before it (#93), which says there since when someone else is checking on its own phone's
    clock, so what is said of the times mustn't cover that one."""
    lines, whose, checking = [*alert["about"], *filter(None, (alert["there"], alert["asleep"]))], alert["whose_times"], alert["checking"]
    before = f"Days and times above are where {alert['who']} is." + (" The time below is yours." if checking and not checking["you"] else "")
    return {"lines": [*lines, whose] if whose else lines, "about": [*lines, before] if whose else lines}


def _eaten_local(eaten_utc: str, offset: int) -> datetime:
    """A meal's stored time on the clock where it was eaten."""
    return datetime.fromisoformat(eaten_utc).astimezone(timezone(timedelta(seconds=offset)))


def _sleep_window(sleep: dict) -> engine.SleepWindow | None:
    """The set night from the sleep settings, None before the user has set them."""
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


def _weight(w: Weight) -> dict:
    return {"id": w.id, "weight_kg": w.kg, "time": w.at.isoformat(), "source": w.source}


def _same_weight(sent: float, current: float) -> bool:
    """Whether a profile was saved with the weight it had: `current`, or that as an older app shows it and sends it back,
    in whole pounds."""
    shown = math.floor(current / KG_PER_LB + 0.5) * KG_PER_LB
    return min(abs(sent - current), abs(sent - shown)) < 1e-6


def _dicts(value, field: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ApiError(400, f"{field} must be a list of objects")
    return value


def _whole(value, field: str, low: int, high: int) -> int:
    """A whole number from low to high; JSON true/false and decimals are refused."""
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiError(400, f"{field} must be a whole number from {low} to {high}", field)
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
    series = [{"time": utc_text(_time(p.get("time"), "series time")), "bpm": _number(p, "bpm", "heart_rate")}
              for p in _list(s, "series", "heart_rate")]
    if not series:
        raise ApiError(400, "heart_rate sample needs at least one reading in series")
    return round(sum(p["bpm"] for p in series) / len(series), 1), {"series": series}


def _sleep(s, start, end):
    """value: minutes from session start to end; detail keeps the stages (awake, light, deep, rem, ...)."""
    stages = [{"start": utc_text(_time(p.get("start"), "stage start")),
               "end": utc_text(_time(p.get("end"), "stage end")),
               "stage": str(p.get("stage", "unknown"))} for p in _list(s, "stages", "sleep")]
    return _minutes(start, end), {"stages": stages}


def _exercise(s, start, end):
    """value: minutes; detail keeps Health Connect's exercise type code."""
    return _minutes(start, end), {"exercise_type": int(_number(s, "exercise_type", "exercise"))}


def _blood_pressure(s, start, end):
    """value: systolic; detail has diastolic, both in mmHg."""
    return _number(s, "systolic", "blood_pressure"), {"diastolic": _number(s, "diastolic", "blood_pressure")}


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
    "blood_pressure": (INSTANT, _blood_pressure),
    "weight": (INSTANT, lambda s, a, b: (_number(s, "kg", "weight"), None)),
    "spo2": (INSTANT, lambda s, a, b: (_number(s, "percent", "spo2"), None)),
}


def _sample_row(s, now: datetime) -> dict:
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
    start_text = utc_text(start)
    return {"key": str(s["id"]) if s.get("id") else _own_key(source, kind, start_text), "type": kind, "source": source,
            "start_utc": start_text, "end_utc": utc_text(end) if end else None,
            "start_offset": _offset(s.get("start_offset"), "start_offset"),
            "end_offset": _offset(s.get("end_offset"), "end_offset"), "value": value, "received_at": utc_text(now),
            "detail": json.dumps(detail) if detail is not None else None, "device_type": device_type(s.get("device_type"))}


def _own_key(source: str, kind: str, start: str) -> str:
    """The key of a record that came without an id of its own."""
    return f"{source}|{kind}|{start}"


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
# What a phone sends before it is paired: small, and without a token.
UNPAIRED = frozenset({"/pair", "/phone/move/scan"})
# The app, for a phone that scanned the code of a move.
MOVE_APK = re.compile(r"/move/([^/]+)/coach\.apk")
# Likewise, for one that opened the admin's link.
START_APK = re.compile(r"/start/([^/]+)/coach\.apk")


def _caller(peer: str, headers) -> str:
    """Who sent a request, as the limits on guessing count them: an address, or an IPv6 /64, which one home or server has
    to itself. From the proxy on this machine (Caddy, on the public server) that is the last address in
    X-Forwarded-For, the one the proxy added; from anywhere else the header is only a claim."""
    if ipaddress.ip_address(peer).is_loopback and headers.get("X-Forwarded-For"):
        peer = headers["X-Forwarded-For"].rsplit(",", 1)[-1].strip()
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return peer
    return str(ipaddress.ip_network((address, 64), strict=False)) if address.version == 6 else peer


def make_http_server(coach: Coach, host: str, port: int) -> ThreadingHTTPServer:
    web = Web(coach, PEOPLE_ROUTES + OVERVIEW_ROUTES + NOTIFICATIONS_OFF_ROUTES + NUDGE_ROUTES + BLOOD_PRESSURE_ROUTES + FIRST_UP_ROUTES + ALERT_ROUTES + MEDICINE_ROUTES + LAB_ROUTES + COPY_ROUTES,
              cards)

    class Handler(BaseHTTPRequestHandler):
        def _serve(self):
            if (self.command, urlsplit(self.path).path) == ("GET", "/events"):
                return self._stream()
            if (self.command, urlsplit(self.path).path) == ("GET", "/app/apk"):
                return self._apk()
            if self.command == "GET" and (move := MOVE_APK.fullmatch(urlsplit(self.path).path)):
                return self._apk(move=move[1])
            if self.command == "GET" and (link := START_APK.fullmatch(urlsplit(self.path).path)):
                return self._apk(link=link[1])
            length = int(self.headers.get("Content-Length") or 0)
            if web.has(urlsplit(self.path).path):
                page = web.handle(self.command, self.path, self.headers,
                                  self.rfile.read(length) if length <= web.largest(urlsplit(self.path).path, self.headers) else None,
                                  _caller(self.client_address[0], self.headers))
                data = page.html if isinstance(page.html, bytes) else page.html.encode()
                self.send_response(page.status)
                for name, value in (*page.headers, ("Content-Length", str(len(data)))):
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)
                return
            unpaired = urlsplit(self.path).path in UNPAIRED
            if length > (FORM_MAX if unpaired else MAX_BODY):
                status, payload = 413, {"error": "body too large"}
            elif length and not unpaired and (refused := coach.refused(self.headers)):
                # Anyone can reach the public server: a stranger's upload is read, so they get the answer, but not kept.
                while length > 0 and (chunk := self.rfile.read(min(length, 64 * 1024))):
                    length -= len(chunk)
                status, payload = refused.status, {"error": refused.message}
            else:
                status, payload = coach.handle(self.command, self.path, self.headers, self.rfile.read(length),
                                               _caller(self.client_address[0], self.headers))
            self._json(status, payload)

        def _json(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _apk(self, **by):
            try:
                release, apk = coach.app_build(self.headers, **by)
            except ApiError as e:
                return self._json(e.status, {"error": e.message})
            with apk:
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Length", str(release.size))
                self.end_headers()
                try:
                    shutil.copyfileobj(apk, self.wfile)
                except OSError:
                    pass  # The phone went away; it asks again at its next sync.

        def _stream(self):
            try:
                events = coach.events(self.headers)
            except ApiError as e:
                return self._json(e.status, {"error": e.message})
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
