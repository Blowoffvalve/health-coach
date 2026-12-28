"""What a circle's caregivers are asked to check on, and who is doing it (#56): missed doses for now, "not up yet" later (#57).

A circle has one alert open at a time. More missed doses join it, and tell everyone told so far again unless someone is checking:
an alert nobody acted on mustn't silence the next. The primary caregivers are told first, or everyone if there are
none; after CHECK_WITHIN with nobody checking, everyone. "I'll check" pauses that for CHECK_WITHIN, for one person at a time. It
ends when that person says how it went, or the owner answers the reminders after all.

Being told is a `notification` of kind 'alert' per person, 'held' during their quiet hours. It never says what about: it goes
through Google or Apple (`coach/push.py`), and to the app of a caregiver who has a circle of their own. Nobody's page says who was
told and didn't act."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from coach import engine, medicines
from coach.changes import clock
from coach.errors import ApiError
from coach.medication import DOSE, LOOK_BACK
from coach.schema import utc_text
from coach.store import Caregiver

CHECK_WITHIN = timedelta(hours=1)
TITLE = "There’s an alert for you"
# The key of a message about something on a caregiver's page rather than an alert, and how long it is worth sending: a night of quiet hours.
ON_PAGE, PAGE_LIFETIME = "alert:page", timedelta(hours=24)
# What someone can answer.
CHECK, TAKEN, NOT_TAKEN, CANT = ANSWERS = "check", "taken", "not_taken", "cant"


@dataclass(frozen=True)
class Open:
    """The alert that is open. Times are UTC text."""
    id: int
    opened_at: str
    everyone_at: str | None
    checking_by: int | None
    checking_since: str | None


class Alerts:
    def __init__(self, circle, server):
        """`circle`: its CircleCoach; `server`: the Coach."""
        self._circle, self._data, self._server, self._store = circle, circle.data, server, server.store

    def _open(self) -> Open | None:
        row = self._data.row("alert", "id, opened_at, everyone_at, checking_by, checking_since", "ended_at IS NULL")
        return Open(*row) if row else None

    def has_ended(self, alert: int) -> bool:
        return self._data.row("alert", "1", "id = ? AND ended_at IS NULL", (alert,)) is None

    def tick(self) -> None:
        """Every minute: opens an alert if there are doses for one, lets it go on to everyone, and tells whoever's quiet hours ended."""
        now = self._server.clock()
        if not self._circle.medication.is_on:
            self._data.change("alert", {"ended_at": utc_text(now), "checking_by": None, "checking_since": None}, "ended_at IS NULL")
            return
        with self._data.transaction():
            missed = medicines.to_alert(self._circle.medication.doses(now - LOOK_BACK), self._dont_skip(), now)
            there = self._open()
            if missed:
                alert = there.id if there else self._add(now)
                for d in missed:
                    self._data.change("dose", {"alert_id": alert}, DOSE, (d.medicine, d.due_local))
                everyone = self._circle.caregivers()
                first = [c for c in everyone if c.is_primary]
                if not there:
                    if not first:
                        self._data.change("alert", {"everyone_at": utc_text(now)}, "id = ?", (alert,))
                    self._tell(alert, first or everyone, now)
                elif there.checking_by is None:
                    self._tell(alert, everyone if there.everyone_at else first, now)
            if there := self._open():
                self._go_on(there, now)
                self._after_quiet_hours(now)

    def _dont_skip(self) -> set[int]:
        return {i for (i,) in self._data.rows("medicine", "id", "dont_skip = 1")}

    def _add(self, now: datetime) -> int:
        [(last,)] = self._data.rows("alert", "COALESCE(MAX(id), 0)")
        self._data.add("alert", id=last + 1, opened_at=utc_text(now))
        return last + 1

    def _go_on(self, there: Open, now: datetime) -> None:
        """To everyone, once whoever was checking hasn't said how it went in time or can't see the circle any more, or nobody has
        said they'll check."""
        alert, by = there.id, there.checking_by
        everyone = self._circle.caregivers()
        late = lambda at: now >= datetime.fromisoformat(at) + CHECK_WITHIN
        if by is not None:
            if late(there.checking_since) or by not in {c.person_id for c in everyone}:
                self._open_again(alert, everyone, now)
        elif there.everyone_at is None and late(there.opened_at):
            self._data.change("alert", {"everyone_at": utc_text(now)}, "id = ?", (alert,))
            told = self._told(alert)
            self._tell(alert, [c for c in everyone if c.person_id not in told], now)

    def _open_again(self, alert: int, tell: list[Caregiver], now: datetime) -> None:
        self._data.change("alert", {"checking_by": None, "checking_since": None, "everyone_at": utc_text(now)}, "id = ?", (alert,))
        self._tell(alert, tell, now)

    # Being told -------------------------------------------------------------------------

    def _told(self, alert: int) -> set[int]:
        return {p for (p,) in self._data.rows("notification", "recipient_id", "kind = 'alert' AND key LIKE ?", (f"alert:{alert}:%",))}

    def _tell(self, alert: int, people: list[Caregiver], now: datetime) -> None:
        for c in people:
            held = self._is_quiet(c, now)
            key = f"alert:{alert}:{utc_text(now)}"
            self._data.add("notification", "IGNORE", recipient_id=c.person_id, status="held" if held else "sent", kind="alert", key=key,
                           title=TITLE, body="", screen="home", created_utc=utc_text(now), **({} if held else self._sent_now(now)))
            if not held:
                self._tell_app(c.person_id, key)

    @staticmethod
    def _sent_now(now: datetime) -> dict:
        return {"local_date": now.date().isoformat(), "expires_utc": utc_text(now + engine.LIFETIME["alert"])}

    def _is_quiet(self, c: Caregiver, now: datetime) -> bool:
        return not c.wake_me and self._store.preferences(c.person_id).is_quiet(now)

    def _after_quiet_hours(self, now: datetime) -> None:
        """Sends what waited, unless someone is checking by now or it is about an earlier alert."""
        now_open = self._open()
        there = {c.person_id: c for c in self._circle.caregivers()}
        for i, person, key in self._data.rows("notification", "id, recipient_id, key", "kind = 'alert' AND status = 'held'"):
            if now_open.checking_by is not None or person not in there or not key.startswith(f"alert:{now_open.id}:"):
                self._data.change("notification", {"status": "dropped"}, "id = ?", (i,))
            elif not self._is_quiet(there[person], now):
                self._data.change("notification", {"status": "sent", **self._sent_now(now)}, "id = ?", (i,))
                self._tell_app(person, key)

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
        """Ends the open alert without a word: the owner is turning off coach, and that is what everyone is told."""
        self._data.change("alert", {"ended_at": utc_text(self._server.clock()), "checking_by": None, "checking_since": None}, "ended_at IS NULL")
        self._data.change("notification", {"status": "dropped"}, "kind = 'alert' AND status = 'held'")

    def is_waiting(self, key: str, person: int) -> bool:
        """Whether a message is still worth sending to `person` now: its alert is open and nobody is checking, or it is about their
        page and outside their quiet hours."""
        if key.startswith(f"{ON_PAGE}:"):
            c = self._store.caregiver(self._data.circle_id, person)
            return c is not None and not self._is_quiet(c, self._server.clock())
        there = self._open()
        return there is not None and there.checking_by is None and key.startswith(f"alert:{there.id}:")

    # What caregivers see and say --------------------------------------------------------

    def shown_to(self, reader: int) -> dict | None:
        """The open alert, in one caregiver's words; None if there is none. `count`: how many doses it is about."""
        with self._data.transaction():
            there = self._open() if self._circle.medication.is_on else None
            if there is None:
                return None
            alert, by = there.id, there.checking_by
            names = self._circle.medication.names()
            doses = [(names[m], local) for m, local in self._doses(alert)]
            whose = self._store.owner_name(self._data.circle_id, reader)
            about = f"for {doses[0][0]}" if len({name for name, _ in doses}) == 1 else "for medicines"
            checking = None
            if by is not None:
                checking = {"you": by == reader, "name": self._store.alias(self._data.circle_id, by), "since": there.checking_since}
            return {"id": alert, "circle": self._data.circle_id, "who": whose, "count": len(doses), "checking": checking,
                    "title": f"{whose} hasn’t answered {'a reminder' if len(doses) == 1 else f'{len(doses)} reminders'} {about}",
                    "doses": medicines.doses_said(doses), "silent": self._silent(whose)}

    def _silent(self, whose: str) -> str | None:
        """That an answer may be on the owner's phone, if it hasn't been in touch for a while."""
        since = self._circle.medication.silent_since()
        if since is None:
            return None
        at = since.astimezone(ZoneInfo(self._data.time_zone))
        return (f"{whose}’s phone hasn’t been in touch since {medicines.DAYS[at.weekday()]} {clock(f'{at:%H:%M}')}, so an answer may be waiting"
                " on it.")

    def _doses(self, alert: int) -> list[tuple[int, str]]:
        return self._data.rows("dose", "medicine_id, due_local", "alert_id = ? AND answer IS NOT 'taken'", (alert,),
                               "ORDER BY due_utc, medicine_id")

    def answer(self, alert: int, person: int, said: str, count: int | None = None) -> dict | None:
        """One of ANSWERS from a caregiver; answers what they see then. `count`: how many doses their page showed, when they say how
        it went. ApiError(404) once it has ended, 409 if someone else is checking or more doses joined since."""
        if said not in ANSWERS:
            raise ApiError(400, f"answer must be one of {', '.join(ANSWERS)}")
        now = self._server.clock()
        with self._data.transaction():
            there = self._open()
            if there is None or there.id != alert:
                raise ApiError(404, "this alert has ended")
            by = there.checking_by
            if said == CHECK:
                # Only the first of two who tap at once: the row says who, and both read it.
                self._data.change("alert", {"checking_by": person, "checking_since": utc_text(now)}, "id = ? AND checking_by IS NULL",
                                  (alert,))
                return self.shown_to(person)
            if by not in (None, person):
                raise ApiError(409, f"{self._store.alias(self._data.circle_id, by)} is checking")
            if said == CANT:
                if by == person:
                    self._open_again(alert, [c for c in self._circle.caregivers() if c.person_id != person], now)
                return self.shown_to(person)
            doses = self._doses(alert)
            if count != len(doses):
                raise ApiError(409, "there is more to check on: read it again")
            self._circle.medication.set_answer(doses, said, person)
            self._circle.medication.changed()
            name = self._store.alias(self._data.circle_id, person)
            self._end(alert, person, lambda whose: f"{name} checked on {whose}: the medicine {'was' if said == TAKEN else 'wasn’t'} taken.")
        return None

    def owner_answered(self) -> None:
        """Ends the alert once the owner has said they took everything it is about."""
        with self._data.transaction():
            there = self._open()
            if there and not self._doses(there.id):
                self._end(there.id, None, lambda whose: f"{whose} has answered: the medicine was taken.")

    def _end(self, alert: int, by: int | None, outcome) -> None:
        """`outcome`: what the others who were told read, given their name for the owner."""
        now = self._server.clock()
        told = self._told(alert) | {c for (c,) in self._data.rows("alert", "checking_by", "id = ? AND checking_by IS NOT NULL", (alert,))}
        self._data.change("alert", {"ended_at": utc_text(now), "checking_by": None, "checking_since": None}, "id = ?", (alert,))
        self._data.change("notification", {"status": "dropped"}, "kind = 'alert' AND status = 'held'")
        for c in self._circle.caregivers():
            if c.person_id in told and c.person_id != by:
                whose = self._store.owner_name(self._data.circle_id, c.person_id)
                self._store.tell(self._data.circle_id, c.person_id, outcome(whose), now, "outcome", f"outcome:{alert}")


def since(at: str, zone: ZoneInfo) -> str:
    """When someone started checking, on the owner's clock."""
    return clock(f"{datetime.fromisoformat(at).astimezone(zone):%H:%M}")
