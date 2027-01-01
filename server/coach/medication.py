"""One circle's medicines (#56): the list, each dose with its reminders and answer, and how many are left. The rules are in
`coach/medicines.py`, what caregivers are alerted about in `coach/alerts.py`.

The owner's phone reminds by itself (#133), so that it also does without a connection: `sync` gives it the schedule, how each
dose's reminder gets harder to ignore, and what to say, and takes the answers it holds. The server decides what was missed.

A medicine is a draft until a person has checked every line of it (`confirm`): a photo read by the model can't remind anyone of
anything. After that only its times can change, in two steps (`new_times`, `change_times`); a new dose is a new medicine, checked again."""
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from coach import consent, engine, medicines
from coach.changes import clock, listed
from coach.errors import ApiError
from coach.medicines import LOCK_SCREEN, SOUND, SPOKEN_ALARM, SURFACES, Dose, Ladder, Schedule
from coach.model import ModelError
from coach.schema import CADENCES, utc_text

COLUMNS = ("id, name, strength, directions, amount, unit, weekdays, confirmed_at, planned_until, planned_local, dont_skip, paused_at, count_left,"
           " counted_at, refill_days, refill_told, quiet_sound")
# The most medicines a circle can have, times a day one can have, and characters its texts can have.
MOST, TIMES_MOST, NAME_MAX, DIRECTIONS_MAX = 40, 6, 80, 300
AMOUNT_MAX, COUNT_MAX = 1000, 100_000
# How far back missed doses are looked for: far enough for two in a row of a weekly medicine.
LOOK_BACK = timedelta(days=30)
# The hour a digest is ready, on the caregiver's clock.
DIGEST_HOUR = 8
# Doses due this long before the phone was last in touch are settled: answered, or missed, also with the longest waits.
SETTLED = timedelta(hours=3)
UNDO_FOR = timedelta(hours=1)
# What can be chosen for how reminders reach the owner, in minutes (`Ladder`).
MINUTES = {"sound_after": (0, 5, 10, 20, 30, 60), "speak_after": (5, 10, 20, 30),
           **dict.fromkeys(("wait_spoken", "wait_sound", "wait_quiet"), (5, 10, 20, 30, 60))}
# What else can be chosen about them, yes or no: whether the home and lock screens name the medicine, and whether the alarm fills the screen.
SHOWN = ("show_name", "full_screen")
# After the model gave nothing that can be spoken, how long until it is asked again. The fixed sentence does until then.
WRITE_AGAIN = timedelta(hours=6)
SENTENCES = 3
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
    quiet_sound: bool | None  # whether it may make a sound in the owner's quiet hours; None if nobody was asked, which is a no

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


@dataclass(frozen=True)
class NewTimes:
    """What a change of times would do now, for someone to check. `first_days`: the days to choose the first dose's from, if they must.
    and `first_day` the one chosen, if any yet. `said`: when the new times start, if there is nothing to choose. `days_left`: as
    `Medicine.days_left`."""
    schedule: Schedule
    first_days: tuple[str, ...]
    first_day: str | None
    said: str
    days_left: float | None


class Medication:
    def __init__(self, circle, server):
        """`circle`: its CircleCoach; `server`: the Coach."""
        self._circle, self._data, self._server, self._store = circle, circle.data, server, server.store
        # Goes up whenever the phone should ask again (`sync`): its open stream tells it.
        self.version = 0
        self._write_again = {}  # (medicine, part of the day) -> when to ask the model next

    def changed(self) -> None:
        with self._server.new:
            self.version += 1
            self._server.new.notify_all()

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
            for medicine, *at in self._data.rows("dose_time", "medicine_id, time, starts_on, ends_on", then="ORDER BY time"):
                times.setdefault(medicine, []).append(at)
            return [self._medicine(row, tuple(times.get(row[0], ())), now, back_on) for row in self._data.rows(
                "medicine", COLUMNS, "removed_at IS NULL", then="ORDER BY name COLLATE NOCASE, id")]

    def confirmed(self) -> list[Medicine]:
        return [m for m in self.all() if m.is_confirmed]

    def find(self, medicine_id: int) -> Medicine | None:
        return next((m for m in self.all() if m.id == medicine_id), None)

    def _medicine(self, row, times: tuple[list, ...], now: datetime, back_on: str) -> Medicine:
        (i, name, strength, directions, amount, unit, weekdays, confirmed, planned, planned_local, dont_skip, paused, count, counted,
         refill_days, told, quiet_sound) = row
        # An old time is needed for as long as its last dose can be asked about.
        lately = f"{now - timedelta(days=1):%Y-%m-%d}"
        schedule = Schedule(tuple(t for t, _, end in times if not end), weekdays, tuple((t, start) for t, start, end in times if start and not end),
                            tuple((t, end) for t, _, end in times if end and end >= lately))
        left = None if count is None else self._left(i, count, counted)
        ends = schedule.after(int(left / amount + 1e-9), now) if left is not None else None
        return Medicine(i, name, strength, directions, amount, unit, schedule, confirmed is not None, bool(dont_skip),
                        paused is not None, left, (ends - now) / timedelta(days=1) if ends else None, counted, refill_days, told,
                        datetime.fromisoformat(planned) if planned else None, planned_local, counted is not None and counted < back_on,
                        None if quiet_sound is None else bool(quiet_sound))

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
        if len(times) > TIMES_MOST or not all(medicines.is_time(t) for t in times):
            raise ApiError(400, f"Give at most {TIMES_MOST} times, such as 08:00")
        if not set(weekdays) <= set(medicines.EVERY_DAY):
            raise ApiError(400, "Pick days of the week")
        return {"name": name, "strength": strength, "directions": directions, "amount": amount, "unit": unit, "times": times,
                "weekdays": "".join(sorted(set(weekdays)))}

    def confirm(self, medicine_id: int, person: int, seen: tuple, quiet_sound: bool | None = None) -> None:
        """Someone has checked every line, as they were `seen` (`Medicine.lines`): reminders start with the next dose. `quiet_sound`: whether
        it may make a sound in the owner's quiet hours, None if they weren't asked.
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
                                           "quiet_sound": None if quiet_sound is None else int(quiet_sound),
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

    def set_quiet_sound(self, medicine_id: int, on: bool, person: int) -> None:
        with self._data.transaction():
            there = self._confirmed(medicine_id)
            if there.quiet_sound != on:
                self._data.change("medicine", {"quiet_sound": int(on)}, "id = ?", (medicine_id,))
                self._record(person, there, "quiet_on" if on else "quiet_off")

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

    def new_times(self, m: Medicine, times: list[str], weekdays: str, first_day: str | None = None) -> NewTimes:
        """What changing to these would do now; nothing changes yet. ApiError(400) for what can't be right, 409 if they are as now."""
        good = self._checked(m.name, m.strength, m.amount, m.unit, times, weekdays)
        times, weekdays, now = tuple(good["times"]), good["weekdays"], self._now()
        if not times or not weekdays:
            raise ApiError(400, "Give at least one time and one day")
        if (times, weekdays) == (m.schedule.times, m.schedule.weekdays):
            raise ApiError(409, "These are the times it has now")
        today, had, taken, open_until = f"{now:%Y-%m-%d}", {}, set(), {}
        # Those that came due since the last minute aren't in `dose` yet.
        new = [] if m.is_paused else [(medicines.local_key(at), None, True) for at in m.schedule.between(m.planned_until, now)]
        for due_local, answer, is_asked in {d: (d, a, bool(asked)) for d, a, asked in [*new, *self._data.rows(
                "dose", "due_local, answer, reminded_at IS NOT NULL AND answer IS NULL AND missed_at IS NULL", "medicine_id = ? AND due_local >= ?",
                (m.id, f"{now - timedelta(days=1):%Y-%m-%d}"), "ORDER BY due_local")]}.values():
            day, at = due_local.split("T")
            had[day] = had.get(day, 0) + 1
            if answer == "taken":
                taken.add(due_local)
            if is_asked or due_local > medicines.local_key(now):
                open_until[at] = day
        first_days = ()
        if weekdays == m.schedule.weekdays:
            first_day = None
        else:
            days = (now.date() + timedelta(days=n) for n in range(29))
            first_days = tuple(f"{d}" for d in days if str(d.isoweekday()) in weekdays and not had.get(f"{d}")
                               and (f"{d}" > today or times[-1] > f"{now:%H:%M}"))[:3]
            if first_day is not None and first_day not in first_days:
                raise ApiError(400, "Choose the first day from the list")
        schedule = medicines.changed(m.schedule, times, weekdays, now, had, open_until, first_day or (first_days[0] if first_days else None))
        ends = schedule.after(int(m.left / m.amount + 1e-9), now) if m.left is not None else None
        said = "" if first_days else self._start_said(schedule, now, had.get(today, 0), {d for d in taken if d.startswith(today)}, taken)
        return NewTimes(schedule, first_days, first_day, said, (ends - now) / timedelta(days=1) if ends else None)

    @staticmethod
    def _start_said(schedule: Schedule, now: datetime, had: int, taken_today: set, taken: set) -> str:
        """When new times start, and what that means for today. `had`: how many doses today had."""
        coming = [at for at in schedule.between(now, now + timedelta(days=30)) if medicines.local_key(at) not in taken]
        old = [at for at in coming if f"{at:%H:%M}" in dict(schedule.ends)]
        first = next(at for at in coming if at not in old)
        first_day = [f"{at:%H:%M}" for at in coming if at not in old and at.date() == first.date()]
        start = f"the new times start {medicines.day_said(f'{first:%Y-%m-%d}', now.date())}, at {listed([clock(t) for t in first_day])}."
        doses = "doses" if had > 1 else "dose"
        if old:
            return f"Today’s dose stays at {listed([clock(f'{at:%H:%M}') for at in old])}. T{start[1:]}"
        if had and first.date() > now.date():
            been = ("were" if had > 1 else "was") + " taken" if len(taken_today) == had else "have been" if had > 1 else "has been"
            return f"Today’s {doses} {been}, so {start}"
        return f"T{start[1:]}"

    def change_times(self, medicine_id: int, person: int, seen: NewTimes, quiet_sound: bool | None = None) -> None:
        """Someone has checked the new times, as they were `seen`. Its count, answers and marks stay. A dose already due keeps its reminder.
        `quiet_sound`: whether it may make a sound in the owner's quiet hours, None if they weren't asked. ApiError(409) if what the change
        does is different by now."""
        with self._data.transaction():
            there, now = self._confirmed(medicine_id), self._now()
            schedule = seen.schedule
            if seen.first_days and not seen.first_day:
                raise ApiError(400, "Choose the first day. Nothing has changed yet")
            if self.new_times(there, list(schedule.times), schedule.weekdays, seen.first_day).schedule != schedule:
                raise ApiError(409, "This has changed since. Check it again")
            if not there.is_paused:
                self._plan(there, now)
            self._data.change("medicine", {"weekdays": schedule.weekdays, **self._planned(now)}, "id = ?", (medicine_id,))
            starts = dict(schedule.starts)
            self._data.remove("dose_time", "medicine_id = ?", (medicine_id,))
            for at in schedule.times:
                self._data.add("dose_time", medicine_id=medicine_id, time=at, starts_on=starts.get(at))
            for at, end in schedule.ends:
                self._data.add("dose_time", medicine_id=medicine_id, time=at, ends_on=end)
            a_week = lambda s: len(s.times) * len(s.weekdays)
            if a_week(schedule) != a_week(there.schedule):
                # It lasts longer or shorter, so what was said about running out is out of date.
                self._refill_answered(medicine_id)
                self._data.change("medicine", {"refill_told": None}, "id = ?", (medicine_id,))
            if quiet_sound is not None:
                if quiet_sound == bool(there.quiet_sound):
                    self._data.change("medicine", {"quiet_sound": int(quiet_sound)}, "id = ?", (medicine_id,))
                else:
                    self.set_quiet_sound(medicine_id, quiet_sound, person)
            self._record(person, there, "times", schedule.text, there.when)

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

    def _record(self, person: int, there: Medicine, did: str, value: str = "", was: str = "") -> None:
        """In the record of settings changes, which everyone in the circle sees."""
        self._circle.record(person, "medicine", None, {"name": there.full_name, "did": did, "value": value, **({"was": was} if was else {})})
        self.changed()

    # How reminders reach the owner --------------------------------------------------------

    def reminders(self) -> dict:
        """The setting: the fields of `Ladder`, and SHOWN."""
        defaults = {**asdict(Ladder()), **dict.fromkeys(SHOWN, True)}
        row = self._data.row("medicine_reminders", ", ".join(defaults))
        return {k: bool(v) if k in SHOWN else v for k, v in zip(defaults, row)} if row else defaults

    def set_reminders(self, payload: dict) -> None:
        """Changes those given. ApiError(400) for one that can't be chosen."""
        chosen = {**self.reminders(), **payload}
        if (chosen.keys() != self.reminders().keys() or chosen["highest"] not in SURFACES
                or not all(isinstance(chosen[field], bool) for field in SHOWN)
                or any(isinstance(chosen[field], bool) or chosen[field] not in choices for field, choices in MINUTES.items())):
            raise ApiError(400, "That can’t be chosen")
        self._data.add("medicine_reminders", "REPLACE", **{k: int(v) if k in SHOWN else v for k, v in chosen.items()})

    def ladder(self) -> Ladder:
        """The owner's. Nothing speaks to someone who chose text only."""
        ladder = Ladder(**{k: v for k, v in self.reminders().items() if k not in SHOWN})
        return ladder if self._circle.speaks else ladder.up_to(SOUND)

    def _ladder_of(self, m: Medicine, hhmm: str, ladder: Ladder) -> Ladder:
        """That of the dose at this time of day: in quiet hours it makes a sound only if someone accepted that."""
        return ladder if m.quiet_sound or not self.quiet_among([hhmm]) else ladder.up_to(LOCK_SCREEN)

    def in_quiet_hours(self) -> list[tuple[Medicine, list[str]]]:
        """The medicines reminded of that have times in the owner's quiet hours, with those times."""
        return [(m, times) for m in (self.confirmed() if self.is_on else ()) if (times := self.quiet_times(m))]

    def quiet_times(self, m: Medicine) -> list[str]:
        """Which of its times are in the owner's quiet hours."""
        return self.quiet_among(m.schedule.times)

    def quiet_among(self, times) -> list[str]:
        prefers = self._store.preferences(self._data.owner_id)
        return [t for t in times if prefers.is_quiet_at(time.fromisoformat(t))]

    # What the phone needs -----------------------------------------------------------------

    def sync(self, person: int, answers: list[tuple[str, bool, datetime, int | None]], reached: list[tuple[str, int]]) -> dict:
        """The owner's phone hands over the `answers` it holds, (dose id, taken, when, at which step), and how far the reminders of
        the others got, (dose id, step); then gets all it needs to remind by itself. An answer about a dose that isn't there any more is
        let go. From here on the server knows the phone had its chance to answer what was due by now."""
        now = self._now()
        with self._data.transaction():
            if self.is_on:
                self._plan_all(now)
                there = {m.id for m in self.confirmed() if not m.is_paused}
                for dose_id, step in reached:
                    medicine, due_local = medicines.dose_key(dose_id) or (0, "")
                    if medicine in there:
                        self._data.change("dose", {"step": step}, f"{DOSE} AND answer IS NULL AND COALESCE(step, 0) < ?",
                                          (medicine, due_local, step))
                        # The phone asked, though the server was down then.
                        self._data.change("dose", {"reminded_at": utc_text(now)}, f"{DOSE} AND answer IS NULL AND reminded_at IS NULL",
                                          (medicine, due_local))
                for dose_id, taken, at, step in answers:
                    try:
                        self._answer(dose_id, person, taken, at, step)
                    except ApiError:
                        pass
            self._store.doses_synced(self._data.owner_id, now)
            return self._for_phone(now)

    def _for_phone(self, now: datetime) -> dict:
        """The schedule of every medicine reminded of, with each time's steps and sentences; and the doses that are known by
        now (due up to `after`, or answered early). The phone works out the later ones itself, on the clock where it is."""
        there = [m for m in self.confirmed() if not m.is_paused] if self.is_on else []
        ladder, ids = self.ladder(), {m.id for m in there}
        # A time that was changed to or from has the first or the last day it is for.
        days = lambda s: [(t, {"from": dict(s.starts)[t]} if t in dict(s.starts) else {}) for t in s.times] + [(t, {"until": end}) for t, end in s.ends]
        times = lambda m: [{"time": t, **bounds, "steps": of.steps, "missed_after": of.missed_after, "say": self._sentences(m, t)}
                           for t, bounds in days(m.schedule) for of in [self._ladder_of(m, t, ladder)]]
        name = self._circle.home(self._data.owner_id)["name"]
        said = dict(((m, d), at) for m, d, at in self._data.rows("dose", "medicine_id, due_local, answered_at", "answered_at IS NOT NULL"
                                                                 " AND due_utc > ?", (utc_text(now - medicines.ASKED_FOR),)))
        shown = self.reminders()
        return {"name": name, "show_name": shown["show_name"], "full_screen": shown["full_screen"] and ladder.highest == SPOKEN_ALARM,
                "after": utc_text(min((m.planned_until for m in there), default=now)),
                "medicines": [{"id": m.id, "name": m.name, "strength": m.strength, "how_many": m.how_many,
                               "weekdays": m.schedule.weekdays, "times": times(m)} for m in there],
                "doses": [{"id": d.id, "due": utc_text(d.due), "answer": d.answer, "answered_at": said.get((d.medicine, d.due_local)),
                           "asked": d.is_asked} for d in self.doses(now - medicines.ASKED_FOR) if d.medicine in ids]}

    def _sentences(self, m: Medicine, hhmm: str) -> list[str]:
        written = self._data.rows("spoken_sentence", "sentence", "medicine_id = ? AND part_of_day = ?",
                                  (m.id, medicines.part_of_day(hhmm)), "ORDER BY sentence") if self._data.consent(consent.AI_PHOTOS) else []
        return [s for (s,) in written] or [medicines.fixed_sentence(m.name, m.amount, m.unit, hhmm)]

    def write_sentences(self) -> None:
        """Asks the model for what to say about one medicine at one part of the day, if any that will be spoken about has nothing yet.
        It is told the name, how many and the part of the day, and only with the owner's yes. What fails the check is left out."""
        now, ladder = self._server.clock(), self.ladder()
        if not self.is_on or ladder.highest != SPOKEN_ALARM:
            return
        has = set(self._data.rows("spoken_sentence", "DISTINCT medicine_id, part_of_day"))
        m, at = next(((m, t) for m in self.confirmed() if not m.is_paused for t in m.schedule.times
                      if (key := (m.id, medicines.part_of_day(t))) not in has and self._write_again.get(key, now) <= now
                      and self._ladder_of(m, t, ladder).highest == SPOKEN_ALARM), (None, None))
        if m is None:
            return
        part = medicines.part_of_day(at)
        try:
            model = self._circle.model_if_agreed()
            if model is None:
                return
            self._write_again[m.id, part] = now + WRITE_AGAIN
            written = model.write_reminders(m.name, medicines.spoken_amount(m.amount, m.unit), part)
        except ApiError:
            return
        except ModelError as e:
            print(f"spoken reminder: the model failed: {e}", flush=True)
            return
        good = [s for s in dict.fromkeys(" ".join(w.split()) for w in written) if medicines.usable(s, m.name, m.amount, m.unit, at)][:SENTENCES]
        print(f"spoken reminder: {len(good)} of {len(written)} sentences passed the check", flush=True)
        for sentence in good:
            self._data.add("spoken_sentence", "IGNORE", medicine_id=m.id, part_of_day=part, sentence=sentence)
        if good:
            self.changed()

    # Doses ------------------------------------------------------------------------------

    def doses(self, since: datetime) -> list[Dose]:
        """Those due since then, oldest first."""
        return self._doses("due_utc > ?", utc_text(since))

    def _asked(self) -> list[Dose]:
        """Those whose answer is still waited for."""
        return self._doses("reminded_at IS NOT NULL AND answer IS NULL AND missed_at IS NULL")

    def _doses(self, where: str, *args) -> list[Dose]:
        when = lambda text: datetime.fromisoformat(text) if text else None
        return [Dose(i, local, when(due), n, when(at), answer, alert, when(missed))
                for i, local, due, n, at, answer, alert, missed in self._data.rows(
                    "dose", "medicine_id, due_local, due_utc, reminders, reminded_at, answer, alert_id, missed_at",
                    where, args, "ORDER BY due_utc, medicine_id")]

    def names(self) -> dict[int, str]:
        """Every medicine's full name, also a removed one's."""
        return {i: medicines.full_name(name, strength) for i, name, strength in self._data.rows("medicine", "id, name, strength")}

    def _plan(self, m: Medicine, now: datetime) -> None:
        """Adds the doses that have come due since the last time, also those whose time a flight east jumped over: they are listed and
        counted, but as late ones aren't reminded."""
        on_this_clock = datetime.fromisoformat(m.planned_local).replace(tzinfo=now.tzinfo)
        for at in m.schedule.between(min(m.planned_until, on_this_clock), now):
            self._add_dose(m, at, now if now < at + medicines.REMIND_UNTIL else None)

    def _plan_all(self, now: datetime) -> None:
        """Every medicine's, up to now."""
        for m in self.confirmed():
            if not m.is_paused:
                self._plan(m, now)
            self._data.change("medicine", self._planned(now), "id = ?", (m.id,))

    @staticmethod
    def _planned(now: datetime) -> dict:
        return {"planned_until": utc_text(now), "planned_local": medicines.local_key(now)}

    def _stop_asking(self, where: str = "", args: tuple = ()) -> None:
        """Doses still waiting for an answer aren't asked about any more, so they won't be missed."""
        self._data.change("dose", {"reminders": 0, "reminded_at": None}, "reminded_at IS NOT NULL AND answer IS NULL AND missed_at IS NULL"
                          + (f" AND {where}" if where else ""), args)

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

    def _add_dose(self, m: Medicine, at: datetime, asked: datetime | None) -> None:
        """`asked`: since when someone is asked about it, None if nobody is."""
        self._data.add("dose", "IGNORE", medicine_id=m.id, due_local=medicines.local_key(at), due_utc=utc_text(at), amount=m.amount,
                       reminded_at=utc_text(asked) if asked else None)

    def tick(self) -> list[dict]:
        """Every minute: plans the doses that came due, decides which were missed, and says what is running out. Reminds only for an
        app that doesn't by itself. Answers the notifications sent."""
        now = self._now()
        with self._data.transaction():
            if not self.is_on:
                # Switched on again, it starts from then.
                self._stop_asking()
                self._data.change("medicine", {**self._planned(now), "refill_told": None}, "confirmed_at IS NOT NULL")
                self._data.remove("to_do", "id LIKE 'refill-%' AND done_utc IS NULL")
                return []
            self._plan_all(now)
            there = {m.id: m for m in self.confirmed() if not m.is_paused}
            asked = [d for d in self._asked() if d.medicine in there]
            synced = self._store.doses_synced_at(self._data.owner_id)
            self._find_missed(asked, there, synced, now)
        sent = []
        for dose in asked if synced is None else ():
            n = medicines.plain_reminder_due(dose, now)
            if n and (gone := self._remind(there[dose.medicine], dose, n)):
                sent.append(gone)
        for m in self.confirmed():
            if not m.is_paused:
                self._say_running_out(m)
        self._digests()
        return sent

    def _find_missed(self, asked: list[Dose], there: dict[int, Medicine], synced: datetime | None, now: datetime) -> None:
        """Marks as missed the doses that have had their time, once the phone was in touch after it (at `synced`), however long that takes:
        until then it may hold an answer, and an alert about it would often be a false one (#179). That it is offline is an alert of its own
        (`coach/alerts.py`)."""
        ladder, heard = self.ladder(), self._circle.heard_at()
        overdue_at = dict(((m, d), at) for m, d, at in self._data.rows("dose", "medicine_id, due_local, overdue_at", "overdue_at IS NOT NULL"
                                                                       " AND missed_at IS NULL"))
        for d in asked:
            ends = d.overdue(self._ladder_of(there[d.medicine], d.due_local[11:], ladder))
            if now < ends:
                continue
            key = d.medicine, d.due_local
            # From when the server found it, which may have been down itself.
            found = datetime.fromisoformat(overdue_at.get(key) or utc_text(now))
            if synced is None:
                # The server was down for some of its own reminders: there is time to answer the ones that went.
                done = ((d.plain == len(medicines.REMIND_AFTER) or now >= found + medicines.REMIND_AFTER[-1])
                        and (heard is None or heard >= ends))
            else:
                done = synced >= ends
            if done:
                self._data.change("dose", {"missed_at": utc_text(now)}, DOSE, key)
            elif key not in overdue_at:
                self._data.change("dose", {"overdue_at": utc_text(now)}, DOSE, key)

    def silent_since(self) -> datetime | None:
        """Since when the owner's phone, which reminds by itself, hasn't been in touch, if that is long; else None."""
        synced = self._store.doses_synced_at(self._data.owner_id)
        return synced if synced and self._server.clock() - synced >= medicines.PHONE_SILENT else None

    def _remind(self, m: Medicine, dose: Dose, n: int) -> dict | None:
        with self._data.transaction():
            # Answered since it was read: no reminder.
            if not self._data.change("dose", {"reminders": n}, f"{DOSE} AND answer IS NULL", (dose.medicine, dose.due_local)):
                return None
            body = ". ".join(p for p in (m.strength, m.how_many if m.unit or m.amount != 1 else "") if p)
            return self._circle.send_as_written(engine.Candidate("medicine", f"medicine:{dose.id}:{n}", f"Time for {m.name}",
                                                                 f"{body}." if body else "Tap Taken once you’ve had it."))

    def answer(self, dose_id: str, person: int, taken: bool) -> dict:
        """`_answer` right now, from an app that doesn't hold answers itself. Answers `today`."""
        self._answer(dose_id, person, taken, self._now(), None)
        return self.today()

    def _answer(self, dose_id: str, person: int, taken: bool, at: datetime, step: int | None) -> None:
        """The owner says they took a dose, also one that is due soon, or takes that back. `at`: when they did, and `step` how far its
        reminder had got. ApiError(404) if there is no such dose."""
        medicine, due_local = medicines.dose_key(dose_id) or (0, "")
        now = self._now()
        with self._data.transaction():
            m = self.find(medicine)
            if taken and m and m.is_confirmed and not m.is_paused:
                for due in m.schedule.between(now, now + medicines.EARLY):
                    if medicines.local_key(due) == due_local:
                        self._add_dose(m, due, None)
            row = self._data.row("dose", "alert_id, answer, answered_at", DOSE, (medicine, due_local))
            if row is None:
                raise ApiError(404, "no such dose")
            alert, was, was_at = row
            if not taken and was_at and utc_text(at) < was_at:
                # It comes late, and someone has found out since that it was taken.
                return
            if (was == "taken") != taken:
                self.set_answer([(medicine, due_local)], "taken" if taken else None, person, min(at, now))
                if taken:
                    if step is not None:
                        self._data.change("dose", {"step": step}, DOSE, (medicine, due_local))
                else:
                    # Asked again from now: there is time before it counts as missed.
                    self._data.change("dose", {"reminded_at": utc_text(now), "overdue_at": None, "missed_at": None}, DOSE, (medicine, due_local))
                if not taken and alert is not None and self._circle.alerts.has_ended(alert):
                    # Their tap had ended the alert: this dose can lead to a new one.
                    self._data.change("dose", {"alert_id": None}, DOSE, (medicine, due_local))
                self._data.remove("dose", f"{DOSE} AND due_utc > ? AND answer IS NULL",
                                  (medicine, due_local, utc_text(now)))
        if taken:
            self._circle.alerts.owner_answered()

    def set_answer(self, doses: list[tuple[int, str]], answer: str | None, person: int, at: datetime | None = None) -> None:
        """`at`: when they said so, by default now."""
        said = {"answer": answer, "answered_at": utc_text(at or self._server.clock()) if answer else None, "answered_by": person if answer else None}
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

    def settled(self, since: datetime, until: datetime) -> tuple[list[Dose], list[Dose]]:
        """The doses due then that were answered or missed, and those of them not taken."""
        doses = [d for d in self.doses(since) if d.due <= until and (d.answer or medicines.is_missed(d))]
        return doses, [d for d in doses if d.answer != "taken"]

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
        synced = self._store.doses_synced_at(self._data.owner_id)
        for c in self._circle.caregivers():
            prefers = self._store.preferences(c.person_id)
            now = self._server.clock().astimezone(ZoneInfo(prefers.time_zone))
            last = self._store.digest_at(self._data.circle_id, c.person_id)
            if last is None:
                self._store.set_digest_at(self._data.circle_id, c.person_id, now)
                continue
            if now.hour < DIGEST_HOUR or (now.date() - last.astimezone(now.tzinfo).date()).days < CADENCES[prefers.digest_cadence]:
                continue
            if self.silent_since():
                continue  # it waits for the phone, which may hold answers
            until = min(now, synced or now) - SETTLED
            with self._data.transaction():
                doses, not_taken = self.settled(last, until)
                self._store.set_digest_at(self._data.circle_id, c.person_id, until)
                self._data.remove("notification", "kind = 'digest' AND recipient_id = ?", (c.person_id,))
                if doses:
                    self._store.tell(self._data.circle_id, c.person_id, self._digest(c.person_id, doses, not_taken), now, "digest")

    def _digest(self, reader: int, doses: list[Dose], not_taken: list[Dose]) -> str:
        """Its days are named when it is read (`medicines.with_days`). A watch or band that isn't sending joins it, but is no reason for one."""
        days = sorted({d.due_local[:10] for d in doses})
        first, last = medicines.stored_day(days[0]), medicines.stored_day(days[-1])
        whose = self._store.owner_name(self._data.circle_id, reader)
        lines = [f"{whose}’s medicines{f' {last}' if first == last else f', {first} to {last}'}:"
                 f" {len(doses) - len(not_taken)} of {len(doses)} taken."]
        silent = self._circle.silent_device.line(whose)
        return " ".join(lines + [f"{line}." for line in medicines.not_taken_said(not_taken, self.names())]
                        + ([f"{silent[0]}. {silent[1]}"] if silent else []))
