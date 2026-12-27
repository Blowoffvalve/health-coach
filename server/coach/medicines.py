"""The rules for medicines (#56), without the database: when doses are due and reminded, when one is missed, which missed doses
caregivers hear about, and how long the medicine lasts. `coach/medication.py` applies them to a circle.

The coach only reminds of what someone entered and checked. Nothing here suggests a dose, a time or a change."""
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from coach.changes import clock, listed

# A dose's reminders go when it is due and this long after, until someone answers. The spoken ladder is #55.
REMIND_AFTER = (timedelta(0), timedelta(minutes=10), timedelta(minutes=30))
# With no answer this long after the last of them, it is missed.
ANSWER_WITHIN = timedelta(minutes=30)
# A dose that couldn't be reminded in time (the server was down) isn't reminded late: "take it now" may be wrong by then.
REMIND_UNTIL = timedelta(hours=1)
# But once the first has gone, the last still goes this late: without it the dose can't be missed.
FINISH_UNTIL = timedelta(hours=2)
# How long before it is due a dose can be answered, and how long after it is still asked about on Home.
EARLY = timedelta(hours=4)
ASKED_FOR = timedelta(hours=12)

# Caregivers are alerted after this many missed in a row of one medicine, or of any within a week; or after one marked "don't skip".
IN_A_ROW, IN_A_WEEK, WEEK = 2, 3, timedelta(days=7)
# Marking one "don't skip" is about its doses from now on, not one missed longer ago than this.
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
    """`times`: local HH:MM, in order; `weekdays`: the days, 1 for Monday."""
    times: tuple[str, ...]
    weekdays: str = EVERY_DAY

    @property
    def text(self) -> str:
        days = "Every day" if self.weekdays == EVERY_DAY else listed([DAYS[int(d) - 1] for d in self.weekdays])
        return f"{days} at {listed([clock(t) for t in self.times])}"

    def between(self, after: datetime, until: datetime) -> list[datetime]:
        """The doses due after `after`, up to and including `until`, on the clock `until` is on."""
        day, last, due = after.astimezone(until.tzinfo).date(), until.date(), []
        while day <= last:
            if str(day.isoweekday()) in self.weekdays:
                due += [at for t in self.times if after < (at := datetime.combine(day, time.fromisoformat(t), until.tzinfo)) <= until]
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
        weeks, rest = divmod(doses, a_week)
        return self.between(now, now + timedelta(days=8))[rest] + timedelta(weeks=weeks)


@dataclass(frozen=True)
class Dose:
    """One planned dose. `answer`: "taken", "not_taken", or None; `alert`: the alert that told caregivers about it."""
    medicine: int
    due_local: str
    due: datetime
    reminders: int
    reminded_at: datetime | None
    answer: str | None
    alert: int | None = None

    @property
    def id(self) -> str:
        return f"{self.medicine}-{re.sub('[-:T]', '', self.due_local)}"


def dose_key(dose_id: str) -> tuple[int, str] | None:
    """(medicine, due_local) of a dose's id; None if it isn't one."""
    found = re.fullmatch(r"([0-9]{1,9})-([0-9]{4})([0-9]{2})([0-9]{2})([0-9]{2})([0-9]{2})", dose_id, re.ASCII)
    return (int(found[1]), "{}-{}-{}T{}:{}".format(*found.groups()[1:])) if found else None


def reminder_due(dose: Dose, now: datetime) -> int | None:
    """How many reminders will have gone once the one that is due now has; None if none is due. One that is overtaken by the next
    is left out."""
    if dose.answer or not dose.due <= now < dose.due + (FINISH_UNTIL if dose.reminders else REMIND_UNTIL):
        return None
    reached = sum(dose.due + after <= now for after in REMIND_AFTER)
    return reached if reached > dose.reminders else None


def is_missed(dose: Dose, now: datetime) -> bool:
    """Whether nobody said it was taken after its last reminder, or someone said it wasn't. One whose last reminder never went isn't."""
    if dose.answer:
        return dose.answer == "not_taken"
    return dose.reminders == len(REMIND_AFTER) and now >= dose.reminded_at + ANSWER_WITHIN


def to_alert(doses: list[Dose], dont_skip: set[int], now: datetime) -> list[Dose]:
    """The missed doses to alert caregivers about now, oldest first; none if there are too few. Each counts towards one alert only.
    `dont_skip`: the medicines marked so."""
    doses = sorted(doses, key=lambda d: d.due)
    new = [d for d in doses if d.alert is None and is_missed(d, now)]
    told = {d.id for d in new if d.medicine in dont_skip and d.due > now - LATELY}
    for medicine in {d.medicine for d in new}:
        row = []
        # Doses still waiting for an answer, or nobody was reminded of, don't come between two missed ones.
        for d in doses:
            if d.medicine != medicine or not (d.answer or is_missed(d, now)):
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


def not_taken_said(doses: list[Dose], names: dict[int, str]) -> list[str]:
    """Doses that weren't taken, in words: those nobody answered, then those someone said weren't."""
    by = lambda answer: doses_said([(names[d.medicine], d.due_local) for d in doses if d.answer == answer])
    return [f"{what}: {'; '.join(lines)}" for what, lines in (("Not answered", by(None)), ("Not taken", by("not_taken"))) if lines]


def doses_said(doses: list[tuple[str, str]]) -> list[str]:
    """[(medicine, due_local)] as "Atorvastatin 20 mg: Tuesday 8 pm and Wednesday 8 pm", a line per medicine."""
    by_medicine = {}
    for name, due_local in doses:
        at = datetime.fromisoformat(due_local)
        by_medicine.setdefault(name, []).append(f"{DAYS[at.weekday()]} {clock(f'{at:%H:%M}')}")
    return [f"{name}: {listed(at)}" for name, at in by_medicine.items()]
