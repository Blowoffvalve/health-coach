"""What a circle's caregivers are asked to check on, and who is doing it: missed doses (#56), that the owner isn't up yet (#137),
a very high blood pressure (#155), and that the owner's phone is offline (#179).

A circle has at most one open alert of each kind. They know nothing of each other: each is told, checked and answered by itself, so a call
about one doesn't leave the other without an answer. More missed doses join the open alert, and tell everyone told so far again unless
someone is checking: an alert nobody acted on mustn't silence the next. So does another day the owner isn't up on. The primary
caregivers are told first, or everyone if there are none; after CHECK_WITHIN with nobody checking, everyone. "I'll check" pauses that for
CHECK_WITHIN, for one person at a time. It ends when someone says how it went, or the owner answers the reminders after all, or
shows a sign of being up.

"Not up yet" goes when there is no sign the owner is up (`coach/first_up.py`) `circle.not_up_after` hours after their usual time. It needs
no module. It says what is known, never that something is wrong. While the phone isn't in touch there is no telling,
so nobody is told: it may just be off. Their pages say when it was last heard from.

A very high blood pressure tells everyone who wants to know at once, but for whoever typed it in, also in their quiet hours unless they said
not to. It needs its module. A later reading is shown and doesn't end it: only someone who has checked can say how they are. It ends without
a word if the reading was a mistake and is removed.

An offline phone tells everyone who wants to know at once, OFFLINE_AFTER it was last in touch: without it nobody can tell whether medicines
were taken. It has its own rules for who reaches out: whoever said so is reminded once, REMIND_AFTER, and OFFLINE_CHECK_WITHIN their word
runs out without a message to anyone. It ends when someone says that the owner is all right, or when the phone is back; the page says
that the phone is offline until then. Those who were told, and those who want only that, hear that it is back.

Being told is a `notification` of kind 'alert' per person, 'held' during their quiet hours. It never says what about: it goes
through Google or Apple (`coach/push.py`), and to the app of a caregiver who has a circle of their own. Nobody's page says who was
told and didn't act."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from coach import consent, engine, medicines
from coach.changes import about_minute, ago, clock, clock_at, when
from coach.errors import ApiError
from coach.first_up import ALL_DAYS, SET, WAKE, WEEKDAY, Expected, minutes
from coach.local_time import Apart
from coach.medication import DOSE, LOOK_BACK
from coach.schema import utc_text
from coach.store import Caregiver

CHECK_WITHIN = timedelta(hours=1)
# When the night starts for an owner who hasn't set their sleep times: what the app suggests.
BEDTIME = time(23)
TITLE = "There’s an alert for you"
# The key of a message about something on a caregiver's page rather than an alert, and how long it is worth sending: a night of quiet hours.
ON_PAGE, PAGE_LIFETIME = "alert:page", timedelta(hours=24)
# The kinds, and what someone can answer to each.
MISSED, NOT_UP, HIGH, OFFLINE = "missed_dose", "not_up", "high_pressure", "phone_offline"
CHECK, TAKEN, NOT_TAKEN, UP, FINE, CANT = "check", "taken", "not_taken", "up", "fine", "cant"
ANSWERS = {MISSED: (CHECK, TAKEN, NOT_TAKEN, CANT), NOT_UP: (CHECK, UP, CANT), HIGH: (CHECK, FINE, CANT), OFFLINE: (CHECK, FINE, CANT)}
# After how long without the owner's phone caregivers are told, when whoever is reaching out is reminded, and when their word runs out.
OFFLINE_AFTER, REMIND_AFTER, OFFLINE_CHECK_WITHIN = timedelta(hours=24), timedelta(hours=1), timedelta(hours=2)
# In the key of a message, after the alert's id, if it isn't that there is an alert: that they said they would reach out, and that the
# phone is back. The latter is also the kind of the line on their page, and what the app calls it, where the answer to it is SEEN.
REMINDER, BACK, SEEN = "reminder", "phone_back", "seen"
# The kinds of a notice about glucose (`coach/glucose_notices.py`). The key of the message that there is one is the notice's own after "alert:".
GLUCOSE_LOW, GLUCOSE_HIGH = "glucose_low", "glucose_high"
# For so long after the phone is back, what it kept may still be arriving.
ARRIVING = timedelta(hours=1)


@dataclass(frozen=True)
class Open:
    """An alert that is open. Times are UTC text; `about_day`: the day they aren't up on, for NOT_UP; `about_at`: when
    the reading was measured, for HIGH, or the phone last in touch, for OFFLINE."""
    id: int
    kind: str
    opened_at: str
    everyone_at: str | None
    checking_by: int | None
    checking_since: str | None
    about_day: str | None
    about_at: str | None


class Alerts:
    def __init__(self, circle, server):
        """`circle`: its CircleCoach; `server`: the Coach."""
        self._circle, self._data, self._server, self._store = circle, circle.data, server, server.store

    def _open(self, where: str, arg) -> Open | None:
        row = self._data.row("alert", "id, kind, opened_at, everyone_at, checking_by, checking_since, about_day, about_at",
                             f"ended_at IS NULL AND {where} = ?", (arg,))
        return Open(*row) if row else None

    def _of(self, kind: str) -> Open | None:
        return self._open("kind", kind)

    def has_ended(self, alert: int) -> bool:
        return self._open("id", alert) is None

    def tick(self) -> None:
        """Every minute: opens an alert if there is something for one, lets it go on to everyone, and tells whoever's quiet hours ended.
        Missed doses first, so nothing that fails after them can stop them."""
        now = self._server.clock()
        self._tick(MISSED, self._look_for_missed, now)
        self.look_at_pressure()
        self._circle.first_up.look()
        self._tick(NOT_UP, self._look_if_up, now)
        self._tick(OFFLINE, self._look_if_offline, now)
        self._back_after_quiet_hours(now)

    def look_at_pressure(self) -> None:
        """Every minute, and as soon as a reading is typed in or removed."""
        self._circle.blood_pressure.forget_old()
        self._tick(HIGH, self._look_for_high, self._server.clock())

    def _tick(self, kind: str, look, now: datetime) -> None:
        with self._data.transaction():
            look(now)
            if there := self._of(kind):
                self._go_on(there, now)
                self._after_quiet_hours(there.id, now)

    def _look_for_missed(self, now: datetime) -> None:
        if not self._circle.medication.is_on:
            self._close(MISSED, now)
            return
        missed = medicines.to_alert(self._circle.medication.doses(now - LOOK_BACK), self._dont_skip(), now)
        if missed:
            alert = self._raise(MISSED, now)
            for d in missed:
                self._data.change("dose", {"alert_id": alert}, DOSE, (d.medicine, d.due_local))

    def _look_for_high(self, now: datetime) -> None:
        pressure, there = self._circle.blood_pressure, self._of(HIGH)
        if not pressure.is_on:
            self._close(HIGH, now)
            return
        if there and self._reading(there) is None:
            self._data.change("alert", {"about_at": None}, "id = ?", (there.id,))
            self._close(HIGH, now)
        reading = pressure.very_high()
        if reading is None:
            return
        if reading.by is None:
            pressure.tell_owner(reading)
        if self._is_new(reading) and any(c.person_id != reading.by for c in self._hear(HIGH)):
            alert = self._raise(HIGH, now, but=reading.by)
            self._data.change("alert", {"about_at": utc_text(reading.at)}, "id = ?", (alert,))

    def _is_new(self, reading) -> bool:
        """Whether no alert has been about this very high reading, or a later one."""
        [(told,)] = self._data.rows("alert", "MAX(about_at)", "kind = ?", (HIGH,))
        return utc_text(reading.at) > (told or "")

    def _reading(self, there: Open):
        """The very high reading a HIGH alert is about; None once it was removed."""
        if there.about_at is None:
            return None
        at = datetime.fromisoformat(there.about_at)
        return next((r for r in self._circle.blood_pressure.readings(at) if r.at == at and r.is_very_high), None)

    def _look_if_up(self, now: datetime) -> None:
        """Ends the alert once there is a sign, or raises it. Yesterday's time to tell can come after midnight."""
        self.owner_seen()
        if not self._data.about("not_up_after"):
            self._close(NOT_UP, now)
            return
        for day in self._unseen_days(now) if self._hear(NOT_UP) else ():
            self._data.change("alert", {"about_day": day.isoformat()}, "id = ?", (self._raise(NOT_UP, now),))

    def _unseen_days(self, now: datetime) -> list[date]:
        """The days, of yesterday and today, that it is time to say the owner isn't up on, and nobody has been told of."""
        hours, today, days = self._data.about("not_up_after"), now.astimezone(self._circle.zone).date(), []
        if not hours:
            return days
        for day in (today - timedelta(days=1), today):
            expected = self._circle.first_up.expected(day)
            if expected is None:
                continue
            tell_at = datetime.combine(day, datetime.min.time(), self._circle.zone) + timedelta(hours=hours, minutes=expected.minutes)
            if tell_at.date() == today and tell_at <= now and self._circle.is_heard and self._is_unseen(day):
                days.append(day)
        return days

    def _is_unseen(self, day: date) -> bool:
        """Whether there is no sign of the owner that `day`, and nobody was told yet. Not on a day the phone began to
        be heard on after they may have got up: it was set up, coach turned on again, or the owner travelled."""
        first_up = self._circle.first_up
        heard_from = max(filter(None, (self._store.paired_at(self._data.owner_id), *(at for (at,) in self._data.rows(
            "consent", "MAX(answered_at)", "asked_about = ? AND agreed = 1", (consent.CLOUD_AND_CIRCLE,))))), default=None)
        return (first_up.since(day) is None and heard_from is not None
                and max(datetime.fromisoformat(heard_from), self._circle.here_since or datetime.fromisoformat(heard_from)) < first_up.morning(day)
                and self._data.row("alert", "1", "kind = ? AND about_day >= ?", (NOT_UP, day.isoformat())) is None)

    def _last_in_touch(self) -> datetime | None:
        """When the owner's phone was, or coach turned on again if that was later. None if it never was."""
        heard, [(on,)] = self._circle.heard_at(), self._data.rows("time_off", "MAX(on_at)")
        return max(heard, datetime.fromisoformat(on)) if heard and on else heard

    def _look_if_offline(self, now: datetime) -> None:
        """Ends the alert once the phone is back, or raises it. A silence has one alert, also when that has ended before the phone is back."""
        heard, away = self._last_in_touch(), self._away()
        if heard is None:
            return
        if away and heard > datetime.fromisoformat(away[1]):
            self._phone_back(away[0], now)
            away = None
        if away is None and now - heard >= OFFLINE_AFTER and self._circle.has_listened:
            self._data.change("alert", {"about_at": utc_text(heard)}, "id = ?", (self._raise(OFFLINE, now),))

    def _away(self) -> tuple[int, str, str] | None:
        """The alert about the silence the phone is in now, open or not: (its id, when it was opened, when the phone was last in touch)."""
        return self._data.row("alert", "id, opened_at, about_at", "kind = ? AND back_at IS NULL", (OFFLINE,), "ORDER BY id DESC LIMIT 1")

    @property
    def is_phone_offline(self) -> bool:
        """Whether caregivers' pages say that it is."""
        return self._away() is not None

    def _phone_back(self, alert: int, now: datetime) -> None:
        """Whoever's quiet hours still held the message that it was offline isn't told that it is back either."""
        told = self._sent_to(alert)
        self._close(OFFLINE, now)
        self._data.change("alert", {"back_at": utc_text(now)}, "id = ?", (alert,))
        tell = [c for c in self._circle.caregivers() if c.phone_back and (c.person_id in told or not c.phone_offline)]
        for c in tell:
            self._store.tell(self._data.circle_id, c.person_id, " ".join(self._back_said(c.person_id)[:2]), now, BACK, f"{BACK}:{alert}")
        self._tell(alert, tell, now, BACK)

    def _back_said(self, reader: int, now: datetime | None = None) -> tuple[str, ...]:
        """That the phone is back, for one caregiver, its days as in a text that is stored (`medicines.with_days`). `now`: when it is read;
        then also what may still be arriving."""
        since, back = (datetime.fromisoformat(at).astimezone(self._circle.zone) for at in self._data.row(
            "alert", "about_at, back_at", "kind = ? AND back_at IS NOT NULL", (OFFLINE,), "ORDER BY id DESC LIMIT 1"))
        said = lambda at: f"{clock(f'{at:%H:%M}')} {medicines.stored_day(at.date(), on=True)}"
        return (f"{self._store.owner_name(self._data.circle_id, reader)}’s phone is back online.", f"It was offline from {said(since)} to {said(back)}.",
                *(("What it kept is arriving now.",) if now and now - back < ARRIVING else ()))

    def _dont_skip(self) -> set[int]:
        return {i for (i,) in self._data.rows("medicine", "id", "dont_skip = 1")}

    def _hear(self, kind: str) -> list[Caregiver]:
        """The caregivers who are told of this kind."""
        return [c for c in self._circle.caregivers() if {MISSED: True, NOT_UP: c.not_up, HIGH: c.high_pressure, OFFLINE: c.phone_offline}[kind]]

    def _raise(self, kind: str, now: datetime, but: int | None = None) -> int:
        """Opens an alert of this kind, or says again that there is one, unless someone is checking. Answers its id. `but`: who knows
        already."""
        there, everyone = self._of(kind), [c for c in self._hear(kind) if c.person_id != but]
        first = [c for c in everyone if c.is_primary and kind not in (HIGH, OFFLINE)]
        if there:
            if there.checking_by is None:
                self._tell(there.id, everyone if there.everyone_at else first, now)
            return there.id
        if kind == NOT_UP:
            # That they were up the last time would read as if they were now.
            for (alert,) in self._data.rows("alert", "id", "kind = ?", (NOT_UP,)):
                self._data.remove("notification", "kind = 'outcome' AND key = ? AND delivered_utc IS NULL", (f"outcome:{alert}",))
        [(last,)] = self._data.rows("alert", "COALESCE(MAX(id), 0)")
        self._data.add("alert", id=last + 1, kind=kind, opened_at=utc_text(now), everyone_at=None if first else utc_text(now))
        self._tell(last + 1, first or everyone, now)
        return last + 1

    def _close(self, kind: str, now: datetime) -> None:
        """Ends the open alert of this kind, if there is one, without a word."""
        if there := self._of(kind):
            self._ended(there.id, now)

    def _ended(self, alert: int, now: datetime) -> None:
        self._data.change("alert", {"ended_at": utc_text(now), "checking_by": None, "checking_since": None}, "id = ?", (alert,))
        self._data.change("notification", {"status": "dropped"}, "kind = 'alert' AND status = 'held' AND key LIKE ?", (f"alert:{alert}:%",))

    def _go_on(self, there: Open, now: datetime) -> None:
        """To everyone, once whoever was checking hasn't said how it went in time or can't see the circle any more, or nobody has
        said they'll check."""
        if there.kind == OFFLINE:
            return self._mind_who_reaches_out(there, now)
        alert, by = there.id, there.checking_by
        everyone = self._hear(there.kind)
        late = lambda at: now >= datetime.fromisoformat(at) + CHECK_WITHIN
        if by is not None:
            if late(there.checking_since) or by not in {c.person_id for c in self._circle.caregivers()}:
                self._open_again(alert, everyone, now)
        elif there.everyone_at is None and late(there.opened_at):
            self._data.change("alert", {"everyone_at": utc_text(now)}, "id = ?", (alert,))
            told = self._told(alert)
            self._tell(alert, [c for c in everyone if c.person_id not in told], now)

    def _mind_who_reaches_out(self, there: Open, now: datetime) -> None:
        """Reminds whoever said they'd reach out to the owner of an offline phone, once and only them; later their word runs out, and nobody is
        told: everyone has had their message, and the page says that nobody is reaching out."""
        if there.checking_by is None:
            return
        since = datetime.fromisoformat(there.checking_since)
        c = next((c for c in self._circle.caregivers() if c.person_id == there.checking_by), None)
        if c is None or now >= since + OFFLINE_CHECK_WITHIN:
            self._data.change("alert", {"checking_by": None, "checking_since": None}, "id = ?", (there.id,))
        elif now >= since + REMIND_AFTER and not self._data.row("notification", "1", "kind = 'alert' AND recipient_id = ? AND key LIKE ? AND created_utc > ?",
                                                                (c.person_id, f"alert:{there.id}:{REMINDER}:%", there.checking_since)):
            self._tell(there.id, [c], now, REMINDER)

    def _open_again(self, alert: int, tell: list[Caregiver], now: datetime) -> None:
        self._data.change("alert", {"checking_by": None, "checking_since": None, "everyone_at": utc_text(now)}, "id = ?", (alert,))
        self._tell(alert, tell, now)

    # Being told -------------------------------------------------------------------------

    def told_now(self, kind: str) -> list[Caregiver]:
        """Who has been sent the open alert of this kind: not those it waits for until their quiet hours end."""
        there = self._of(kind)
        sent = self._sent_to(there.id) if there else set()
        return [c for c in self._circle.caregivers() if c.person_id in sent]

    def _sent_to(self, alert: int) -> set[int]:
        return {p for (p,) in self._data.rows("notification", "recipient_id", "kind = 'alert' AND status = 'sent' AND key LIKE ?", (f"alert:{alert}:%",))}

    def _told(self, alert: int) -> set[int]:
        return {p for (p,) in self._data.rows("notification", "recipient_id", "kind = 'alert' AND key LIKE ?", (f"alert:{alert}:%",))}

    def _tell(self, alert: int, people: list[Caregiver], now: datetime, about: str = "") -> None:
        """`about`: REMINDER or BACK, if it isn't that there is an alert."""
        [(kind,)] = self._data.rows("alert", "kind", "id = ?", (alert,))
        for c in people:
            held = self._is_quiet(c, now, kind)
            key = f"alert:{alert}:{f'{about}:' if about else ''}{utc_text(now)}"
            self._data.add("notification", "IGNORE", recipient_id=c.person_id, status="held" if held else "sent", kind="alert", key=key,
                           title=TITLE, body="", screen="home", created_utc=utc_text(now), **({} if held else self._sent_now(now)))
            if not held:
                self._tell_app(c.person_id, key)

    @staticmethod
    def _sent_now(now: datetime) -> dict:
        return {"local_date": now.date().isoformat(), "expires_utc": utc_text(now + engine.LIFETIME["alert"])}

    def _is_quiet(self, c: Caregiver, now: datetime, kind: str | None = None) -> bool:
        return not c.wake_me and not (kind == HIGH and c.high_pressure_wakes) and self._store.preferences(c.person_id).is_quiet(now)

    def _after_quiet_hours(self, alert: int, now: datetime) -> None:
        """Sends what waited about an open alert, unless someone is checking by now. That a phone is offline is told all the same: everyone gets
        that message once, and sees who is reaching out."""
        now_open = self._open("id", alert)
        there = {c.person_id: c for c in self._hear(now_open.kind)}
        for i, person, key in self._data.rows("notification", "id, recipient_id, key", "kind = 'alert' AND status = 'held' AND key LIKE ?",
                                              (f"alert:{alert}:%",)):
            if person not in there or not self._is_worth_sending(now_open, key, person):
                self._data.change("notification", {"status": "dropped"}, "id = ?", (i,))
            elif not self._is_quiet(there[person], now, now_open.kind):
                self._data.change("notification", {"status": "sent", **self._sent_now(now)}, "id = ?", (i,))
                self._tell_app(person, key)

    def _back_after_quiet_hours(self, now: datetime) -> None:
        """Sends what waited about a phone that is back, unless it is offline again."""
        there = {c.person_id: c for c in self._circle.caregivers()}
        for i, person, key in self._data.rows("notification", "id, recipient_id, key", "kind = 'alert' AND status = 'held' AND key LIKE ?",
                                              (f"alert:%:{BACK}:%",)):
            if person not in there or self._away():
                self._data.change("notification", {"status": "dropped"}, "id = ?", (i,))
            elif not self._is_quiet(there[person], now):
                self._data.change("notification", {"status": "sent", **self._sent_now(now)}, "id = ?", (i,))
                self._tell_app(person, key)

    @staticmethod
    def _is_worth_sending(there: Open, key: str, person: int) -> bool:
        """Whether a message about an open alert still is: nobody is checking, or it is a reminder to whoever said they'd reach out."""
        if f":{REMINDER}:" in key:
            return there.checking_by == person
        return there.checking_by is None or there.kind == OFFLINE

    def _tell_app(self, person: int, key: str) -> None:
        """A caregiver with a circle of their own hears it on their phone too."""
        own = self._store.own_circle(person)
        if own is not None:
            self._server.circle(own).alert_from(self._data.circle_id, key)

    def tell_of_page(self, c: Caregiver) -> None:
        """Sends a caregiver a message that there is something on their page, in the words of an alert: it can't say more. The latest
        only. It waits for their quiet hours to end by itself (`is_waiting`), as the circle may be turned off by then."""
        now = self._server.clock()
        self._data.remove("notification", "kind = 'alert' AND recipient_id = ? AND key LIKE ?", (c.person_id, f"{ON_PAGE}:%"))
        self._data.add("notification", recipient_id=c.person_id, status="sent", kind="alert", key=f"{ON_PAGE}:{utc_text(now)}",
                       title=TITLE, body="", screen="home", created_utc=utc_text(now), local_date=now.date().isoformat(),
                       expires_utc=utc_text(now + PAGE_LIFETIME))

    def stop(self) -> None:
        """Ends the open alerts without a word: the owner is turning off coach, and that is what everyone is told."""
        now = self._server.clock()
        for kind in ANSWERS:
            self._close(kind, now)
        # Nor is anyone told that the phone is back.
        self._data.change("alert", {"back_at": utc_text(now)}, "kind = ? AND back_at IS NULL", (OFFLINE,))
        self._data.change("notification", {"status": "dropped"}, "kind = 'alert' AND status = 'held' AND key LIKE ?", (f"alert:%:{BACK}:%",))

    def is_waiting(self, key: str, person: int) -> bool:
        """Whether a message is still worth sending to `person` now: its alert is open and nobody is checking, the phone is still
        back, it is about their page and outside their quiet hours, or about glucose (`GlucoseNotices.is_waiting`)."""
        if key.startswith(f"{ON_PAGE}:"):
            c = self._store.caregiver(self._data.circle_id, person)
            return c is not None and not self._is_quiet(c, self._server.clock())
        if key.startswith((f"alert:{GLUCOSE_LOW}:", f"alert:{GLUCOSE_HIGH}:")):
            return self._circle.glucose_notices.is_waiting(key.removeprefix("alert:"), person)
        if f":{BACK}:" in key:
            return self._store.caregiver(self._data.circle_id, person) is not None and self._away() is None
        there = self._open("id", int(key.split(":")[1]))
        return there is not None and self._is_worth_sending(there, key, person)

    # What caregivers see and say --------------------------------------------------------

    def is_quiet(self) -> bool:
        """Whether there is nothing to check on, of any kind. A caregiver isn't told of the kinds they switched off, and there is no alert
        if everyone did, but their page mustn't say then that there is none."""
        pressure = self._circle.blood_pressure
        reading = pressure.very_high() if pressure.is_on else None
        return (self._data.row("alert", "1", "ended_at IS NULL") is None and not (reading and self._is_new(reading))
                and not self._unseen_days(self._server.clock()))

    def open_for(self, reader: int) -> list[dict]:
        """The open alerts of the kinds one caregiver is told of, in their words (`shown_to`), the most pressing first."""
        return [alert for kind in (HIGH, NOT_UP, MISSED, OFFLINE) if reader in {c.person_id for c in self._hear(kind)} and (alert := self.shown_to(reader, kind))]

    def shown_to(self, reader: int, kind: str) -> dict | None:
        """The open alert of one kind, in one caregiver's words; None if there is none. `about`: what is known, in sentences. `doses` and
        `count`: those a MISSED one is about, and how many. `signs`: what a NOT_UP one goes by, as (what, what it says).
        For someone with another time than the owner: `there`, the owner's time (a NOT_UP one's `about` has it), and `whose_times`, that the
        others are the owner's too. `asleep`: that the owner is usually asleep now.
        `checking`: who is, `since` when, and `since_said`: that on the owner's clock, saying so if the reader's differs."""
        with self._data.transaction():
            is_on = {MISSED: self._circle.medication, HIGH: self._circle.blood_pressure}.get(kind)
            there = self._of(kind) if is_on is None or is_on.is_on else None
            if there is None or kind == HIGH and self._reading(there) is None:
                return None
            by, whose = there.checking_by, self._store.owner_name(self._data.circle_id, reader)
            checking, apart = None, self._circle.apart(reader)
            if by is not None:
                checking = {"you": by == reader, "name": self._store.alias(self._data.circle_id, by), "since": there.checking_since,
                            "since_said": since(there.checking_since, self._circle.zone) + ("" if apart.is_same else f" where {whose} is")}
            return {"id": there.id, "kind": kind, "circle": self._data.circle_id, "who": whose, "checking": checking,
                    "there": None if apart.is_same or kind == NOT_UP else apart.said(whose),
                    "asleep": self._asleep(whose, apart.there) if kind == MISSED else None,
                    "whose_times": None if apart.is_same else f"Days and times are where {whose} is.",
                    **(self._missed_said(there.id, whose, apart.is_other_day) if kind == MISSED else
                       self._high_said(there, whose, apart.is_other_day) if kind == HIGH else
                       self._offline_said(there.about_at, whose, apart.is_other_day) if kind == OFFLINE else
                       self._not_up_said(date.fromisoformat(there.about_day), whose, apart))}

    def _asleep(self, whose: str, now: datetime) -> str | None:
        """That the owner is usually asleep `now`, before someone calls. Not said of a very high blood pressure: they have just measured, so
        they are up, and it could stop someone from calling. Nor of "not up yet", which says when they usually get up."""
        sleep = self._circle._sleep_settings()
        bedtime, wake = (time.fromisoformat(sleep[name]) if sleep[name] else usual for name, usual in (("bedtime", BEDTIME), ("wake", WAKE)))
        return f"{whose} is usually asleep until about {about_minute(minutes(wake))}." if now.time() in engine.SleepWindow(bedtime, wake) else None

    def _missed_said(self, alert: int, whose: str, is_named: bool) -> dict:
        """`is_named`: days by their names, here and below, as it is another day for the reader."""
        names = self._circle.medication.names()
        doses = [(names[m], local) for m, local in self._doses(alert)]
        about = f"for {doses[0][0]}" if len({name for name, _ in doses}) == 1 else "for medicines"
        today = self._server.clock().astimezone(self._circle.zone).date()
        said, silent = medicines.doses_said(doses, today, is_named), self._silent(whose, self._circle.medication.silent_since(), "an answer may be waiting on it", is_named)
        # They may, as the server knows how the phone is set now, not how it was then.
        off = ([f"Notifications are turned off on {whose}’s phone, so {whose} may not have seen the reminder{'' if len(doses) == 1 else 's'}."]
               if self._circle.notifications_off.shows else [])
        return {"title": f"{whose} hasn’t answered {'a reminder' if len(doses) == 1 else f'{len(doses)} reminders'} {about}",
                "about": [*(f"{line}." for line in said), "It may have been taken without tapping the button.", *off, *([silent] if silent else [])],
                "count": len(doses), "doses": said, "silent": silent, "signs": []}

    def _high_said(self, there: Open, whose: str, is_named: bool) -> dict:
        """What was measured, and what to do: the same as the owner is told (`blood_pressure_words.WHAT_TO_DO`)."""
        reading, now = self._reading(there), self._server.clock().astimezone(self._circle.zone)

        def when_said(r) -> str:
            at = r.at.astimezone(self._circle.zone)
            return f"{medicines.day_name(at.date(), now.date(), is_named=True)} at {clock(f'{at:%H:%M}')}, {ago(at, now)}" if is_named else when(at, now)

        later = next((r for r in self._circle.blood_pressure.readings(reading.at) if r.at > reading.at), None)
        about = [f"{when_said(reading)}.",
                 f"If {whose} has chest or back pain, is short of breath, feels numb or weak, or has trouble seeing or speaking, they need an"
                 " ambulance now. If not, they should sit still and measure again.",
                 f"A later reading: {later.said}. {when_said(later)}." if later else "No later reading yet."]
        return {"title": f"{whose}’s blood pressure was very high: {reading.said}", "about": about, "count": 0, "doses": [], "silent": None, "signs": []}

    def _offline_said(self, about_at: str, whose: str, is_named: bool) -> dict:
        at, today = datetime.fromisoformat(about_at).astimezone(self._circle.zone), self._server.clock().astimezone(self._circle.zone).date()
        medicines_too = ", and we can’t tell whether medicines were taken" if self._circle.medication.is_on else ""
        return {"title": f"{whose}’s phone has been offline since {clock(f'{at:%H:%M}')} {medicines.day_name(at.date(), today, on=True, is_named=is_named)}",
                "about": ["It may be switched off, or have no internet.", f"Until it’s back online, nothing new arrives here{medicines_too}."],
                "count": 0, "doses": [], "silent": None, "signs": []}

    def offline_said(self, reader: int) -> dict | None:
        """The `title` and `about` of a phone that is offline, for as long as it is, also once someone has said that the owner is all right, and
        for someone who isn't told of it."""
        away = self._away()
        return away and self._offline_said(away[2], self._store.owner_name(self._data.circle_id, reader), self._circle.apart(reader).is_other_day)

    def back_for(self, reader: int) -> dict | None:
        """That the phone is back, for a caregiver who was told and hasn't said OK: `notice`, the line's id, and otherwise as `shown_to`."""
        notice, apart = self._store.notice_of(self._data.circle_id, reader, BACK), self._circle.apart(reader)
        if notice is None:
            return None
        title, *about = (medicines.with_days(line, apart.there.date(), apart.is_other_day) for line in self._back_said(reader, self._server.clock()))
        whose = self._store.owner_name(self._data.circle_id, reader)
        [(alert,)] = self._data.rows("alert", "MAX(id)", "kind = ? AND back_at IS NOT NULL", (OFFLINE,))
        return {"id": alert, "kind": BACK, "notice": notice, "circle": self._data.circle_id, "who": whose, "title": title.rstrip("."), "about": about,
                "checking": None, "there": None, "asleep": None, "whose_times": None if apart.is_same else f"Days and times are where {whose} is.",
                "count": 0, "doses": [], "silent": None, "signs": []}

    def _not_up_said(self, day: date, whose: str, apart: Apart) -> dict:
        """Only what was measured: nobody knows why there is no sign of them."""
        first_up, now, is_named = self._circle.first_up, apart.there, apart.is_other_day
        # Anything before the morning began isn't counted, and may not be known.
        begins = first_up.morning(day)
        lately = f"since {clock(f'{begins:%H:%M}')}" + ("" if day == now.date() else f" {medicines.day_name(day, now.date(), on=True, is_named=is_named)}")
        steps, worn = first_up.steps_since(day), first_up.is_worn()
        signs = [("Phone", f"Not used {lately}"), ("Steps", f"{steps if steps else 'None'} {lately}")]
        about = [f"{apart.said(whose)}{_usually_up(whose, first_up.expected(day), day)}",
                 f"No phone use {lately}, and only {steps} step{'' if steps == 1 else 's'}." if steps else f"No phone use or steps {lately}."]
        if worn is not None:
            signs.append(("Watch or band", f"Being worn, and suggests {whose} is still resting" if worn else "Not being worn"))
            about.append(f"A watch or band suggests {whose} is still resting." if worn else
                         f"{whose}’s watch or band isn’t being worn.")
        silent = self._silent(whose, self._circle.silent_since(), "it may have been used since", is_named)
        return {"title": f"{whose} may not be up yet", "about": about + ([silent] if silent else []), "count": 0,
                "doses": [], "silent": silent, "signs": signs}

    def _silent(self, whose: str, since: datetime | None, so: str, is_named: bool) -> str | None:
        """What the owner's phone may know, if it hasn't been in touch `since` a while ago."""
        if since is None:
            return None
        at, today = since.astimezone(self._circle.zone), self._server.clock().astimezone(self._circle.zone).date()
        return f"{whose}’s phone hasn’t sent anything since {clock(f'{at:%H:%M}')} {medicines.day_name(at.date(), today, on=True, is_named=is_named)}, so {so}."

    def _doses(self, alert: int) -> list[tuple[int, str]]:
        return self._data.rows("dose", "medicine_id, due_local", "alert_id = ? AND answer IS NOT 'taken'", (alert,),
                               "ORDER BY due_utc, medicine_id")

    def answer(self, alert: int, person: int, said: str, count: int | None = None) -> dict | None:
        """One of the kind's ANSWERS from a caregiver; answers what they see then. `count`: how many doses their page showed, when they
        say how it went. ApiError(404) once it has ended, 409 if someone else is checking or more doses joined since."""
        now = self._server.clock()
        if said == SEEN and (back := self.back_for(person)):
            self._store.notice_read(back["notice"], person, now)
            return None
        with self._data.transaction():
            there = self._open("id", alert)
            if there is None:
                raise ApiError(404, "this alert has ended")
            if said not in ANSWERS[there.kind]:
                raise ApiError(400, f"answer must be one of {', '.join(ANSWERS[there.kind])}")
            by = there.checking_by
            if said == CHECK:
                # Only the first of two who tap at once: the row says who, and both read it.
                self._data.change("alert", {"checking_by": person, "checking_since": utc_text(now)}, "id = ? AND checking_by IS NULL",
                                  (alert,))
                return self.shown_to(person, there.kind)
            if by not in (None, person):
                raise ApiError(409, f"{self._store.alias(self._data.circle_id, by)} is checking")
            if said == CANT:
                if by == person:
                    self._open_again(alert, [c for c in self._hear(there.kind) if c.person_id != person], now)
                return self.shown_to(person, there.kind)
            name = self._store.alias(self._data.circle_id, person)
            if said == UP:
                today = medicines.stored_day(now.astimezone(self._circle.zone).date(), on=True)
                self._end(there, person, lambda whose: f"{name} said {today} that {whose} was up.")
                return None
            if said == FINE and there.kind == OFFLINE:
                self._end(there, person, lambda whose: f"{name} reached out to {whose}, and says they’re all right.")
                return None
            if said == FINE:
                self._end(there, person, lambda whose: f"{name} checked on {whose} about the very high blood pressure, and says they’re all right.")
                return None
            doses = self._doses(alert)
            if count != len(doses):
                raise ApiError(409, "there is more to check on: read it again")
            self._circle.medication.set_answer(doses, said, person)
            self._circle.medication.changed()
            self._end(there, person, lambda whose: f"{name} checked on {whose}: the medicine {'was' if said == TAKEN else 'wasn’t'} taken.")
        return None

    def owner_answered(self) -> None:
        """The owner said they took a medicine: ends the alert about missed doses once that is all of them. It also shows they are up."""
        with self._data.transaction():
            there = self._of(MISSED)
            if there and not self._doses(there.id):
                self._end(there, None, lambda whose: f"{whose} has answered: the medicine was taken.")
        self._circle.first_up.look()
        self.owner_seen()

    def owner_seen(self) -> None:
        """Ends "not up yet" at the first sign that they are up."""
        with self._data.transaction():
            there = self._of(NOT_UP)
            up = there and self._circle.first_up.since(date.fromisoformat(there.about_day))
            if up:
                self._end(there, None, lambda whose: f"{whose} was up at {clock(f'{up:%H:%M}')} {medicines.stored_day(up.date(), on=True)}.")

    def _end(self, there: Open, by: int | None, outcome) -> None:
        """`outcome`: what the others who were told read, given their name for the owner."""
        now, alert = self._server.clock(), there.id
        told = self._told(alert) | {there.checking_by}
        self._ended(alert, now)
        for c in self._circle.caregivers():
            if c.person_id in told and c.person_id != by:
                whose = self._store.owner_name(self._data.circle_id, c.person_id)
                self._store.tell(self._data.circle_id, c.person_id, outcome(whose), now, "outcome", f"outcome:{alert}")


def since(at: str, zone: ZoneInfo) -> str:
    """When someone started checking, on the owner's clock."""
    return clock(f"{datetime.fromisoformat(at).astimezone(zone):%H:%M}")


def _usually_up(whose: str, expected: Expected | None, day: date) -> str:
    """When the owner is expected up on a day like `day`: a sentence that follows another, or nothing."""
    if expected is None:
        return ""
    at = about_minute(expected.minutes)
    return {WEEKDAY: f" {whose} is usually up at about {at} on {day:%A}s.", ALL_DAYS: f" {whose} is usually up at about {at}.",
            SET: f" {whose}’s wake time is set to {clock_at(expected.minutes)}."}[expected.basis]
