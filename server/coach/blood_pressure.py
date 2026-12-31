"""The owner's blood pressure (#155): what their devices sent, what someone typed in, and the target they are compared with.

Screens say "systolic (the upper number)" and "diastolic (the lower number)". A target is only what the owner or a primary caregiver
confirmed; the guideline fills in the form, and nothing compares with it (ADR 0000). A very high reading is the exception: it shows what
to do, and is an alert to the caregivers who want it (`coach/alerts.py`)."""
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from coach.errors import ApiError
from coach.schema import utc_text

MODULE = "blood_pressure"
# How many days the chart has, today's last.
SHOWN = 7
# The numbers a reading typed in can have, in mmHg.
SYSTOLIC, DIASTOLIC = (40, 300), (20, 200)
# Above either, a reading is very high: what the American Heart Association tells patients to act on.
# https://www.heart.org/en/health-topics/high-blood-pressure/understanding-blood-pressure-readings
VERY_HIGH = (180, 120)
# A reading older than this says nothing about now: Samsung's can take up to a day to come.
RECENT = timedelta(hours=24)
# What a target is filled in from: American Heart Association and American College of Cardiology, 2025.
GUIDELINE = (130, 80)
# The targets someone can confirm.
TARGET_SYSTOLIC, TARGET_DIASTOLIC = (90, 180), (50, 110)
# The owner's to-do about a very high reading from a device: this, and when it was measured.
TO_DO = "high-pressure-"
WHAT_TO_DO = ("If you have chest or back pain, are short of breath, feel numb or weak, or have trouble seeing or speaking, call an ambulance"
              " now. If not, sit still for at least a minute and measure again. If it’s still this high, call your doctor as soon as you can.")


@dataclass(frozen=True)
class Reading:
    """`id`: only one that was typed in or said has it, and `by`: who did. `source`: the app a device's came from."""
    at: datetime
    systolic: int
    diastolic: int
    id: int | None = None
    by: int | None = None
    source: str | None = None
    is_spoken: bool = False

    @property
    def said(self) -> str:
        return f"{self.systolic}/{self.diastolic}"

    @property
    def is_very_high(self) -> bool:
        return self.systolic > VERY_HIGH[0] or self.diastolic > VERY_HIGH[1]


@dataclass(frozen=True)
class Target:
    systolic: int
    diastolic: int

    @property
    def said(self) -> str:
        return f"{self.systolic}/{self.diastolic}"

    def is_passed_by(self, systolic: float, diastolic: float) -> bool:
        """Whether a reading, or the average of some, is above this target."""
        return systolic > self.systolic or diastolic > self.diastolic


@dataclass(frozen=True)
class Day:
    """One day's average; None on a day without a reading."""
    day: date
    systolic: float | None = None
    diastolic: float | None = None


@dataclass(frozen=True)
class AboveTarget:
    """On how many of the `measured` days the average was above the target."""
    days: int
    measured: int


def compared(days: list[Day], target: Target | None) -> AboveTarget | None:
    """None without a target or a reading: then there is nothing to compare."""
    measured = [d for d in days if d.systolic is not None]
    if target is None or not measured:
        return None
    return AboveTarget(sum(target.is_passed_by(d.systolic, d.diastolic) for d in measured), len(measured))


def problem_with(systolic: int | None, diastolic: int | None) -> str | None:
    """Why two typed numbers can't be a reading, in words."""
    if systolic is None or diastolic is None:
        return "Type both numbers, in digits only."
    if systolic <= diastolic:
        return "The upper number has to be larger than the lower one."
    if not SYSTOLIC[0] <= systolic <= SYSTOLIC[1] or not DIASTOLIC[0] <= diastolic <= DIASTOLIC[1]:
        return "One of these can’t be a blood pressure. Check them on the cuff’s screen."
    return None


class BloodPressure:
    def __init__(self, circle, clock):
        """`circle`: its CircleCoach."""
        self._circle, self._data, self._clock = circle, circle.data, clock

    @property
    def is_on(self) -> bool:
        return MODULE in self._circle._modules_on()

    # Readings ---------------------------------------------------------------------------

    def readings(self, since: datetime | None = None, most: int | None = None) -> list[Reading]:
        """Newest first. `since`: only those measured from then on; `most`: how many."""
        start, then = utc_text(since) if since else "", f" DESC{f' LIMIT {most}' if most else ''}"
        with self._data.transaction():
            sent = self._data.rows("health_record", "start_utc, value, detail, source", "type = 'blood_pressure' AND start_utc >= ?", (start,),
                                   f"ORDER BY start_utc{then}")
            typed = self._data.rows("typed_blood_pressure", "measured_utc, systolic, diastolic, id, typed_by, is_spoken", "measured_utc >= ?", (start,),
                                    f"ORDER BY measured_utc{then}")
        found = [Reading(datetime.fromisoformat(at), round(upper), round(json.loads(detail)["diastolic"]), source=source) for at, upper, detail, source in sent]
        found += [Reading(datetime.fromisoformat(at), upper, lower, i, by, is_spoken=bool(spoken)) for at, upper, lower, i, by, spoken in typed]
        return sorted(found, key=lambda r: r.at, reverse=True)[:most]

    def find(self, reading: int) -> Reading | None:
        """One that was typed in or said."""
        row = self._data.row("typed_blood_pressure", "measured_utc, systolic, diastolic, id, typed_by, is_spoken", "id = ?", (reading,))
        return row and Reading(datetime.fromisoformat(row[0]), *row[1:5], is_spoken=bool(row[5]))

    def add(self, person: int, systolic: int | None, diastolic: int | None, measured: datetime, is_spoken: bool = False) -> Reading:
        """Stores a reading someone typed in, or said aloud, and checked. The same one twice, from a double tap, is stored once. ApiError(400), in words for
        the page, if it can't be right."""
        if problem := problem_with(systolic, diastolic):
            raise ApiError(400, problem)
        if measured > self._clock():
            raise ApiError(400, "That time hasn’t come yet.")
        with self._data.transaction():
            self._circle._still_agreed()
            [(last,)] = self._data.rows("typed_blood_pressure", "COALESCE(MAX(id), 0)")
            self._data.add("typed_blood_pressure", "IGNORE", id=last + 1, measured_utc=utc_text(measured),
                           measured_offset=int(measured.utcoffset().total_seconds()), systolic=systolic, diastolic=diastolic, typed_by=person,
                           typed_at=utc_text(self._clock()), is_spoken=int(is_spoken))
        self._circle.alerts.look_at_pressure()
        self._circle.measuring.look()
        return Reading(measured, systolic, diastolic, by=person, is_spoken=is_spoken)

    def remove(self, reading: int) -> None:
        """Takes away one that was typed in or said, for good, and the alert about it."""
        self._data.remove("typed_blood_pressure", "id = ?", (reading,))
        self._circle.alerts.look_at_pressure()
        self._circle.measuring.look()

    def very_high(self) -> Reading | None:
        """The newest reading that is very high and recent, whatever came after it."""
        now = self._clock()
        return next((r for r in self.readings(now - RECENT) if r.is_very_high and r.at <= now), None)

    def week(self) -> list[Day]:
        """The last SHOWN days on the owner's clock, today last."""
        zone = self._circle.zone
        today = self._clock().astimezone(zone).date()
        first = today - timedelta(days=SHOWN - 1)
        days = {}
        for r in self.readings(datetime.combine(first, datetime.min.time(), zone)):
            days.setdefault(r.at.astimezone(zone).date(), []).append(r)
        average = lambda values: sum(values) / len(values)
        return [Day(day, average([r.systolic for r in days[day]]), average([r.diastolic for r in days[day]])) if day in days else Day(day)
                for day in (first + timedelta(days=n) for n in range(SHOWN))]

    # The target ---------------------------------------------------------------------------

    @property
    def target(self) -> Target | None:
        """None until someone confirmed one."""
        row = self._data.row("blood_pressure_target", "systolic, diastolic")
        return row and Target(*row)

    def target_setting(self) -> dict:
        target = self.target
        return {"target": target and target.said}

    def set_target(self, payload: dict) -> None:
        """Call through `CircleCoach.change_setting`, which records who did."""
        upper, lower = payload.get("systolic"), payload.get("diastolic")
        for value, (low, high), name in ((upper, TARGET_SYSTOLIC, "The upper number"), (lower, TARGET_DIASTOLIC, "The lower number")):
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ApiError(400, f"{name} must be from {low} to {high}.")
        self._data.add("blood_pressure_target", "REPLACE", systolic=upper, diastolic=lower)

    # Telling the owner -----------------------------------------------------------------------

    def tell_owner(self, reading: Reading) -> None:
        """What to do about a very high reading that came from a device: at once, and on Home until they tick it off or it is no longer
        recent. Whoever types one in reads the same on the page."""
        to_do, title = f"{TO_DO}{reading.at:%Y%m%d%H%M%S}", f"{reading.said} is a very high reading"
        if self._data.add("to_do", "IGNORE", id=to_do, title=title, body=WHAT_TO_DO, due_utc=utc_text(self._clock())) is not None:
            self._circle.send_to_do_now(to_do, title, WHAT_TO_DO)

    def forget_old(self) -> None:
        """What to do about a reading from yesterday no longer applies."""
        self._data.remove("to_do", f"id LIKE '{TO_DO}%' AND done_utc IS NULL AND due_utc <= ?", (utc_text(self._clock() - RECENT),))
