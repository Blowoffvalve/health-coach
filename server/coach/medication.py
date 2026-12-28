"""One circle's medicines (#56): the list, each dose with its reminders and answer, and how many are left. The rules are in
`coach/medicines.py`, what caregivers are alerted about in `coach/alerts.py`.

A medicine is a draft until a person has checked every line of it (`confirm`): a photo read by the model can't remind anyone of
anything. After that it doesn't change; a new dose or time is a new medicine, checked again."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from coach import engine, medicines
from coach.errors import ApiError
from coach.medicines import Dose, Schedule
from coach.schema import CADENCES, utc_text

COLUMNS = ("id, name, strength, directions, amount, unit, weekdays, confirmed_at, planned_until, planned_local, dont_skip, paused_at, count_left,"
           " counted_at, refill_days, refill_told")
# The most medicines a circle can have, times a day one can have, and characters its texts can have.
MOST, TIMES_MOST, NAME_MAX, DIRECTIONS_MAX = 40, 6, 80, 300
AMOUNT_MAX, COUNT_MAX = 1000, 100_000
# How far back missed doses are looked for: far enough for two in a row of a weekly medicine.
LOOK_BACK = timedelta(days=30)
# The hour a digest is ready, on the caregiver's clock.
DIGEST_HOUR = 8
# Doses due this long before a digest are settled: answered, or missed.
SETTLED = timedelta(hours=2)
UNDO_FOR = timedelta(hours=1)
# One dose, given its medicine and `due_local`.
DOSE = "medicine_id = ? AND due_local = ?"


@dataclass(frozen=True)
class Medicine:
    """One on the list. `left`: how many there should be now, None until someone has counted; `days_left`: until the first dose there
    isn't enough for. `lines`: what a person checks, as
    (what, value), a value empty while it isn't known."""
    id: int
    name: str
    strength: str
    directions: str
    amount: float | None
    unit: str
    schedule: Schedule
    is_confirmed: bool
    dont_skip: bool
    is_paused: bool
    left: float | None
    days_left: float | None
    counted_at: str | None
    refill_days: int
    refill_told: int | None
    planned_until: datetime | None
    planned_local: str | None
    needs_count: bool  # counted before coach was turned off: nobody knows what was taken since

    @property
    def full_name(self) -> str:
        return medicines.full_name(self.name, self.strength)

    @property
    def how_many(self) -> str:
        return medicines.how_many(self.amount, self.unit) if self.amount else ""

    @property
    def when(self) -> str:
        return self.schedule.text if self.schedule.times and self.schedule.weekdays else ""

    @property
    def lines(self) -> tuple[tuple[str, str], ...]:
        return ("Name", self.name), ("Strength", self.strength), ("How many", self.how_many), ("When", self.when)

    @property
    def missing(self) -> list[str]:
        """The lines it can't do without. A syrup may have no strength."""
        return [what for what, value in self.lines if not value and what != "Strength"]


class Medication:
    def __init__(self, circle, server):
        """`circle`: its CircleCoach; `server`: the Coach."""
        self._circle, self._data, self._server, self._store = circle, circle.data, server, server.store

    @property
    def is_on(self) -> bool:
        return self._store.modules(self._data.circle_id)["medication"]

    def _now(self) -> datetime:
        """On the owner's clock."""
        return self._server.clock().astimezone(ZoneInfo(self._data.time_zone))

    # The list ---------------------------------------------------------------------------

    def all(self) -> list[Medicine]:
        """Drafts too, by name; not those removed."""
        with self._data.transaction():
            times, now = {}, self._now()
            [(back_on,)] = self._data.rows("time_off", "COALESCE(MAX(on_at), '')")
            for medicine, at in self._data.rows("dose_time", "medicine_id, time", then="ORDER BY time"):
                times.setdefault(medicine, []).append(at)
            return [self._medicine(row, tuple(times.get(row[0], ())), now, back_on) for row in self._data.rows(
                "medicine", COLUMNS, "removed_at IS NULL", then="ORDER BY name COLLATE NOCASE, id")]

    def confirmed(self) -> list[Medicine]:
        return [m for m in self.all() if m.is_confirmed]

    def find(self, medicine_id: int) -> Medicine | None:
        return next((m for m in self.all() if m.id == medicine_id), None)

    def _medicine(self, row, times: tuple[str, ...], now: datetime, back_on: str) -> Medicine:
        (i, name, strength, directions, amount, unit, weekdays, confirmed, planned, planned_local, dont_skip, paused, count, counted,
         refill_days, told) = row
        schedule = Schedule(times, weekdays)
        left = None if count is None else self._left(i, count, counted)
        ends = schedule.after(int(left / amount + 1e-9), now) if left is not None else None
        return Medicine(i, name, strength, directions, amount, unit, schedule, confirmed is not None, bool(dont_skip),
                        paused is not None, left, (ends - now) / timedelta(days=1) if ends else None, counted, refill_days, told,
                        datetime.fromisoformat(planned) if planned else None, planned_local, counted is not None and counted < back_on)

    def _left(self, medicine_id: int, count: float, counted_at: str) -> float:
        """The count less every dose due since, taken or not: it works for someone who never taps. A dose taken early, before the
        count, was gone from it already."""
        [(gone,)] = self._data.rows("dose", "COALESCE(SUM(amount), 0)", "medicine_id = ? AND due_utc > ?"
                                    " AND NOT (answer IS 'taken' AND answered_at <= ?)", (medicine_id, counted_at, counted_at))
        return max(0.0, count - gone)

    def add(self, person: int, name="", strength="", amount=None, unit="", times=(), weekdays=medicines.EVERY_DAY,
            directions="") -> int:
        """A draft: nothing happens with it until `confirm`. Returns its id. ApiError(400) for a value that can't be right."""
        values = self._checked(name, strength, amount, unit, times, weekdays, directions)
        with self._data.transaction():
            if len(self._data.rows("medicine", "1", "removed_at IS NULL")) >= MOST:
                raise ApiError(400, f"There can be at most {MOST} medicines")
            [(last,)] = self._data.rows("medicine", "COALESCE(MAX(id), 0)")
            times = values.pop("times")
            self._data.add("medicine", id=last + 1, added_by=person, added_at=utc_text(self._server.clock()), **values)
            self._set_times(last + 1, times)
        return last + 1

    def correct(self, medicine_id: int, **typed) -> None:
        """Replaces what a draft says. ApiError(409) once it is confirmed."""
        values = self._checked(**typed)
        times = values.pop("times")
        with self._data.transaction():
            if not self._data.change("medicine", values, "id = ? AND confirmed_at IS NULL AND removed_at IS NULL", (medicine_id,)):
                raise ApiError(409, "This one was checked already. Add it again to change it")
            self._set_times(medicine_id, times)

    def _set_times(self, medicine_id: int, times: list[str]) -> None:
        self._data.remove("dose_time", "medicine_id = ?", (medicine_id,))
        for at in times:
            self._data.add("dose_time", medicine_id=medicine_id, time=at)

    @staticmethod
    def _checked(name, strength, amount, unit, times, weekdays, directions="") -> dict:
        name, strength, directions = (" ".join(t.split()) for t in (name, strength, directions))
        times = sorted(set(times))
        if max(len(name), len(strength)) > NAME_MAX or len(directions) > DIRECTIONS_MAX:
            raise ApiError(400, "That was too much text")
        if not (name + strength + directions).isprintable():
            raise ApiError(400, "Use letters and numbers only")
        if amount is not None and not 0 < amount <= AMOUNT_MAX:
            raise ApiError(400, f"How many must be more than 0, at most {AMOUNT_MAX}")
        if unit not in medicines.UNITS:
            raise ApiError(400, "Pick what it is counted in from the list")
        if len(times) > TIMES_MOST or not all(_is_time(t) for t in times):
            raise ApiError(400, f"Give at most {TIMES_MOST} times, such as 08:00")
        if not set(weekdays) <= set(medicines.EVERY_DAY):
            raise ApiError(400, "Pick days of the week")
        return {"name": name, "strength": strength, "directions": directions, "amount": amount, "unit": unit, "times": times,
                "weekdays": "".join(sorted(set(weekdays)))}

    def confirm(self, medicine_id: int, person: int, seen: tuple) -> None:
        """Someone has checked every line, as they were `seen` (`Medicine.lines`): reminders start with the next dose.
        ApiError(409) if the lines have changed since, 400 while one is missing."""
        with self._data.transaction():
            there = self.find(medicine_id)
            if there is None:
                raise ApiError(404, "That medicine isn’t on the list any more")
            if there.is_confirmed:
                return
            if there.lines != seen:
                raise ApiError(409, "Someone corrected this. Check every line again")
            if there.missing:
                raise ApiError(400, "Fill in every line first")
            self._data.change("medicine", {"confirmed_by": person, "confirmed_at": utc_text(self._server.clock()),
                                           **self._planned(self._now())}, "id = ?", (medicine_id,))
            self._record(person, there, "started")

    def _confirmed(self, medicine_id: int) -> Medicine:
        there = self.find(medicine_id)
        if there is None or not there.is_confirmed:
            raise ApiError(404, "That medicine isn’t on the list any more")
        return there

    def remove(self, medicine_id: int, person: int) -> None:
        """Takes it off the list. A draft goes for good; one that was in use keeps its doses."""
        with self._data.transaction():
            there = self.find(medicine_id)
            if there is None:
                return
            self._refill_answered(medicine_id)
            if there.is_confirmed:
                self._stop_asking("medicine_id = ?", (medicine_id,))
                self._data.change("medicine", {"removed_at": utc_text(self._server.clock())}, "id = ?", (medicine_id,))
                self._record(person, there, "removed")
            else:
                self._data.remove("dose_time", "medicine_id = ?", (medicine_id,))
                self._data.remove("medicine", "id = ?", (medicine_id,))

    def set_dont_skip(self, medicine_id: int, on: bool, person: int) -> None:
        with self._data.transaction():
            there = self._confirmed(medicine_id)
            if there.dont_skip != on:
                self._data.change("medicine", {"dont_skip": int(on)}, "id = ?", (medicine_id,))
                self._record(person, there, "dont_skip_on" if on else "dont_skip_off")

    def set_paused(self, medicine_id: int, on: bool, person: int) -> None:
        """Paused, no dose is due, so nothing is reminded, missed or taken off the count."""
        with self._data.transaction():
            there = self._confirmed(medicine_id)
            if there.is_paused == on:
                return
            # What was due up to now still counts.
            if on:
                self._plan(there, self._now())
                self._stop_asking("medicine_id = ?", (medicine_id,))
            self._data.change("medicine", {"paused_at": utc_text(self._server.clock()) if on else None, **self._planned(self._now())},
                              "id = ?", (medicine_id,))
            self._record(person, there, "paused" if on else "resumed")

    def set_refill_days(self, medicine_id: int, days: int, person: int) -> None:
        if not 1 <= days <= 60:
            raise ApiError(400, "Give a number of days from 1 to 60")
        with self._data.transaction():
            there = self._confirmed(medicine_id)
            if there.refill_days != days:
                self._refill_answered(medicine_id)
                self._data.change("medicine", {"refill_days": days, "refill_told": None}, "id = ?", (medicine_id,))
                self._record(person, there, "refill_days", f"{days}")

    def bought(self, medicine_id: int, amount: float, person: int) -> None:
        """Adds what was bought to what is left; the first count, if there was none."""
        with self._data.transaction():
            there = self._confirmed(medicine_id)
            self._count(there, (there.left or 0) + self._amount(amount), person, "bought", amount)

    def counted(self, medicine_id: int, amount: float, person: int) -> None:
        """Replaces the count with one made by hand."""
        with self._data.transaction():
            self._count(self._confirmed(medicine_id), self._amount(amount, least=0), person, "counted", amount)

    @staticmethod
    def _amount(value: float | None, least: float = 0.01) -> float:
        if value is None or not least <= value <= COUNT_MAX:
            raise ApiError(400, "Type a number")
        return value

    def _count(self, there: Medicine, left: float, person: int, how: str, amount: float) -> None:
        # Doses due up to now come off the old count, not the new one.
        self._refill_answered(there.id)
        self._data.change("medicine", {"count_left": float(left), "counted_at": utc_text(self._server.clock()), "refill_told": None},
                          "id = ?", (there.id,))
        self._record(person, there, how, f"{medicines.number(amount)} {medicines.UNITS[there.unit]}".strip())

    def _record(self, person: int, there: Medicine, did: str, value: str = "") -> None:
        """In the record of settings changes, which everyone in the circle sees."""
        self._circle.record(person, "medicine", None, {"name": there.full_name, "did": did, "value": value})

    # Doses ------------------------------------------------------------------------------

    def doses(self, since: datetime) -> list[Dose]:
        """Those due since then, oldest first."""
        return [Dose(i, local, datetime.fromisoformat(due), n, datetime.fromisoformat(at) if at else None, answer, alert)
                for i, local, due, n, at, answer, alert in self._data.rows(
                    "dose", "medicine_id, due_local, due_utc, reminders, reminded_at, answer, alert_id",
                    "due_utc > ?", (utc_text(since),), "ORDER BY due_utc, medicine_id")]

    def names(self) -> dict[int, str]:
        """Every medicine's full name, also a removed one's."""
        return {i: medicines.full_name(name, strength) for i, name, strength in self._data.rows("medicine", "id, name, strength")}

    def _plan(self, m: Medicine, now: datetime) -> None:
        """Adds the doses that have come due since the last time, also those whose time a flight east jumped over: they are listed and
        counted, but as late ones aren't reminded."""
        on_this_clock = datetime.fromisoformat(m.planned_local).replace(tzinfo=now.tzinfo)
        for at in m.schedule.between(min(m.planned_until, on_this_clock), now):
            self._add_dose(m, at)

    @staticmethod
    def _planned(now: datetime) -> dict:
        return {"planned_until": utc_text(now), "planned_local": medicines.local_key(now)}

    def _stop_asking(self, where: str = "", args: tuple = ()) -> None:
        """Doses still waiting for an answer aren't asked about any more, so they won't be missed."""
        now = self._now()
        for d in self.doses(now - medicines.FINISH_UNTIL - medicines.ANSWER_WITHIN):
            if d.reminders and d.answer is None and not medicines.is_missed(d, now):
                self._data.change("dose", {"reminders": 0, "reminded_at": None}, f"{DOSE}" + (f" AND {where}" if where else ""),
                                  (d.medicine, d.due_local, *args))

    def stop(self) -> None:
        """The owner turns off coach: what was due up to now is on the list, and nobody is asked about it any more."""
        now = self._now()
        if self.is_on:
            for m in self.confirmed():
                if not m.is_paused:
                    self._plan(m, now)
        self._data.change("medicine", self._planned(now), "confirmed_at IS NOT NULL")
        self._stop_asking()

    def start_again(self) -> None:
        """Coach is back on: doses are due from now. Those in between are on no list, so they are neither missed nor off the count."""
        self._data.change("medicine", self._planned(self._now()), "confirmed_at IS NOT NULL")

    def recount(self, amounts: dict[int, float | None], person: int) -> None:
        """Counts of several at once, all or none; None for one that isn't counted now. ApiError as `counted`."""
        with self._data.transaction():
            for medicine_id, amount in amounts.items():
                if amount is not None:
                    self.counted(medicine_id, amount, person)

    def _add_dose(self, m: Medicine, at: datetime) -> None:
        self._data.add("dose", "IGNORE", medicine_id=m.id, due_local=medicines.local_key(at), due_utc=utc_text(at), amount=m.amount)

    def tick(self) -> list[dict]:
        """Every minute: plans the doses that came due, reminds of those without an answer, and says what is running out. Answers
        the notifications sent."""
        now = self._now()
        planned = self._planned(now)
        with self._data.transaction():
            if not self.is_on:
                # Switched on again, it starts from then.
                self._stop_asking()
                self._data.change("medicine", {**planned, "refill_told": None}, "confirmed_at IS NOT NULL")
                self._data.remove("to_do", "id LIKE 'refill-%' AND done_utc IS NULL")
                return []
            there = {m.id: m for m in self.confirmed()}
            for m in there.values():
                if not m.is_paused:
                    self._plan(m, now)
                self._data.change("medicine", planned, "id = ?", (m.id,))
        sent = []
        for dose in self.doses(now - medicines.FINISH_UNTIL):
            m = there.get(dose.medicine)
            n = medicines.reminder_due(dose, now) if m and not m.is_paused else None
            if n and (gone := self._remind(m, dose, n)):
                sent.append(gone)
        for m in self.confirmed():
            if not m.is_paused:
                self._say_running_out(m)
        self._digests()
        return sent

    def _remind(self, m: Medicine, dose: Dose, n: int) -> dict | None:
        with self._data.transaction():
            # Answered since it was read: no reminder.
            if not self._data.change("dose", {"reminders": n, "reminded_at": utc_text(self._server.clock())},
                                     f"{DOSE} AND answer IS NULL", (dose.medicine, dose.due_local)):
                return None
            body = ". ".join(p for p in (m.strength, m.how_many if m.unit or m.amount != 1 else "") if p)
            return self._circle.send_as_written(engine.Candidate("medicine", f"medicine:{dose.id}:{n}", f"Time for {m.name}",
                                                                 f"{body}." if body else "Tap Taken once you’ve had it."))

    def answer(self, dose_id: str, person: int, taken: bool) -> dict:
        """The owner says they took a dose, also one that is due soon, or takes that back. Answers `today`. ApiError(404) if there is
        no such dose."""
        medicine, due_local = medicines.dose_key(dose_id) or (0, "")
        now = self._now()
        with self._data.transaction():
            m = self.find(medicine)
            if taken and m and m.is_confirmed and not m.is_paused:
                for at in m.schedule.between(now, now + medicines.EARLY):
                    if medicines.local_key(at) == due_local:
                        self._add_dose(m, at)
            row = self._data.row("dose", "alert_id, answer", DOSE, (medicine, due_local))
            if row is None:
                raise ApiError(404, "no such dose")
            alert, was = row
            if (was == "taken") != taken:
                self.set_answer([(medicine, due_local)], "taken" if taken else None, person)
                if not taken and alert is not None and self._circle.alerts.has_ended(alert):
                    # Their tap had ended the alert: this dose can lead to a new one.
                    self._data.change("dose", {"alert_id": None}, DOSE, (medicine, due_local))
                self._data.remove("dose", f"{DOSE} AND due_utc > ? AND answer IS NULL",
                                  (medicine, due_local, utc_text(now)))
        if taken:
            self._circle.alerts.owner_answered()
        return self.today()

    def set_answer(self, doses: list[tuple[int, str]], answer: str | None, person: int) -> None:
        said = {"answer": answer, "answered_at": utc_text(self._server.clock()) if answer else None, "answered_by": person if answer else None}
        for key in doses:
            self._data.change("dose", said, DOSE, key)

    def today(self) -> dict:
        """What Home and "My medicines" show: the list, the doses waiting for an answer or answered lately, and what is next."""
        now = self._now()
        there = {m.id: m for m in self.confirmed()} if self.is_on else {}
        doses, asked = [], set()
        said = {(m, d): at for m, d, at in self._data.rows("dose", "medicine_id, due_local, answered_at", "answered_at > ?",
                                                           (utc_text(now - UNDO_FOR),))}
        for d in self.doses(now - medicines.ASKED_FOR):
            m = there.get(d.medicine)
            if m and (d.answer is None or d.answer == "taken" and (d.medicine, d.due_local) in said):
                doses.append(self._said(m, d.id, d.due, d.answer, True))
                asked.add((d.medicine, d.due_local))
        coming = []
        for m in there.values():
            at = None if m.is_paused else m.schedule.next(now)
            # The next one may have been taken early.
            while at and self._data.row("dose", "1", DOSE, (m.id, medicines.local_key(at))):
                at = m.schedule.next(at)
            if at:
                coming.append(self._said(m, Dose(m.id, medicines.local_key(at), at, 0, None, None).id, at, None, at <= now + medicines.EARLY))
        coming.sort(key=lambda c: c["due"])
        return {"medicines": [{"id": m.id, "name": m.full_name, "how_many": m.how_many, "when": m.when, "paused": m.is_paused,
                               "lasts": None if m.days_left is None else medicines.lasts(m.days_left)} for m in there.values()],
                "doses": doses, "next": [c for c in coming if c["due"] == coming[0]["due"]]}

    def _said(self, m: Medicine, dose_id: str, due: datetime, answer: str | None, can_answer: bool) -> dict:
        return {"id": dose_id, "name": m.name, "strength": m.strength, "how_many": m.how_many, "answer": answer, "can_answer": can_answer,
                "due": due.astimezone(ZoneInfo(self._data.time_zone)).isoformat()}

    def settled(self, since: datetime, until: datetime) -> tuple[int, list[Dose]]:
        """How many doses due then were answered or missed, and those not taken."""
        now = self._now()
        doses = [d for d in self.doses(since) if d.due <= until and (d.answer or medicines.is_missed(d, now))]
        return len(doses), [d for d in doses if d.answer != "taken"]

    # Running out ------------------------------------------------------------------------

    def _say_running_out(self, m: Medicine) -> None:
        """Tells the owner, by a to-do that also asks for a recount, and every caregiver, on their page."""
        if m.days_left is None or (n := medicines.notice_due(int(m.days_left), m.refill_days, m.refill_told)) is None:
            return
        left = "may have run out" if m.left < m.amount else f"runs out in {medicines.lasts(m.days_left)}"
        with self._data.transaction():
            first = m.refill_told is None
            self._refill_answered(m.id)
            self._data.change("medicine", {"refill_told": n}, "id = ?", (m.id,))
            self._data.add("to_do", "REPLACE", id=f"refill-{m.id}-{n}-{int(datetime.fromisoformat(m.counted_at).timestamp())}",
                           title=f"{m.name} {left}", due_utc=utc_text(self._server.clock()),
                           body=("Count what’s left, in case the number is off, and buy more in time." if first else
                                 "Time to buy more. If you have more left than that, count it."))
            for c in self._circle.caregivers():
                whose = self._store.owner_name(self._data.circle_id, c.person_id)
                self._store.tell(self._data.circle_id, c.person_id, f"{whose}’s {m.full_name} {left}.", self._server.clock(), "refill",
                                 f"refill:{m.id}:{n}:{m.counted_at}")

    def _refill_answered(self, medicine_id: int) -> None:
        """What was said about running out is out of date."""
        self._data.remove("to_do", "id LIKE ? AND done_utc IS NULL", (f"refill-{medicine_id}-%",))
        self._data.remove("notification", "kind = 'refill' AND key LIKE ?", (f"refill:{medicine_id}:%",))

    # Digests ----------------------------------------------------------------------------

    def _digests(self) -> None:
        """Each caregiver's digest, once it is due, on their page until they tap OK or the next one comes."""
        for c in self._circle.caregivers():
            prefers = self._store.preferences(c.person_id)
            now = self._server.clock().astimezone(ZoneInfo(prefers.time_zone))
            last = self._store.digest_at(self._data.circle_id, c.person_id)
            if last is None:
                self._store.set_digest_at(self._data.circle_id, c.person_id, now)
                continue
            if now.hour < DIGEST_HOUR or (now.date() - last.astimezone(now.tzinfo).date()).days < CADENCES[prefers.digest_cadence]:
                continue
            until = now - SETTLED
            with self._data.transaction():
                total, not_taken = self.settled(last, until)
                self._store.set_digest_at(self._data.circle_id, c.person_id, until)
                self._data.remove("notification", "kind = 'digest' AND recipient_id = ?", (c.person_id,))
                if total:
                    self._store.tell(self._data.circle_id, c.person_id, self._digest(c.person_id, last, total, not_taken), now, "digest")

    def _digest(self, reader: int, since: datetime, total: int, not_taken: list[Dose]) -> str:
        now = self._now()
        day = medicines.DAYS[since.astimezone(now.tzinfo).weekday()]
        lately = f"since {day}" if (now - since).days < 6 else "in the last week"
        lines = [f"{self._store.owner_name(self._data.circle_id, reader)}’s medicines {lately}: {total - len(not_taken)} of {total} taken."]
        return " ".join(lines + [f"{line}." for line in medicines.not_taken_said(not_taken, self.names())])


def _is_time(text: str) -> bool:
    """Whether a time is HH:MM."""
    try:
        return len(text) == 5 and bool(datetime.strptime(text, "%H:%M"))
    except ValueError:
        return False
