"""The database behind the coach. `Store` is the file; `CircleData` is one circle's part of it, and the only way the
routes, the scheduler and the pollers reach a circle's rows: it adds the circle to every statement itself, so a query
can't forget it. What caregivers are told on their page is `Store`'s, though a `notification`: it is a person's, whatever circles
they are in. Who may reach a circle at all (`membership`, `phone`) is `Store`'s: it is asked before there is one. So is
what the admin page shows, which spans circles: `Store` reads modules, which Home, bug reports, what phones say about themselves and
when each kind of record last arrived, but no health data."""
import hashlib
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from coach import consent, schema, upgrade
from coach.engine import SleepWindow
from coach.local_time import OwnTime
from coach.phones import COLUMNS, PhoneReport

# How long a database call waits for another process's lock, in seconds.
DB_TIMEOUT = 10

# What a person can be to a circle (`Store.roles`, GLOSSARY.md). A primary caregiver is a caregiver too.
OWNER, PRIMARY, CAREGIVER, ADMIN = "owner", "primary caregiver", "caregiver", "admin"

# Who may see a circle's health data, and who may also change its settings: holding one of the roles is enough.
CHANGES = frozenset({OWNER, PRIMARY})
VIEWS = CHANGES | {CAREGIVER}
# Only the owner: what their own phone sends and is sent, and who sees the data.
OWNS = frozenset({OWNER})
# Only a caregiver: an alert is about the owner, not for them.
CARES = frozenset({CAREGIVER})

# What the record of settings changes calls an admin from outside the circle, in the privacy notice's words.
SET_IT_UP = "The person who set the app up"

# For a `person`: whether their own phone, paired as an owner's, keeps their time zone up to date.
ON_PHONE = "(id IN (SELECT owner_id FROM circle) AND id IN (SELECT person_id FROM phone WHERE read_only = 0 AND revoked_at IS NULL))"

# A browser stays signed in this long after its last visit; a request for a link is kept this long.
SESSION_KEPT = timedelta(days=30)
# How long an owner who turned off coach can turn it back on; then the circle is deleted.
OFF_KEPT = timedelta(days=30)
# What a deleted account is called where another circle's history still mentions it.
LEFT = "Someone who left"
REQUEST_KEPT = timedelta(days=30)
# What caregivers are told on their page: about access, and about the owner's health, which goes when their access does.
ACCESS, ABOUT_HEALTH = "access", ("refill", "digest", "outcome", "phone_back", "glucose_low", "glucose_high", "alert")
ON_THE_PAGE = (ACCESS, "refill", "digest", "outcome", "phone_back", "glucose_low", "glucose_high")
# A caregiver's page shows what they were told for at most this long.
NOTICE_KEPT = timedelta(days=90)
# What a caregiver can choose about alerts, in the order of `Caregiver`'s fields.
WANTS = ("not_up", "high_pressure", "high_pressure_wakes", "phone_offline", "phone_back", "glucose")


def hashed(secret: str) -> str:
    """How a token, code or link is stored."""
    return hashlib.sha256(secret.encode()).hexdigest()


@dataclass(frozen=True)
class Caregiver:
    """Someone's place in a circle, as the admin page shows it. `alias`: what the circle calls them; `is_allowed`: whether
    they can see it yet."""
    person_id: int
    account_name: str
    alias: str
    is_primary: bool
    is_allowed: bool
    wake_me: bool = False  # alerts about this owner go through their quiet hours
    not_up: bool = True  # they are told when this owner isn't up yet
    high_pressure: bool = True  # they are told of a very high blood pressure
    high_pressure_wakes: bool = True  # that one goes through their quiet hours
    phone_offline: bool = True  # they are told when this owner's phone has been offline for long
    phone_back: bool = True  # and when it is back
    glucose: bool = False  # they are told of low and very high glucose
    alerts_asked: bool = False  # they have been asked which alerts they want


@dataclass(frozen=True)
class Joined:
    """Someone who used an invitation."""
    circle_id: int
    person_id: int


@dataclass(frozen=True)
class Ended:
    """A place in a circle that ended, for the admin page. `ended_by`: a person id."""
    person_id: int
    ended_at: str
    ended_by: int
    was_allowed: bool


@dataclass(frozen=True)
class Preferences:
    """A person's own, the same in every circle: quiet hours as local HH:MM (both or neither), one of `schema.CADENCES`, and whether
    messages may also be spoken."""
    time_zone: str
    quiet_start: str | None
    quiet_end: str | None
    digest_cadence: str
    voice: bool

    def is_quiet(self, now: datetime) -> bool:
        """Whether it is in their quiet hours, by the clock where they are."""
        if not self.quiet_start:
            return False
        zone = ZoneInfo(self.time_zone)
        # When the clocks go back an hour comes twice. All of the second goes by how the first ended, so quiet hours neither break
        # off nor start again.
        while now.astimezone(zone).fold:
            now -= timedelta(minutes=1)
        return self.is_quiet_at(now.astimezone(zone).time())

    def is_quiet_at(self, clock: time) -> bool:
        """Whether this time of day is in their quiet hours."""
        return bool(self.quiet_start) and clock in SleepWindow(time.fromisoformat(self.quiet_start), time.fromisoformat(self.quiet_end))


@dataclass(frozen=True)
class Session:
    """A signed-in browser. `admin_until`: until when it may use the admin page at most (UTC text), if it gave a code."""
    person_id: int
    admin_until: str | None


@dataclass(frozen=True)
class SignInRequest:
    """Someone waiting for a link: `person_id` when the server knows who, else the name they typed."""
    id: int
    person_id: int | None
    typed_name: str | None
    browser: str
    asked_at: str


class Store:
    def __init__(self, path: Path, now: datetime):
        """Opens the database, making it if it is new and upgrading it if it is older. Raises upgrade.UpgradeError,
        with the file as it was, if it can't be upgraded."""
        # One connection for every thread. Re-entrant, so a query inside a transaction is part of it.
        self._lock = threading.RLock()
        self._open = False
        # Deleted text may still be in the write-ahead log: another process was reading when it was last emptied.
        self._log_waiting = False
        # Likewise for rebuilding the file after a circle was deleted.
        self._to_compact = False
        self.path = Path(path)
        self._db = sqlite3.connect(path, check_same_thread=False, timeout=DB_TIMEOUT)
        try:
            # Off by default in SQLite, and per connection.
            self._db.execute("PRAGMA foreign_keys=ON")
            # What is deleted or rewritten is overwritten with zeros, not left readable in free space.
            self._db.execute("PRAGMA secure_delete=ON")
            upgrade.bring_up_to_date(self._db, self.path, now)
            # WAL lets `python -m coach pair-code` write while the server is running.
            self._db.execute("PRAGMA journal_mode=WAL")
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def transaction(self):
        """Everything inside happens together or not at all, with no other thread in between. One inside another is part
        of the outer one."""
        with self._lock:
            if self._open:
                yield self._db
                return
            self._open = True
            try:
                with self._db:
                    yield self._db
            finally:
                self._open = False

    def read(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # Who there is ---------------------------------------------------------------------

    def add_person(self, account_name: str, is_admin: bool) -> int:
        with self.transaction() as db:
            return schema.add_person(db, account_name, is_admin)

    def add_circle(self, now: datetime, owner_name: str, owner: int | None = None) -> int:
        """A new circle for `owner`, by default a new person of that name."""
        with self.transaction() as db:
            return schema.add_circle(db, now, owner_name=owner_name, owner=owner)[0]

    def add_caregiver(self, circle_id: int, person_id: int, name: str, now: datetime, is_primary: bool,
                      owner_alias: str | None) -> None:
        """Gives a person a place in a circle that isn't their own, or theirs back once it ended (ValueError if they are
        in it). They see nothing until `allow`."""
        if self.own_circle(person_id) == circle_id:
            raise ValueError("an owner can't be a caregiver in their own circle")
        with self.transaction() as db:
            if not self.has_place(person_id):
                # A browser still signed in from before may not be theirs any more.
                self.sign_out_everywhere(person_id)
            db.execute("DELETE FROM notification WHERE circle_id = ? AND recipient_id = ? AND kind = 'access'", (circle_id, person_id))
            # `ended_by` stays, so `needs_owner` still knows, until they are allowed.
            if not db.execute("INSERT INTO membership (circle_id, person_id, is_primary, caregiver_circle_alias,"
                              " owner_alias, joined_at) VALUES (?, ?, ?, ?, ?, ?)"
                              " ON CONFLICT DO UPDATE SET is_primary = excluded.is_primary,"
                              " caregiver_circle_alias = excluded.caregiver_circle_alias, joined_at = excluded.joined_at,"
                              " owner_alias = COALESCE(excluded.owner_alias, owner_alias), allowed_at = NULL, ended_at = NULL"
                              " WHERE ended_at IS NOT NULL",
                              (circle_id, person_id, int(is_primary), name, owner_alias,
                               schema.utc_text(now))).rowcount:
                raise ValueError("they are in this circle already")

    def needs_owner(self, circle_id: int, person_id: int) -> bool:
        """Whether only the owner can let this caregiver in: the owner was the one who removed them."""
        return bool(self.read("SELECT 1 FROM membership JOIN circle ON circle.id = circle_id WHERE circle_id = ?"
                              " AND person_id = ? AND ended_by = owner_id", (circle_id, person_id)))

    def end_access(self, circle_id: int, person_id: int, by: int, now: datetime) -> None:
        """Ends a caregiver's access to a circle, at once: a session gives none by itself. With no other place, circle or
        admin role left, their sign-in links stop working too, and a browser still signed in shows only that it ended."""
        needs_owner = self.needs_owner(circle_id, person_id)
        with self.transaction() as db:
            db.execute("UPDATE membership SET ended_at = ?, ended_by = CASE WHEN ? THEN ended_by ELSE ? END"
                       " WHERE circle_id = ? AND person_id = ? AND ended_at IS NULL",
                       (schema.utc_text(now), needs_owner, by, circle_id, person_id))
            db.execute("DELETE FROM invitation WHERE circle_id = ? AND used_by = ?", (circle_id, person_id))
            db.execute(f"DELETE FROM notification WHERE circle_id = ? AND recipient_id = ? AND kind IN {ABOUT_HEALTH}", (circle_id, person_id))
            db.execute("DELETE FROM notifications_off_dismissed WHERE circle_id = ? AND person_id = ?", (circle_id, person_id))
            if not self.has_place(person_id):
                db.execute("DELETE FROM one_time_code WHERE person_id = ? AND purpose = 'sign_in'", (person_id,))

    def has_place(self, person_id: int) -> bool:
        """Whether signing in shows a person anything: a circle, one they wait to be let into, or the admin page."""
        return bool(self.read("SELECT 1 FROM person WHERE id = ? AND (is_admin OR id IN (SELECT owner_id FROM circle)"
                              " OR id IN (SELECT person_id FROM membership WHERE ended_at IS NULL))", (person_id,)))

    def allow(self, circle_id: int, person_id: int, now: datetime) -> None:
        """The owner lets a caregiver see the circle. Allowing twice keeps the first time."""
        with self.transaction() as db:
            db.execute("UPDATE membership SET allowed_at = ?, ended_by = NULL WHERE circle_id = ? AND person_id = ? AND allowed_at IS NULL"
                       " AND ended_at IS NULL",
                       (schema.utc_text(now), circle_id, person_id))
            db.execute("DELETE FROM invitation WHERE circle_id = ? AND used_by = ?", (circle_id, person_id))

    def set_owner_alias(self, circle_id: int, person_id: int, name: str) -> None:
        """What a caregiver calls the circle's owner, from now on."""
        with self.transaction() as db:
            db.execute("UPDATE membership SET owner_alias = ? WHERE circle_id = ? AND person_id = ?", (name, circle_id, person_id))

    # Invitations ----------------------------------------------------------------------

    def add_invitation(self, token_hash: str, circle_id: int, name: str, is_primary: bool, expires: datetime) -> None:
        with self.transaction() as db:
            db.execute("INSERT INTO invitation (token_hash, circle_id, caregiver_circle_alias, is_primary, expires_at)"
                       " VALUES (?, ?, ?, ?, ?)", (token_hash, circle_id, name, int(is_primary), schema.utc_text(expires)))

    def invited_to(self, token_hash: str, now: datetime) -> int | None:
        """The circle an invitation is to; None if there is none, or it was used or expired."""
        return next((c for (c,) in self.read("SELECT circle_id FROM invitation WHERE token_hash = ? AND used_by IS NULL"
                                             " AND expires_at > ?", (token_hash, schema.utc_text(now)))), None)

    def join(self, token_hash: str, person_id: int | None, typed_name: str, now: datetime) -> Joined | None:
        """Uses up an invitation: gives `person_id`, or a new person called `typed_name`, a place that waits for the
        owner. Someone who had a place before keeps the circle's name for them, so they can't come back as someone else. None if it can't be used; ValueError, with nothing changed, for someone in the circle already."""
        with self.transaction() as db:
            circle_id = self.invited_to(token_hash, now)
            if circle_id is None:
                return None
            [(name, is_primary)] = self.read("SELECT caregiver_circle_alias, is_primary FROM invitation WHERE token_hash = ?",
                                             (token_hash,))
            if person_id is None:
                person_id = schema.add_person(db, typed_name)
            name = self.alias(circle_id, person_id) or name
            self.add_caregiver(circle_id, person_id, name, now, bool(is_primary), None)
            db.execute("UPDATE invitation SET used_by = ?, typed_name = ? WHERE token_hash = ?", (person_id, typed_name, token_hash))
        return Joined(circle_id, person_id)

    def used_invitation(self, circle_id: int, person_id: int) -> tuple[str, str] | None:
        """The owner's invitation that someone waiting to be let in used: (whom it was for, the name they gave). None if the
        admin added them."""
        return next(iter(self.read("SELECT caregiver_circle_alias, typed_name FROM invitation WHERE circle_id = ? AND used_by = ?",
                                   (circle_id, person_id))), None)

    def waiting_for(self, person_id: int) -> list[str]:
        """The owners who have yet to let a person in, by the person's names for them."""
        return [self.owner_name(c, person_id) for (c,) in self.read(
            "SELECT circle_id FROM membership WHERE person_id = ? AND allowed_at IS NULL AND ended_at IS NULL ORDER BY circle_id",
            (person_id,))]

    # What a caregiver is told on their page ---------------------------------------------

    def tell(self, circle_id: int, person_id: int, text: str, now: datetime, kind: str = ACCESS, key: str | None = None) -> None:
        """Shows a caregiver, or a former one, a line until they tap OK. `kind`: one of ON_THE_PAGE; with a `key` it is told once."""
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO notification (circle_id, recipient_id, status, kind, key, title, body, screen, created_utc,"
                       " local_date, expires_utc) VALUES (?, ?, 'sent', ?, ?, ?, '', 'home', ?, ?, ?)",
                       (circle_id, person_id, kind, key, text, schema.utc_text(now), now.date().isoformat(),
                        schema.utc_text(now + NOTICE_KEPT)))

    def notices(self, person_id: int, now: datetime) -> list[tuple[int, str, int, str]]:
        """What a person has yet to say OK to, oldest first: (its id, the text, the circle it is about, its kind)."""
        return self.read(f"SELECT id, title, circle_id, kind FROM notification WHERE recipient_id = ? AND kind IN {ON_THE_PAGE} AND delivered_utc IS NULL"
                         " AND expires_utc > ? ORDER BY id", (person_id, schema.utc_text(now)))

    def notice_of(self, circle_id: int, person_id: int, kind: str) -> int | None:
        """The latest line of this kind about a circle that a person has yet to say OK to: its id."""
        return next((i for (i,) in self.read("SELECT id FROM notification WHERE circle_id = ? AND recipient_id = ? AND kind = ?"
                                             " AND delivered_utc IS NULL ORDER BY id DESC LIMIT 1", (circle_id, person_id, kind))), None)

    def notice_read(self, notice_id: int, person_id: int, now: datetime) -> None:
        with self.transaction() as db:
            db.execute(f"UPDATE notification SET delivered_utc = ? WHERE id = ? AND recipient_id = ? AND kind IN {ON_THE_PAGE}",
                       (schema.utc_text(now), notice_id, person_id))

    # Medicine reminders, which the owner's phone gives by itself -------------------------

    def doses_synced_at(self, person_id: int) -> datetime | None:
        """When someone's phone last sent the answers it had and was given what to remind of; None if it never has."""
        return next((datetime.fromisoformat(at) for (at,) in self.read(
            "SELECT doses_synced_at FROM phone WHERE person_id = ? AND read_only = 0 AND revoked_at IS NULL", (person_id,)) if at), None)

    def doses_synced(self, person_id: int, now: datetime) -> None:
        with self.transaction() as db:
            db.execute("UPDATE phone SET doses_synced_at = ? WHERE person_id = ? AND read_only = 0 AND revoked_at IS NULL",
                       (schema.utc_text(now), person_id))

    # A person's preferences, and the browsers that get a caregiver's alerts --------------

    def preferences(self, person_id: int) -> Preferences:
        """Until they choose, an owner has voice and anyone else text."""
        [(*prefers, delivery)] = self.read("SELECT time_zone, quiet_start, quiet_end, digest_cadence, delivery FROM person WHERE id = ?",
                                           (person_id,))
        if delivery is None:
            delivery = schema.TEXT if self.own_circle(person_id) is None else schema.TEXT_AND_VOICE
        return Preferences(*prefers, voice=delivery == schema.TEXT_AND_VOICE)

    def set_preferences(self, person_id: int, prefers: Preferences) -> None:
        with self.transaction() as db:
            db.execute("UPDATE person SET quiet_start = ?, quiet_end = ?, digest_cadence = ?, delivery = ? WHERE id = ?",
                       (prefers.quiet_start, prefers.quiet_end, prefers.digest_cadence,
                        schema.TEXT_AND_VOICE if prefers.voice else schema.TEXT, person_id))

    def own_time(self, person_id: int) -> OwnTime:
        """A caregiver's time zone, and what they said about it."""
        [(zone, confirmed, on_phone, shown, declined)] = self.read(
            f"SELECT time_zone, time_zone_confirmed, {ON_PHONE}, show_time, time_zone_declined FROM person WHERE id = ?", (person_id,))
        return OwnTime(zone, bool(confirmed), bool(on_phone), bool(shown), declined)

    def set_time_zone(self, person_id: int, time_zone: str, declined: str | None = None) -> None:
        """A caregiver says where they are. `declined`: where their browser is, if they chose another. Not for an owner with a phone
        paired, which keeps it up to date."""
        with self.transaction() as db:
            db.execute(f"UPDATE person SET time_zone = ?, time_zone_confirmed = 1, time_zone_declined = ? WHERE id = ? AND NOT {ON_PHONE}",
                       (time_zone, declined, person_id))

    def keep_time_zone(self, person_id: int, declined: str) -> None:
        """A caregiver keeps their time zone although their browser is in `declined`."""
        with self.transaction() as db:
            db.execute("UPDATE person SET time_zone_declined = ? WHERE id = ?", (declined, person_id))

    def set_show_time(self, person_id: int, on: bool) -> None:
        """Whether the owners whose data someone sees may see their time."""
        with self.transaction() as db:
            db.execute("UPDATE person SET show_time = ? WHERE id = ?", (int(on), person_id))

    def set_wake_me(self, circle_id: int, person_id: int, on: bool) -> None:
        with self.transaction() as db:
            db.execute("UPDATE membership SET wake_me = ? WHERE circle_id = ? AND person_id = ?", (int(on), circle_id, person_id))

    def set_not_up(self, circle_id: int, person_id: int, on: bool) -> None:
        """Whether a caregiver is told when the owner isn't up yet."""
        with self.transaction() as db:
            db.execute("UPDATE membership SET not_up = ? WHERE circle_id = ? AND person_id = ?", (int(on), circle_id, person_id))

    def set_alerts(self, circle_id: int, person_id: int, **wants: bool) -> None:
        """Which alerts a caregiver wants: any of WANTS. They have been asked now."""
        columns = [c for c in WANTS if c in wants]
        with self.transaction() as db:
            db.execute(f"UPDATE membership SET {''.join(f'{c} = ?, ' for c in columns)}alerts_asked = 1 WHERE circle_id = ? AND person_id = ?",
                       (*(int(wants[c]) for c in columns), circle_id, person_id))

    def digest_at(self, circle_id: int, person_id: int) -> datetime | None:
        [(at,)] = self.read("SELECT digest_at FROM membership WHERE circle_id = ? AND person_id = ?", (circle_id, person_id))
        return datetime.fromisoformat(at) if at else None

    def set_digest_at(self, circle_id: int, person_id: int, at: datetime) -> None:
        with self.transaction() as db:
            db.execute("UPDATE membership SET digest_at = ? WHERE circle_id = ? AND person_id = ?", (schema.utc_text(at), circle_id, person_id))

    def subscribe(self, person_id: int, endpoint: str, session_hash: str, now: datetime) -> None:
        """Alerts for a person go to this browser too. One browser, one person: the last to turn them on."""
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO push_subscription (endpoint, person_id, session_hash, created_at) VALUES (?, ?, ?, ?)",
                       (endpoint, person_id, session_hash, schema.utc_text(now)))

    def unsubscribe(self, endpoint: str) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM push_subscription WHERE endpoint = ?", (endpoint,))

    def gets_alerts(self, session_hash: str) -> bool:
        """Whether alerts were turned on in the browser signed in with this session."""
        return bool(self.read("SELECT 1 FROM push_subscription WHERE session_hash = ?", (session_hash,)))

    def alerts_to_push(self, now: datetime) -> list[tuple[int, int, int, str, str]]:
        """The alerts no push service has taken yet, once per browser of who they are for: (the message's id, its circle, who it is
        for, its key, the browser's address)."""
        return self.read("SELECT id, circle_id, recipient_id, key, endpoint FROM notification JOIN push_subscription ON person_id = recipient_id"
                         " WHERE kind = 'alert' AND key LIKE 'alert:%' AND status = 'sent' AND delivered_utc IS NULL AND expires_utc > ?"
                         " ORDER BY id", (schema.utc_text(now),))

    def pushed(self, notification_id: int, now: datetime) -> None:
        with self.transaction() as db:
            db.execute("UPDATE notification SET delivered_utc = ? WHERE id = ? AND delivered_utc IS NULL", (schema.utc_text(now), notification_id))

    def own_circle(self, person_id: int) -> int | None:
        """The circle a person owns, None if they own none."""
        return next((c for (c,) in self.read("SELECT id FROM circle WHERE owner_id = ?", (person_id,))), None)

    def roles(self, person_id: int, circle_id: int) -> frozenset[str]:
        """What a person is to a circle, several at once if they are: empty if nothing, or there is no such circle. A
        caregiver is one only while the owner allows it, and coach isn't turned off."""
        for owner, admin, caregiver, primary in self.read(
                "SELECT owner_id = person.id, is_admin, membership.person_id IS NOT NULL, is_primary"
                " FROM circle JOIN person ON person.id = ?"
                " LEFT JOIN membership ON membership.circle_id = circle.id AND membership.person_id = person.id"
                " AND allowed_at IS NOT NULL AND ended_at IS NULL"
                " AND NOT EXISTS (SELECT 1 FROM time_off WHERE time_off.circle_id = circle.id AND on_at IS NULL)"
                " WHERE circle.id = ?", (person_id, circle_id)):
            held = {OWNER: owner, ADMIN: admin, CAREGIVER: caregiver, PRIMARY: primary}
            return frozenset(role for role, has in held.items() if has)
        return frozenset()

    def circle_name(self, circle_id: int) -> str:
        """What tells a circle from every other one there is or was: its id alone can come back after it is deleted."""
        return f"{circle_id}-{self.read('SELECT created_at FROM circle WHERE id = ?', (circle_id,))[0][0]}"

    def owner_name(self, circle_id: int, reader_id: int) -> str:
        """What one reader calls a circle's owner: the caregiver's own name for them, or the owner's name."""
        return self.read("SELECT COALESCE(owner_alias, owner_name) FROM circle LEFT JOIN membership"
                         " ON circle_id = circle.id AND person_id = ? WHERE circle.id = ?", (reader_id, circle_id))[0][0]

    def name_then(self, circle_id: int, person_id: int, at: str, reader_id: int) -> str:
        """What one reader calls whoever did something to a circle `at` a time (UTC text): its owner as `owner_name`, a
        caregiver, also a former one, by the circle's name for them. An admin who wasn't in the circle then is SET_IT_UP."""
        if self.own_circle(person_id) == circle_id:
            return self.owner_name(circle_id, reader_id)
        # The ends count as in it: a change and the end of access can share a millisecond.
        return next((name for (name,) in self.read(
            "SELECT caregiver_circle_alias FROM membership JOIN person ON person.id = person_id WHERE circle_id = ?"
            " AND person_id = ? AND (NOT is_admin OR joined_at <= ? AND (ended_at IS NULL AND allowed_at <= ? OR ended_at >= ?))",
            (circle_id, person_id, at, at, at))), SET_IT_UP)

    def circles(self) -> list[tuple[int, int]]:
        """Every circle, oldest first: (its id, its owner's person id)."""
        return self.read("SELECT id, owner_id FROM circle ORDER BY id")

    # Phones ---------------------------------------------------------------------------

    def add_code(self, purpose: str, code_hash: str, person_id: int, expires: datetime, read_only: bool = False) -> None:
        """A one-time code for this person: it pairs their phone (schema.PAIR) or signs them in (schema.SIGN_IN)."""
        with self.transaction() as db:
            db.execute("INSERT INTO one_time_code (code_hash, person_id, purpose, read_only, expires_at)"
                       " VALUES (?, ?, ?, ?, ?)", (code_hash, person_id, purpose, int(read_only), schema.utc_text(expires)))

    def waits_to_pair(self, person_id: int, now: datetime) -> bool:
        """Whether there is a code for this person's phone that hasn't been used and still works."""
        return bool(self.read("SELECT 1 FROM one_time_code WHERE person_id = ? AND purpose = 'pair' AND read_only = 0 AND expires_at > ?",
                              (person_id, schema.utc_text(now))))

    def add_app_link(self, token_hash: str, expires: datetime) -> None:
        with self.transaction() as db:
            db.execute("INSERT INTO app_link (token_hash, expires_at) VALUES (?, ?)", (token_hash, schema.utc_text(expires)))

    def has_app_link(self, token_hash: str, now: datetime) -> bool:
        """Whether a link to the app is one of the admin's and still works."""
        return bool(self.read("SELECT 1 FROM app_link WHERE token_hash = ? AND expires_at > ?", (token_hash, schema.utc_text(now))))

    def pair(self, code_hash: str, token_hash: str, now: datetime) -> bool:
        """Uses up a pairing code and stores the phone it pays for, in place of the person's phone until now; False if the
        code is unknown or expired. A read-only token replaces nothing."""
        with self.transaction() as db:
            row = db.execute("DELETE FROM one_time_code WHERE code_hash = ? AND purpose = 'pair' AND expires_at > ?"
                             " RETURNING person_id, read_only", (code_hash, schema.utc_text(now))).fetchone()
            if row is None:
                return False
            person_id, read_only = row
            if read_only:
                self._add_phone(person_id, token_hash, True, now)
            else:
                self.replace_phone(person_id, token_hash, now)
        return True

    def replace_phone(self, person_id: int, token_hash: str, now: datetime) -> None:
        """Pairs a phone in place of the person's phone until now. Codes for it that weren't used stop working: one left over could
        replace this phone, and the admin's page would go on waiting for it."""
        with self.transaction() as db:
            db.execute("DELETE FROM one_time_code WHERE person_id = ? AND purpose = 'pair' AND read_only = 0", (person_id,))
            db.execute("UPDATE phone SET revoked_at = ? WHERE person_id = ? AND read_only = 0 AND revoked_at IS NULL",
                       (schema.utc_text(now), person_id))
            self._forget_report(person_id)
            self._add_phone(person_id, token_hash, False, now)

    def _forget_report(self, person_id: int) -> None:
        """What a phone said about itself goes with it."""
        with self.transaction() as db:
            db.execute("DELETE FROM phone_report WHERE circle_id = (SELECT id FROM circle WHERE owner_id = ?)", (person_id,))

    def _add_phone(self, person_id: int, token_hash: str, read_only: bool, now: datetime) -> None:
        with self.transaction() as db:
            db.execute("INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (?, ?, ?, ?)",
                       (person_id, token_hash, int(read_only), schema.utc_text(now)))

    def phone(self, token_hash: str) -> tuple[int, bool] | None:
        """Whose a token is: (person id, whether it can only read); None if there is no such token or it was revoked."""
        for person_id, read_only in self.read("SELECT person_id, read_only FROM phone WHERE token_hash = ?"
                                              " AND revoked_at IS NULL", (token_hash,)):
            return person_id, bool(read_only)
        return None

    def paired_at(self, person_id: int) -> str | None:
        """When the person's phone was paired; None without one."""
        return next((t for (t,) in self.read("SELECT paired_at FROM phone WHERE person_id = ? AND read_only = 0"
                                             " AND revoked_at IS NULL", (person_id,))), None)

    # Web sign-in ----------------------------------------------------------------------

    def link(self, code_hash: str, now: datetime) -> tuple[int, bool] | None:
        """Whose a sign-in link is: (person id, whether it was used); None if there is no such link or it expired."""
        for person_id, used_at in self.read("SELECT person_id, used_at FROM one_time_code WHERE code_hash = ?"
                                            " AND purpose = 'sign_in' AND expires_at > ?", (code_hash, schema.utc_text(now))):
            return person_id, used_at is not None
        return None

    def sign_in(self, code_hash: str, token_hash: str, browser: str, now: datetime) -> bool:
        """Uses up a sign-in link and starts the session it pays for; False if it is unknown, used or expired."""
        at = schema.utc_text(now)
        with self.transaction() as db:
            row = db.execute("UPDATE one_time_code SET used_at = ?, browser = ? WHERE code_hash = ? AND purpose = 'sign_in'"
                             " AND used_at IS NULL AND expires_at > ? RETURNING person_id", (at, browser, code_hash, at)).fetchone()
            if row is None:
                return False
            self.start_session(row[0], token_hash, browser, now)
        return True

    def start_session(self, person_id: int, token_hash: str, browser: str, now: datetime) -> None:
        with self.transaction() as db:
            db.execute("INSERT INTO web_session (token_hash, person_id, browser, last_visit_at) VALUES (?, ?, ?, ?)",
                       (token_hash, person_id, browser, schema.utc_text(now)))

    def visit(self, token_hash: str, now: datetime) -> Session | None:
        """The session a browser's cookie names, kept going by this visit; None once it has ended."""
        with self.transaction() as db:
            row = db.execute("UPDATE web_session SET last_visit_at = ? WHERE token_hash = ? AND last_visit_at > ?"
                             " RETURNING person_id, admin_until",
                             (schema.utc_text(now), token_hash, schema.utc_text(now - SESSION_KEPT))).fetchone()
        return Session(*row) if row else None

    def end_session(self, token_hash: str) -> None:
        """Signs a browser out; it gets no more alerts."""
        with self.transaction() as db:
            db.execute("DELETE FROM push_subscription WHERE session_hash = ?", (token_hash,))
            db.execute("DELETE FROM web_session WHERE token_hash = ?", (token_hash,))

    def replace_session(self, old_hash: str, new_hash: str) -> None:
        """Ends the session a browser had before it signed in again. Its alerts go on if it is the same person's."""
        with self.transaction() as db:
            db.execute("UPDATE push_subscription SET session_hash = ? WHERE session_hash = ?"
                       " AND person_id = (SELECT person_id FROM web_session WHERE token_hash = ?)", (new_hash, old_hash, new_hash))
            self.end_session(old_hash)

    def open_admin(self, token_hash: str, until: datetime) -> None:
        """Lets this browser use the admin page until then at most: `Web` closes it sooner when nobody uses it."""
        with self.transaction() as db:
            db.execute("UPDATE web_session SET admin_until = ? WHERE token_hash = ?", (schema.utc_text(until), token_hash))

    def is_admin(self, person_id: int) -> bool:
        return self.read("SELECT is_admin FROM person WHERE id = ?", (person_id,)) == [(1,)]

    def admin(self) -> int:
        """The first admin's person id: the first circle's owner."""
        return self.read("SELECT MIN(id) FROM person WHERE is_admin = 1")[0][0]

    def admins(self) -> list[int]:
        return [person for (person,) in self.read("SELECT id FROM person WHERE is_admin = 1 ORDER BY id")]

    def totp_secret(self, person_id: int) -> str | None:
        return self.read("SELECT totp_secret FROM person WHERE id = ?", (person_id,))[0][0]

    def set_totp_secret(self, person_id: int, secret: str, now: datetime) -> bool:
        """Stores an admin's authenticator; False if they have one already."""
        with self.transaction() as db:
            stored = db.execute("UPDATE person SET totp_secret = ? WHERE id = ? AND is_admin = 1 AND totp_secret IS NULL",
                                (secret, person_id)).rowcount
            db.execute("UPDATE to_do SET done_utc = ? WHERE id = ? AND done_utc IS NULL"
                       " AND circle_id = (SELECT id FROM circle WHERE owner_id = ?)",
                       (schema.utc_text(now), schema.SET_UP_ADMIN, person_id))
        return bool(stored)

    def reset_totp(self, person_id: int) -> None:
        """Forgets an admin's authenticator, and signs them out everywhere: whoever signs in next sets up a new one, so
        no older link or session may do it."""
        with self.transaction() as db:
            db.execute("UPDATE person SET totp_secret = NULL WHERE id = ?", (person_id,))
            self.sign_out_everywhere(person_id)

    def sign_out_everywhere(self, person_id: int) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM push_subscription WHERE person_id = ?", (person_id,))
            db.execute("DELETE FROM web_session WHERE person_id = ?", (person_id,))
            db.execute("DELETE FROM one_time_code WHERE person_id = ? AND purpose = 'sign_in'", (person_id,))

    def names(self, person_id: int) -> set[str]:
        """What the circles a person is in, or owns, call them."""
        return {name for (name,) in self.read(
            "SELECT caregiver_circle_alias FROM membership WHERE person_id = ? AND ended_at IS NULL"
            " UNION SELECT owner_name FROM circle WHERE owner_id = ?", (person_id, person_id))}

    def places(self, person_id: int) -> list[tuple[int, str, bool]]:
        """The circles a person may see: (its id, what they call its owner, whether it is their own)."""
        return [(c, self.owner_name(c, person_id), owner == person_id) for c, owner in self.circles()
                if self.roles(person_id, c) & {OWNER, CAREGIVER}]

    def ask_to_sign_in(self, person_id: int | None, typed_name: str | None, browser: str, now: datetime,
                       most: int) -> bool | None:
        """Records that someone wants a link. False if they are already waiting for one; None if `most` people who only
        typed a name are."""
        with self.transaction() as db:
            waiting = self.sign_in_requests()
            if any(r.person_id == person_id and (r.typed_name or "").casefold() == (typed_name or "").casefold()
                   for r in waiting):
                return False
            if person_id is None and sum(r.person_id is None for r in waiting) >= most:
                return None
            db.execute("INSERT INTO sign_in_request (person_id, typed_name, browser, asked_at) VALUES (?, ?, ?, ?)",
                       (person_id, typed_name, browser, schema.utc_text(now)))
        return True

    def sign_in_requests(self) -> list[SignInRequest]:
        """Who is waiting for a link, first asked first."""
        return [SignInRequest(*row) for row in self.read(
            "SELECT id, person_id, typed_name, browser, asked_at FROM sign_in_request WHERE handled_at IS NULL ORDER BY id")]

    # The admin page --------------------------------------------------------------------
    # Never health data: only who there is, how each circle is set up, and whether its phone works.

    def handle_request(self, request_id: int, now: datetime) -> None:
        """The admin answered or ignored a request for a link."""
        with self.transaction() as db:
            db.execute("UPDATE sign_in_request SET handled_at = ? WHERE id = ?", (schema.utc_text(now), request_id))

    def account_name(self, person_id: int) -> str | None:
        return next((name or LEFT for (name,) in self.read("SELECT account_name FROM person WHERE id = ?", (person_id,))), None)

    def accounts(self) -> list[tuple[int, str]]:
        """Everyone, by account name: (person id, name)."""
        return self.read("SELECT id, account_name FROM person WHERE account_name <> '' ORDER BY account_name COLLATE NOCASE, id")

    def caregivers(self, circle_id: int) -> list[Caregiver]:
        """Who has a place in a circle, by account name."""
        return [Caregiver(person, account, alias, bool(primary), allowed is not None, bool(wake), *map(bool, wants))
                for person, account, alias, primary, allowed, wake, *wants in
                self.read(f"SELECT person_id, account_name, caregiver_circle_alias, is_primary, allowed_at, wake_me, {', '.join(WANTS)},"
                          " alerts_asked FROM membership"
                          " JOIN person ON person.id = person_id WHERE circle_id = ? AND ended_at IS NULL"
                          " ORDER BY account_name COLLATE NOCASE", (circle_id,))]

    def caregiver(self, circle_id: int, person_id: int) -> Caregiver | None:
        """Someone's place in a circle, whether or not they have been let in; None without one, or once it ended."""
        return next((c for c in self.caregivers(circle_id) if c.person_id == person_id), None)

    def alias(self, circle_id: int, person_id: int) -> str | None:
        """What a circle calls a caregiver, also a former one; None for someone who never had a place in it."""
        return next((name for (name,) in self.read("SELECT caregiver_circle_alias FROM membership WHERE circle_id = ? AND person_id = ?",
                                                   (circle_id, person_id))), None)

    def ended(self, circle_id: int) -> list[Ended]:
        """The places in a circle that ended, latest first."""
        return [Ended(person, at, by, bool(allowed)) for person, at, by, allowed in self.read(
            "SELECT person_id, ended_at, ended_by, allowed_at IS NOT NULL FROM membership WHERE circle_id = ? AND ended_at IS NOT NULL"
            " ORDER BY ended_at DESC", (circle_id,))]

    def without_primary(self) -> list[int]:
        """The circles with caregivers, or former ones, and no primary caregiver who sees them."""
        return [c for (c,) in self.read(
            "SELECT circle_id FROM membership GROUP BY circle_id"
            " HAVING NOT MAX(is_primary AND ended_at IS NULL AND allowed_at IS NOT NULL) ORDER BY circle_id")]

    def access_since(self, since: datetime) -> list[tuple[int, int, str, bool]]:
        """Who was let into a circle, or stopped seeing one, latest first: (person id, circle id, when, whether they see it)."""
        return [(person, circle, at, bool(sees)) for person, circle, at, sees in self.read(
            "SELECT person_id, circle_id, COALESCE(ended_at, allowed_at) AS at, ended_at IS NULL FROM membership"
            " WHERE allowed_at IS NOT NULL AND at > ? ORDER BY at DESC", (schema.utc_text(since),))]

    def last_upload(self, circle_id: int) -> str | None:
        return self.read("SELECT last_upload_at FROM circle WHERE id = ?", (circle_id,))[0][0]

    def last_heard(self, circle_id: int) -> str | None:
        """When the owner's phone last sent something: health records, its settings or its medicines' answers. Not whether it is
        connected: that says nothing about the background work that sends them."""
        return self.read("SELECT MAX(at) FROM (SELECT last_upload_at AS at FROM circle WHERE id = ?1"
                         " UNION ALL SELECT reported_at FROM phone_report WHERE circle_id = ?1"
                         " UNION ALL SELECT doses_synced_at FROM phone JOIN circle ON owner_id = person_id WHERE circle.id = ?1"
                         " AND read_only = 0 AND revoked_at IS NULL)", (circle_id,))[0][0]

    def last_arrivals(self, circle_id: int) -> dict[str, str]:
        """When each kind of health record last arrived, by type. Times only."""
        return dict(self.read("SELECT type, MAX(received_at) FROM health_record WHERE circle_id = ? GROUP BY type", (circle_id,)))

    def phone_report(self, circle_id: int) -> PhoneReport | None:
        """What the owner's phone last said about itself; None if it hasn't."""
        return next((PhoneReport.of_row(row) for row in self.read(
            f"SELECT {', '.join(COLUMNS)} FROM phone_report WHERE circle_id = ?", (circle_id,))), None)

    def phones(self, person_id: int) -> list[tuple[int, bool, str]]:
        """A person's phone, then their read-only tokens: (id, whether it can only read, when it was paired)."""
        return [(i, bool(read_only), at) for i, read_only, at in self.read(
            "SELECT id, read_only, paired_at FROM phone WHERE person_id = ? AND revoked_at IS NULL ORDER BY read_only, id",
            (person_id,))]

    def phone_owner(self, phone_id: int) -> tuple[int, bool] | None:
        """Whose phone in use it is: (person id, whether it can only read)."""
        return next(((p, bool(r)) for p, r in self.read("SELECT person_id, read_only FROM phone WHERE id = ?"
                                                        " AND revoked_at IS NULL", (phone_id,))), None)

    def unpair(self, phone_id: int, now: datetime) -> None:
        """Unpairs a phone, or a read-only token. Its owner's unused codes of the same kind stop working too."""
        with self.transaction() as db:
            db.execute("DELETE FROM one_time_code WHERE purpose = 'pair' AND (person_id, read_only) ="
                       " (SELECT person_id, read_only FROM phone WHERE id = ?)", (phone_id,))
            if found := self.phone_owner(phone_id):
                person_id, read_only = found
                if not read_only:
                    self._forget_report(person_id)
            db.execute("UPDATE phone SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (schema.utc_text(now), phone_id))

    def sessions(self, person_id: int, now: datetime) -> list[tuple[str, str, str]]:
        """The browsers a person is signed in on, latest first: (its token's hash, browser, last visit)."""
        return self.read("SELECT token_hash, browser, last_visit_at FROM web_session WHERE person_id = ? AND last_visit_at > ?"
                         " ORDER BY last_visit_at DESC", (person_id, schema.utc_text(now - SESSION_KEPT)))

    def links(self, person_id: int, now: datetime) -> list[tuple[str, str | None, str | None]]:
        """A person's sign-in links of the last 48 hours, latest first: (when it expires, when it was used, on what)."""
        return self.read("SELECT expires_at, used_at, browser FROM one_time_code WHERE person_id = ? AND purpose = 'sign_in'"
                         " AND expires_at > ? ORDER BY expires_at DESC", (person_id, schema.utc_text(now)))

    def modules(self, circle_id: int) -> dict[str, bool]:
        """Which modules are on, in `schema.MODULES`' order."""
        on = dict(self.read("SELECT module, is_on FROM circle_module WHERE circle_id = ?", (circle_id,)))
        return {module: bool(on.get(module)) for module in schema.MODULES}

    def home(self, person_id: int) -> str:
        """Which Home a person's app shows (`schema.HOMES`)."""
        return self.read("SELECT home FROM person WHERE id = ?", (person_id,))[0][0]

    def problem_reports(self) -> list[tuple[int, str, str, str, str]]:
        """Bug reports from anyone but an admin, not done with, oldest first: (person id, report id, account name, what
        they wrote, when)."""
        return self.read("SELECT person_id, bug_report.id, account_name, body, created_utc FROM bug_report"
                         " JOIN person ON person.id = person_id WHERE is_admin = 0 AND done_at IS NULL ORDER BY created_utc")

    def report_done(self, person_id: int, report_id: str, now: datetime) -> None:
        with self.transaction() as db:
            db.execute("UPDATE bug_report SET done_at = ? WHERE person_id = ? AND id = ?",
                       (schema.utc_text(now), person_id, report_id))

    # Turned off, and deleted ------------------------------------------------------------

    def off_since(self, circle_id: int) -> datetime | None:
        """Since when a circle's owner has had coach turned off; None if it is on."""
        return next((datetime.fromisoformat(at) for (at,) in self.read(
            "SELECT off_at FROM time_off WHERE circle_id = ? AND on_at IS NULL", (circle_id,))), None)

    def forget_invitations(self, circle_id: int) -> None:
        """Invitations nobody has used stop working."""
        with self.transaction() as db:
            db.execute("DELETE FROM invitation WHERE circle_id = ? AND used_by IS NULL", (circle_id,))

    def to_delete(self, now: datetime) -> list[int]:
        """The circles turned off OFF_KEPT ago or longer."""
        return [c for (c,) in self.read("SELECT circle_id FROM time_off WHERE on_at IS NULL AND off_at <= ? ORDER BY circle_id",
                                        (schema.utc_text(now - OFF_KEPT),))]

    def delete_circle(self, circle_id: int, now: datetime) -> bool:
        """Deletes a circle whose time is up: every row of it, and its owner's account unless they are an admin or have a place in
        another circle. False if it was turned back on just now. `compact` then takes what is left out of the file."""
        with self.transaction() as db:
            if circle_id not in self.to_delete(now):
                return False
            db.execute("INSERT INTO deleted_circle (deleted_at) VALUES (?)", (schema.utc_text(now),))
            # The tables point at each other; at the end nothing may point at what is gone. After a write: the setting lasts for the
            # transaction, which the first write begins.
            db.execute("PRAGMA defer_foreign_keys=ON")
            [(owner,)] = self.read("SELECT owner_id FROM circle WHERE id = ?", (circle_id,))
            cared = [p for (p,) in self.read("SELECT person_id FROM membership WHERE circle_id = ?", (circle_id,))]
            for table, column in (*schema.SCOPE.items(), ("invitation", "circle_id")):
                if column == "circle_id":
                    db.execute(f"DELETE FROM {table} WHERE circle_id = ?", (circle_id,))
            # What admins and caregivers with a circle of their own were told in their app says the owner's name.
            db.execute("DELETE FROM to_do WHERE id LIKE ?", (f"circle-access-{circle_id}-%",))
            db.execute("DELETE FROM notification WHERE key LIKE ? OR key LIKE ?",
                       (f"reminder:circle-access-{circle_id}-%", f"elsewhere:{circle_id}:%"))
            db.execute("DELETE FROM circle WHERE id = ?", (circle_id,))
            # The app is for a circle of one's own.
            db.execute("DELETE FROM phone WHERE person_id = ?", (owner,))
            db.execute("DELETE FROM one_time_code WHERE person_id = ? AND purpose = 'pair'", (owner,))
            if not self.has_place(owner):
                self._delete_account(owner)
            for person in cared:
                if not self.has_place(person):
                    self.sign_out_everywhere(person)
        return True

    def _delete_account(self, person_id: int) -> None:
        """Deletes someone with no place left. Where another circle's history mentions them (they were a caregiver there), an empty
        account stays for it to point at: that history is the other circle's."""
        with self.transaction() as db:
            self.sign_out_everywhere(person_id)
            for table in ("bug_report", "sign_in_request"):
                db.execute(f"DELETE FROM {table} WHERE person_id = ?", (person_id,))
            if any(self.read(f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1", (person_id,))
                   for table in schema.TABLES for _, _, to, column, *_ in self.read(f"PRAGMA foreign_key_list({table})") if to == "person"):
                db.execute("INSERT OR REPLACE INTO person (id, account_name) VALUES (?, '')", (person_id,))
            else:
                db.execute("DELETE FROM person WHERE id = ?", (person_id,))

    def deleted_circles(self) -> list[str]:
        """When circles were deleted, latest first."""
        return [at for (at,) in self.read("SELECT deleted_at FROM deleted_circle ORDER BY id DESC")]

    # What it costs --------------------------------------------------------------------

    def add_speech_cost(self, month: str, usd: float) -> None:
        with self.transaction() as db:
            db.execute("INSERT INTO speech_cost (month, usd) VALUES (?, ?) ON CONFLICT (month) DO UPDATE SET usd = usd + excluded.usd", (month, usd))

    def speech_cost(self, month: str) -> float:
        """What writing down what people said cost in `month` ("2026-12"), in US dollars."""
        return next((usd for (usd,) in self.read("SELECT usd FROM speech_cost WHERE month = ?", (month,))), 0.0)

    # What the admin was told through ntfy ---------------------------------------------

    def was_admin_told(self, chore: str) -> bool:
        return bool(self.read("SELECT 1 FROM admin_message WHERE chore = ?", (chore,)))

    def admin_told(self, chore: str, now: datetime) -> None:
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO admin_message (chore, sent_at) VALUES (?, ?)", (chore, schema.utc_text(now)))

    # Leaving nothing behind -----------------------------------------------------------

    def compact(self) -> None:
        """Rebuilds the file without what was deleted. If another process is using it, `housekeeping` tries again."""
        with self._lock:
            try:
                self._db.execute("VACUUM")
                self._to_compact = False
            except sqlite3.OperationalError:
                self._to_compact = True
        self.empty_log()

    def empty_log(self) -> None:
        """Empties the write-ahead log into the database file, so what was just deleted can't be read there either. If
        another process is reading, `housekeeping` tries again."""
        with self._lock:
            try:
                upgrade.empty_log(self._db)
                self._log_waiting = False
            except sqlite3.OperationalError:
                self._log_waiting = True

    def housekeeping(self, now: datetime) -> None:
        if self._to_compact:
            self.compact()
        elif self._log_waiting:
            self.empty_log()
        with self.transaction() as db:
            upgrade.forget_copies(db, self.path, now)
            for table, ended, kept in (("one_time_code", "expires_at", timedelta()), ("app_link", "expires_at", timedelta()), ("web_session", "last_visit_at", SESSION_KEPT),
                                       ("sign_in_request", "asked_at", REQUEST_KEPT)):
                db.execute(f"DELETE FROM {table} WHERE {ended} <= ?", (schema.utc_text(now - kept),))
            # One that was used stays until the owner has answered (`allow`, `end_access`).
            db.execute("DELETE FROM invitation WHERE expires_at <= ? AND used_by IS NULL", (schema.utc_text(now),))


class CircleData:
    """One circle's rows. Each call names a table in `schema.SCOPE` (KeyError for any other) and says nothing about the
    circle: a `where` narrows within it (an OR in it too). `columns`, `where` and `then` are SQL, so they come from this code
    and never from a request, and never hold a subquery: that would be outside the circle."""

    def __init__(self, store: Store, circle_id: int, owner_id: int):
        self._store = store
        self.transaction = store.transaction
        self.empty_log = store.empty_log
        self.circle_id, self.owner_id = circle_id, owner_id
        self._whose = {"circle_id": circle_id, "person_id": owner_id}

    def _mine(self, table: str, where: str) -> tuple[str, int]:
        column = schema.SCOPE[table]
        return f"{column} = ?" + (f" AND ({where})" if where else ""), self._whose[column]

    def rows(self, table: str, columns: str, where: str = "", args: tuple = (), then: str = "") -> list[tuple]:
        """`then`: what follows the WHERE, such as an ORDER BY; its arguments come last in `args`."""
        mine, whose = self._mine(table, where)
        return self._store.read(f"SELECT {columns} FROM {table} WHERE {mine} {then}", (whose, *args))

    def row(self, table: str, columns: str, where: str = "", args: tuple = (), then: str = "") -> tuple | None:
        return next(iter(self.rows(table, columns, where, args, then)), None)

    def add(self, table: str, clash: str = "ABORT", **values) -> int | None:
        """Adds a row and returns its rowid. `clash`, when the key is taken: ABORT raises, IGNORE keeps the row there
        (and answers None), REPLACE replaces it."""
        column = schema.SCOPE[table]
        values = {column: self._whose[column], **values}
        with self.transaction() as db:
            done = db.execute(f"INSERT OR {clash} INTO {table} ({', '.join(values)}) VALUES"
                              f" ({', '.join('?' * len(values))})", tuple(values.values()))
            return done.lastrowid if done.rowcount else None

    def change(self, table: str, values: dict, where: str = "", args: tuple = ()) -> int:
        """Sets `values` (column -> value) on the rows `where` names; returns how many."""
        mine, whose = self._mine(table, where)
        with self.transaction() as db:
            return db.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in values)} WHERE {mine}",
                              (*values.values(), whose, *args)).rowcount

    def remove(self, table: str, where: str = "", args: tuple = ()) -> int:
        mine, whose = self._mine(table, where)
        with self.transaction() as db:
            return db.execute(f"DELETE FROM {table} WHERE {mine}", (whose, *args)).rowcount

    # What the owner agreed to ---------------------------------------------------------

    def consent(self, about: str) -> bool | None:
        """The owner's answer to one kind of use as it stands, None if they were never asked."""
        row = self.row("consent", "agreed, withdrawn_at", "asked_about = ?", (about,), "ORDER BY id DESC LIMIT 1")
        return None if row is None else bool(row[0]) and row[1] is None

    @property
    def agreed(self) -> bool:
        """Whether anything about the owner may be stored."""
        return all(self.consent(about) for about in consent.REQUIRED)

    def record_consent(self, about: str, agreed: bool, version: str, present: str, now: datetime) -> None:
        """Keeps a new answer. One that says what the last did adds nothing; a yes taken back ends its row."""
        at = schema.utc_text(now)
        with self.transaction():
            standing = self.consent(about)
            if standing == agreed:
                return
            if standing:
                self.change("consent", {"withdrawn_at": at}, "asked_about = ? AND agreed = 1 AND withdrawn_at IS NULL", (about,))
            else:
                self.add("consent", asked_about=about, agreed=int(agreed), text_version=version, answered_at=at,
                         who_was_present=present)

    def people(self) -> list[dict]:
        """Who can see the circle now, by the circle's names for them."""
        return [{"name": c.alias, "can_change": c.is_primary} for c in self._store.caregivers(self.circle_id) if c.is_allowed]

    # The circle itself, and its owner -------------------------------------------------

    def about(self, column: str):
        """One column of the circle's own row."""
        return self._store.read(f"SELECT {column} FROM circle WHERE id = ?", (self.circle_id,))[0][0]

    def set_about(self, column: str, value) -> None:
        with self.transaction() as db:
            db.execute(f"UPDATE circle SET {column} = ? WHERE id = ?", (value, self.circle_id))

    @property
    def time_zone(self) -> str:
        """The owner's: where their phone was at its latest upload, UTC until the first one."""
        return self._store.read("SELECT time_zone FROM person WHERE id = ?", (self.owner_id,))[0][0]

    @time_zone.setter
    def time_zone(self, name: str) -> None:
        with self.transaction() as db:
            db.execute("UPDATE person SET time_zone = ? WHERE id = ?", (name, self.owner_id))

    @property
    def home(self) -> str:
        """Which Home the owner's app shows (`schema.HOMES`)."""
        return self._store.home(self.owner_id)

    @home.setter
    def home(self, home: str) -> None:
        with self.transaction() as db:
            db.execute("UPDATE person SET home = ? WHERE id = ?", (home, self.owner_id))
