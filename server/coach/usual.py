"""What is usual for the owner, from their own recent weeks (#57, #73), and which days have enough data to say (#136). Pure: the
server gathers the days."""
import math
import statistics
from datetime import date, timedelta

from coach import devices

# How far back "usual" looks: for a weekday's steps and first up, and for nights and the resting heart rate. ENOUGH: how many days or nights it
# takes to say anything.
LOOKBACK = timedelta(weeks=8)
LATELY = timedelta(weeks=4)
ENOUGH = 4
# In how many different hours a day must have a heart rate, from someone wearing a watch or band, or else steps, to count. By how
# much of the day was recorded, never by how many steps: that would hide a real drop in someone who walks little. First guesses.
HEART_HOURS, STEP_HOURS = 8, 3


def is_enough(day: date, heart: dict[date, int], walked: dict[date, int]) -> bool:
    """Whether `day` has enough data for its steps to count. `heart` and `walked`: in how many different hours of each day a watch or band
    measured a heart rate, and there were steps; days without any aren't there."""
    if any(day - devices.KEPT <= d <= day for d in heart):
        return heart.get(day, 0) >= HEART_HOURS
    return walked.get(day, 0) >= STEP_HOURS


def same_weekday(day: date, days: dict[date, float]) -> dict[date, float]:
    """Those of `days` on the weekday of `day`, in the LOOKBACK before it."""
    return {d: n for d, n in days.items() if day - LOOKBACK <= d < day and d.weekday() == day.weekday()}


def like(day: date, days: dict[date, float]) -> tuple[dict[date, float], bool]:
    """Those of `days` that `day` is compared with, and whether they are of the same weekday: a church or market day isn't like the
    others. With fewer than ENOUGH of that weekday, all days; none without enough of those either. `days`: those that count
    (for steps, `is_enough`); only the LOOKBACK before `day` is used."""
    same = same_weekday(day, days)
    if len(same) >= ENOUGH:
        return same, True
    every = {d: n for d, n in days.items() if day - LOOKBACK <= d < day}
    return (every if len(every) >= ENOUGH else {}), False


def for_day(day: date, days: dict[date, int]) -> tuple[int | None, bool]:
    """The usual value of a day like `day`, such as its steps or when they were first up, and whether that is of the same weekday; see `like`."""
    found, is_same = like(day, days)
    return (round(statistics.median(found.values())) if found else None), is_same


def latest(today: date, days: dict[date, float | timedelta]) -> dict[date, float | timedelta]:
    """Those of `days` in the LATELY before `today`."""
    return {d: v for d, v in days.items() if today - LATELY <= d < today}


def lately(today: date, days: dict[date, float | timedelta]):
    """The usual value of a night or a day's resting heart rate: the middle one of the LATELY before `today`, None without ENOUGH."""
    found = latest(today, days)
    return statistics.median(found.values()) if len(found) >= ENOUGH else None


def range_lately(today: date, days: dict[date, float]) -> tuple[int, int] | None:
    """Between which whole values most days were in the LATELY before `today`: 8 of 10, so that one odd day doesn't widen it. None without
    ENOUGH."""
    found = latest(today, days)
    if len(found) < ENOUGH:
        return None
    tenths = statistics.quantiles(found.values(), n=10, method="inclusive")
    return math.floor(tenths[0]), math.ceil(tenths[-1])
