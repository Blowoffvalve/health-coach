"""What is usual for the owner, from their own recent weeks (#57, #73), and which days have enough data to say (#136). Pure: the
server gathers the days."""
import statistics
from datetime import date, timedelta

# How far back "usual" looks: for a weekday's steps and first up, and for nights and the resting heart rate. ENOUGH: how many days or nights it
# takes to say anything.
LOOKBACK = timedelta(weeks=8)
LATELY = timedelta(weeks=4)
ENOUGH = 4
# In how many different hours a day must have a heart rate, from someone wearing a watch or band, or else steps, to count. By how
# much of the day was recorded, never by how many steps: that would hide a real drop in someone who walks little. First guesses.
HEART_HOURS, STEP_HOURS = 8, 3
# How long after its last heart rate a watch or band still counts as theirs.
WORN = timedelta(days=30)


def is_enough(day: date, heart: dict[date, int], walked: dict[date, int]) -> bool:
    """Whether `day` has enough data for its steps to count. `heart` and `walked`: in how many different hours of each day there was a
    heart rate, and steps; days without any aren't there."""
    if any(day - WORN <= d <= day for d in heart):
        return heart.get(day, 0) >= HEART_HOURS
    return walked.get(day, 0) >= STEP_HOURS


def for_day(day: date, days: dict[date, int]) -> tuple[int | None, bool]:
    """The usual value of a day like `day`, such as its steps or when they were first up, and whether that is of the same weekday: a church or market day isn't like the
    others. With fewer than ENOUGH of that weekday, of all days; None without enough of those either. `days`: those that count
    (for steps, `is_enough`); only the LOOKBACK before `day` is used."""
    before = {d: n for d, n in days.items() if day - LOOKBACK <= d < day}
    same = [n for d, n in before.items() if d.weekday() == day.weekday()]
    if len(same) >= ENOUGH:
        return round(statistics.median(same)), True
    return (round(statistics.median(before.values())) if len(before) >= ENOUGH else None), False


def lately(today: date, days: dict[date, float | timedelta]):
    """The usual value of a night or a day's resting heart rate: the middle one of the LATELY before `today`, None without ENOUGH."""
    before = [v for d, v in days.items() if today - LATELY <= d < today]
    return statistics.median(before) if len(before) >= ENOUGH else None
