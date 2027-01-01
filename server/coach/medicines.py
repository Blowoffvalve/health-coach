"""The rules for medicines (#56), without the database: when doses are due, how their reminders get harder to ignore (the ladder, #133)
and what the phone says out loud, when one is missed, which missed doses caregivers hear about, and how long the medicine lasts. `coach/medication.py` applies them to a circle.

The coach only reminds of what someone entered and checked. Nothing here suggests a dose, a time or a change."""
import math
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone

from coach.changes import clock, listed

# The ladder's steps, as `dose.step` keeps them.
HOME_SCREEN_STEP, LOCK_SCREEN_STEP, SOUND_STEP, SPOKEN_STEP = STEPS = 1, 2, 3, 4
# How far reminders go: only shown, on the home and lock screens; with a sound too; or spoken out loud in the end.
LOCK_SCREEN, SOUND, SPOKEN_ALARM = SURFACES = "lock_screen", "sound", "spoken_alarm"
# In minutes: when the lock screen shows a dose, and how long after the phone first spoke it does so again.
LOCK_SCREEN_AFTER, SPEAK_AGAIN = 10, (10, 30)

# An app from before it reminded by itself is sent plain reminders: when a dose is due and this long after, until someone answers.
REMIND_AFTER = (timedelta(0), timedelta(minutes=10), timedelta(minutes=30))
# A dose nobody could be asked about in time (the server was down) isn't asked about late: "take it now" may be wrong by then.
REMIND_UNTIL = timedelta(hours=1)
# After so long without the phone, pages say so: it may hold an answer it can't send.
PHONE_SILENT = timedelta(hours=2)
# How long before it is due a dose can be answered, and how long after it is still asked about on Home.
EARLY = timedelta(hours=4)
ASKED_FOR = timedelta(hours=12)

# Caregivers are alerted after this many missed in a row of one medicine, or of any within a week; or after one marked "don't skip".
IN_A_ROW, IN_A_WEEK, WEEK = 2, 3, timedelta(days=7)
# Marking one "don't skip" is about its doses from now on, not one that was found missed longer ago than this. It counts from then and not from
# when the dose was due, as that can be days before: the server waits for the phone.
LATELY = timedelta(days=1)

# Notices before a medicine runs out: first as many days before as its `refill_days` says, then these.
LAST_NOTICES = (3, 1)

# What a dose is counted in: one of it, several. "" for anything else.
UNITS = {"tablet": "tablets", "capsule": "capsules", "ml": "ml", "puff": "puffs", "drop": "drops", "unit": "units", "patch": "patches",
         "": ""}
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
EVERY_DAY = "1234567"


@dataclass(frozen=True)
class Schedule:
    """`times`: local HH:MM, in order; `weekdays`: the days, 1 for Monday. After a change of times (`changed`), days as YYYY-MM-DD:
    `starts`, the first one of a time that doesn't count from the start, and `ends`, the last one of a time that isn't in `times` any more."""
    times: tuple[str, ...]
    weekdays: str = EVERY_DAY
    starts: tuple[tuple[str, str], ...] = ()
    ends: tuple[tuple[str, str], ...] = ()

    @property
    def text(self) -> str:
        return f"{days_text(self.weekdays)} at {listed([clock(t) for t in self.times])}"

    def between(self, after: datetime, until: datetime) -> list[datetime]:
        """The doses due after `after`, up to and including `until`, on the clock `until` is on."""
        day, last, due, starts = after.astimezone(until.tzinfo).date(), until.date(), [], dict(self.starts)
        while day <= last:
            if str(day.isoweekday()) in self.weekdays:
                times = [t for t in self.times if starts.get(t, "") <= day.isoformat()] + [t for t, end in self.ends if day.isoformat() <= end]
                due += [at for t in sorted(times) if after < (at := datetime.combine(day, time.fromisoformat(t), until.tzinfo)) <= until]
            day += timedelta(days=1)
        return due

    def next(self, now: datetime) -> datetime | None:
        """The first dose due after `now`, on its clock."""
        return self.after(0, now)

    def after(self, doses: int, now: datetime) -> datetime | None:
        """The first dose due once this many more have been."""
        a_week = len(self.times) * len(self.weekdays)
        if not a_week:
            return None
        # Until a change of times is over, one by one.
        days = [day for _, day in self.starts] + [f"{date.fromisoformat(end) + timedelta(days=1)}" for _, end in self.ends]
        if days and (settled := datetime.combine(date.fromisoformat(max(days)), time(), now.tzinfo) - timedelta(minutes=1)) > now:
            first = self.between(now, settled)
            return first[doses] if doses < len(first) else Schedule(self.times, self.weekdays).after(doses - len(first), settled)
        if self.starts or self.ends:
            return Schedule(self.times, self.weekdays).after(doses, now)
        weeks, rest = divmod(doses, a_week)
        return self.between(now, now + timedelta(days=8))[rest] + timedelta(weeks=weeks)


def changed(old: Schedule, times: tuple[str, ...], weekdays: str, now: datetime, had: dict[str, int], open_until: dict[str, str],
            first_day: str | None = None) -> Schedule:
    """`old` with other times. No day gets more doses than the new times have in one, and none that was still to come today is lost: if
    the new times are over for today, today keeps the old one.
    `had`: how many doses each day had already, due or taken early; `open_until`: old times whose dose still waits for an answer, or was
    taken early and can be undone, with its day. `first_day`: someone chose it, as they must when the days change."""
    today, tomorrow, clock_now = f"{now:%Y-%m-%d}", f"{now + timedelta(days=1):%Y-%m-%d}", f"{now:%H:%M}"
    starts, ends = {}, dict(open_until)
    end_of_today = datetime.combine(now.date(), time(23, 59), now.tzinfo)
    left = [t for at in old.between(now, end_of_today) if open_until.get(t := f"{at:%H:%M}") != today]
    waits = min((dict(old.starts).get(t, "") for t in old.times), default="")
    if first_day:
        starts = dict.fromkeys(times, first_day)
    elif waits > today and not left and not had.get(today):
        # An earlier change hasn't begun, on a day someone may have chosen.
        starts = dict.fromkeys(times, waits)
    else:
        for day, after in ((today, tomorrow), (tomorrow, f"{now + timedelta(days=2):%Y-%m-%d}")):
            room = max(0, len(times) - had.get(day, 0))
            coming = [t for t in times if day != today or t > clock_now]
            use = coming[-room:] if room else []
            need = min(len(left), room) if day == today else 0
            if len(coming) < need:
                use = []
                ends.update(dict.fromkeys(left[-need:], today))
            # Also those over for today, which a flight west would bring round again.
            starts.update({t: after for t in times if t not in use})
    for t in times:
        # The same time before and after: it just goes on.
        if t in ends and ends.pop(t) == today and starts.get(t) == tomorrow:
            del starts[t]
    return Schedule(times, weekdays, tuple(sorted(starts.items())), tuple(sorted(ends.items())))


def days_text(weekdays: str) -> str:
    return "Every day" if weekdays == EVERY_DAY else listed([DAYS[int(d) - 1] for d in weekdays])


def is_time(text: str) -> bool:
    """Whether a time is HH:MM."""
    try:
        return len(text) == 5 and bool(datetime.strptime(text, "%H:%M"))
    except ValueError:
        return False


def day_said(day: str, today: date) -> str:
    """"today", "tomorrow", "on Monday 4 January"."""
    at = date.fromisoformat(day)
    return {0: "today", 1: "tomorrow"}.get((at - today).days) or f"on {DAYS[at.weekday()]} {at.day} {at:%B}"


def day_name(day: date, today: date, on: bool = False, is_named: bool = False) -> str:
    """A day that has been: "today", "yesterday", "Monday", or "4 January" from a week back. `on`: as it follows a verb ("on Monday").
    `is_named`: also today and yesterday by their names, for someone for whom it is another day."""
    ago = (today - day).days
    return (None if is_named else {0: "today", 1: "yesterday"}.get(ago)) or ("on " if on else "") + (DAYS[day.weekday()] if 0 <= ago < 7 else f"{day.day} {day:%B}")


# A day in a text that is stored and read later: the page names it as it is then, or "yesterday" would be wrong a day on.
STORED_DAY = re.compile(r"\{(on )?(\d{4}-\d\d-\d\d)\}")


def stored_day(day: date | str, on: bool = False) -> str:
    return f"{{{'on ' if on else ''}{day}}}"


def with_days(text: str, today: date, is_named: bool = False) -> str:
    """A stored text as it reads on `today`. `is_named`: as in `day_name`."""
    return STORED_DAY.sub(lambda m: day_name(date.fromisoformat(m[2]), today, bool(m[1]), is_named), text)


@dataclass(frozen=True)
class Ladder:
    """How a dose's reminder gets harder to ignore until it is answered. In minutes: the sound comes `sound_after` it is due, and the
    phone speaks `speak_after` the sound. It is missed so long after the last of them: `wait_spoken`, or `wait_sound` if the sound was the last;
    `wait_quiet` is after it was due, for one that is only shown."""
    highest: str = SPOKEN_ALARM
    sound_after: int = 20
    speak_after: int = 10
    wait_spoken: int = 10
    wait_sound: int = 30
    wait_quiet: int = 60

    def up_to(self, highest: str) -> "Ladder":
        return replace(self, highest=min(self.highest, highest, key=SURFACES.index))

    @property
    def steps(self) -> tuple[tuple[int, int], ...]:
        """(step, minutes after it is due), in order. A sound that comes first takes the place of the silent lock screen."""
        steps = [(HOME_SCREEN_STEP, 0)]
        if self.highest == LOCK_SCREEN or self.sound_after > LOCK_SCREEN_AFTER:
            steps.append((LOCK_SCREEN_STEP, LOCK_SCREEN_AFTER))
        if self.highest != LOCK_SCREEN:
            steps.append((SOUND_STEP, self.sound_after))
        if self.highest == SPOKEN_ALARM:
            steps += [(SPOKEN_STEP, self.sound_after + self.speak_after + again) for again in (0, *SPEAK_AGAIN)]
        return tuple(steps)

    @property
    def wait(self) -> int:
        return {LOCK_SCREEN: self.wait_quiet, SOUND: self.wait_sound, SPOKEN_ALARM: self.wait_spoken}[self.highest]

    @property
    def missed_after(self) -> int:
        """Minutes after it was due."""
        return self.wait + (0 if self.highest == LOCK_SCREEN else self.steps[-1][1])


@dataclass(frozen=True)
class Dose:
    """One planned dose. `reminded_at`: since when someone is asked about it, None if nobody is. `plain`: how many reminders the server
    itself sent. `answer`: "taken", "not_taken", or None; `alert`: the alert that told caregivers about it."""
    medicine: int
    due_local: str
    due: datetime
    plain: int
    reminded_at: datetime | None
    answer: str | None
    alert: int | None = None
    missed_at: datetime | None = None

    @property
    def is_asked(self) -> bool:
        """Whether an answer is still waited for."""
        return self.reminded_at is not None and self.answer is None and self.missed_at is None

    def overdue(self, ladder: Ladder) -> datetime:
        """When it has had its time. One asked about late has as long as others have after the last step."""
        return max(self.due + timedelta(minutes=ladder.missed_after), self.reminded_at + timedelta(minutes=ladder.wait))

    @property
    def id(self) -> str:
        return f"{self.medicine}-{re.sub('[-:T]', '', self.due_local)}"


def dose_key(dose_id: str) -> tuple[int, str] | None:
    """(medicine, due_local) of a dose's id; None if it isn't one."""
    found = re.fullmatch(r"([0-9]{1,9})-([0-9]{4})([0-9]{2})([0-9]{2})([0-9]{2})([0-9]{2})", dose_id, re.ASCII)
    return (int(found[1]), "{}-{}-{}T{}:{}".format(*found.groups()[1:])) if found else None


def plain_reminder_due(dose: Dose, now: datetime) -> int | None:
    """How many plain reminders will have gone once the one that is due now has; None if none is due. One that is overtaken by the
    next is left out."""
    if not dose.is_asked or not dose.due <= now < dose.due + REMIND_UNTIL:
        return None
    reached = sum(dose.due + after <= now for after in REMIND_AFTER)
    return reached if reached > dose.plain else None


def is_missed(dose: Dose) -> bool:
    """Whether nobody said it was taken in time, or someone said it wasn't."""
    return dose.answer == "not_taken" or dose.answer is None and dose.missed_at is not None


def to_alert(doses: list[Dose], dont_skip: set[int], now: datetime) -> list[Dose]:
    """The missed doses to alert caregivers about now, oldest first; none if there are too few. Each counts towards one alert only.
    `dont_skip`: the medicines marked so."""
    doses = sorted(doses, key=lambda d: d.due)
    new = [d for d in doses if d.alert is None and is_missed(d)]
    told = {d.id for d in new if d.medicine in dont_skip and (d.missed_at or d.due) > now - LATELY}
    for medicine in {d.medicine for d in new}:
        row = []
        # Doses still waiting for an answer, or nobody was reminded of, don't come between two missed ones.
        for d in doses:
            if d.medicine != medicine or not (d.answer or is_missed(d)):
                continue
            row = [*row, d] if d in new else []
            if len(row) >= IN_A_ROW:
                told |= {x.id for x in row}
    week = [d for d in new if d.due > now - WEEK]
    if len(week) >= IN_A_WEEK:
        told |= {d.id for d in week}
    return [d for d in new if d.id in told]


def notice_due(days_left: float, first: int, told: int | None) -> int | None:
    """Which notice to give that a medicine runs out in `days_left`: the last one reached, as its number of days; None if it was
    `told` already or none is reached. `first`: how many days before the first goes."""
    reached = [n for n in (first, *(n for n in LAST_NOTICES if n < first)) if days_left <= n]
    return min(reached) if reached and (told is None or min(reached) < told) else None


def number(value: float) -> str:
    return f"{round(value, 2):g}"


def how_many(amount: float, unit: str) -> str:
    """"1 tablet", "2.5 ml"; only the number without a unit."""
    return f"{number(amount)} {unit if amount == 1 else UNITS.get(unit, unit)}".strip()


def units(unit: str) -> str:
    """What to ask for how many of: "tablets", or "medicine" without a unit, which reads "how much"."""
    return UNITS.get(unit) or "medicine"


def full_name(name: str, strength: str) -> str:
    return f"{name} {strength}".strip()


def lasts(days_left: float) -> str:
    """"about 7 days"."""
    days = math.floor(days_left + 1e-9)
    return "less than a day" if days < 1 else "about 1 day" if days == 1 else f"about {days} days"


def local_key(at: datetime) -> str:
    """A dose's time as `dose.due_local` has it."""
    return f"{at:%Y-%m-%dT%H:%M}"


def not_taken_said(doses: list[Dose], names: dict[int, str], today: date | None = None) -> list[str]:
    """Doses that weren't taken, in words: those nobody answered, then those someone said weren't. `today`: as in `doses_said`."""
    by = lambda answer: doses_said([(names[d.medicine], d.due_local) for d in doses if d.answer == answer], today)
    return [f"{what}: {'; '.join(lines)}" for what, lines in (("Not answered", by(None)), ("Not taken", by("not_taken"))) if lines]


def doses_said(doses: list[tuple[str, str]], today: date | None = None, is_named: bool = False) -> list[str]:
    """[(medicine, due_local)] as "Atorvastatin 20 mg, Tuesday at 8 pm and yesterday at 8 pm", a line per medicine. Without `today`, for a
    text that is stored: see `with_days`. `is_named`: as in `day_name`."""
    by_medicine = {}
    for name, due_local in doses:
        at = datetime.fromisoformat(due_local)
        by_medicine.setdefault(name, []).append(f"{day_name(at.date(), today, is_named=is_named) if today else stored_day(at.date())} at {clock(f'{at:%H:%M}')}")
    return [f"{name}, {listed(at)}" for name, at in by_medicine.items()]


# What the phone says out loud ----------------------------------------------------------

# Units as they are said, where that isn't as they are written; and those that name the thing itself ("your evening tablet").
SPOKEN_UNITS = {"ml": ("millilitre", "millilitres")}
THINGS = ("tablet", "capsule", "patch")
NUMBERS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
# Each part of the day, from its hour on.
PARTS = ((5, "morning"), (12, "afternoon"), (17, "evening"), (21, "night"))
# All a written sentence can say besides the medicine, how many, its unit and the part of the day. A list of what is allowed, as no
# list of what isn't would be complete: nothing here can describe a medicine, advise, or change anything.
SAYABLE = frozenset("a and are at due for good have hello here here’s hi is it it’s just moment now of please ready reminder take that’s the this"
                    " time to today today’s your you medicine’s medicine".split())


def part_of_day(hhmm: str) -> str:
    hour = int(hhmm[:2])
    return next((part for start, part in reversed(PARTS) if hour >= start), "night")


def spoken_amount(amount: float, unit: str) -> str:
    """"one tablet", "half a tablet", "7.5 millilitres"."""
    one, several = SPOKEN_UNITS.get(unit, (unit, UNITS.get(unit, unit)))
    if amount == 0.5 and unit:
        return f"half a {one}"
    whole = int(amount)
    if amount == whole and whole <= len(NUMBERS):
        said = NUMBERS[whole - 1]
    elif amount == whole + 0.5 and 1 <= whole <= len(NUMBERS):
        said = f"{NUMBERS[whole - 1]} and a half"
    else:
        said = number(amount)
    return f"{said} {one if amount == 1 else several}".strip()


def _amount_to_say(amount: float, unit: str) -> str:
    """"" where "one" would say nothing: one of no unit in particular."""
    return "" if amount == 1 and not unit else spoken_amount(amount, unit)


def _thing(amount: float, unit: str) -> str:
    return "medicine" if unit not in THINGS else unit if amount <= 1 else UNITS[unit]


def fixed_sentence(name: str, amount: float, unit: str, hhmm: str) -> str:
    what = ", ".join(p for p in (name, _amount_to_say(amount, unit)) if p)
    return f"It’s time for your {part_of_day(hhmm)} {_thing(amount, unit)}: {what}."


def usable(sentence: str, name: str, amount: float, unit: str, hhmm: str) -> bool:
    """Whether a sentence a model wrote may be spoken: the exact name and how many, once each, and otherwise only SAYABLE words."""
    rest = " ".join(sentence.split()).replace("'", "’")
    for part, flags in ((name.replace("'", "’"), 0), (_amount_to_say(amount, unit), re.IGNORECASE)):
        if part:
            rest, found = re.subn(rf"(?<!\w){re.escape(part)}(?!\w)", " ", rest, flags=flags)
            if found != 1:
                return False
    if len(sentence) > 200:
        return False
    also = {part_of_day(hhmm), _thing(amount, unit)}
    return all(word in SAYABLE | also for word in re.findall(r"[^\s.,:;!?–—-]+", rest.lower()))
