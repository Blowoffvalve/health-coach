"""Changes in the owner's own data that are worth mentioning to the doctor (#138). Shown on the owner's page and never sent to anyone: nobody
has to act today. Pure: `coach/overview.py` gathers the days, without those someone gave a reason for and those without enough data."""
import statistics
from dataclasses import dataclass
from datetime import date, timedelta

from coach import usual
from coach.blood_pressure import AboveTarget, Day, Target, compared

# What a nudge can be about, as `explained_day.about` stores it.
KINDS = STEPS, HEART, SLEEP, WEIGHT = "steps", "resting_heart_rate", "sleep", "weight"

# The rules, as agreed in #138. Steps: this share below the usual, this many days running. The resting heart rate: this many beats a minute
# above the usual, this many days. Sleep: this many hours shorter on average, with this many nights recorded of the last RECENT.
# Weight: this many kg between two weighings at most this far apart.
STEPS_LESS, STEPS_DAYS = 40, 3  # percent
HEART_MORE, HEART_DAYS = 10, 5
SLEEP_LESS, SLEEP_NIGHTS = 1, 5
WEIGHT_CHANGE, WEIGHT_WITHIN = 2, timedelta(weeks=2)
# Blood pressure: above the confirmed target on most of the days it was measured, with at least this many of the 7 the chart shows (#156).
PRESSURE_DAYS = 3
# The days a rule needs must be among the last RECENT, which the charts show. A change that goes on longer is followed back LONGEST.
RECENT = timedelta(days=7)
LONGEST = timedelta(weeks=4)


@dataclass(frozen=True)
class Reading:
    """A day's (or night's) measurement. `usual`: what it is compared with."""
    day: date
    value: float
    usual: float


@dataclass(frozen=True)
class Nudge:
    """`days`: those it rests on, oldest first; a reason is given for all of them. `usual`: the one all of them are compared with, None for
    steps, where each weekday has its own; for a weight, the earlier one, which is from `earlier`."""
    about: str
    days: tuple[Reading, ...]
    usual: float | None
    earlier: date | None = None

    @property
    def change(self) -> float:
        """How far the days are from what is usual, on average: for steps a share (-0.4: 40% fewer), for a weight the newest against the earlier one."""
        if self.about == STEPS:
            return sum(d.value for d in self.days) / sum(d.usual for d in self.days) - 1
        if self.about == WEIGHT:
            return self.days[-1].value - self.usual
        return statistics.fmean(d.value for d in self.days) - self.usual

    @property
    def is_running(self) -> bool:
        """Whether no day is missing in between."""
        return (self.days[-1].day - self.days[0].day).days == len(self.days) - 1


def steps(today: date, days: dict[date, float]) -> Nudge | None:
    """Only a usual of the same weekday counts: compared with all days, someone who always walks less on Sundays would get a nudge for them.
    A day that can't be compared, or isn't in `days`, is passed over: it neither counts nor ends the change."""
    run = []
    for day in sorted((d for d in days if today - LONGEST <= d < today), reverse=True):
        normal, same_weekday = usual.for_day(day, days)
        if not same_weekday:
            continue
        if not normal or 100 * days[day] > (100 - STEPS_LESS) * normal:
            break
        run.insert(0, Reading(day, days[day], normal))
    if len(run) < STEPS_DAYS or run[-STEPS_DAYS].day < today - RECENT:
        return None
    return Nudge(STEPS, tuple(run), None)


def heart(today: date, days: dict[date, float]) -> Nudge | None:
    """Against the usual the pages and Home show, the last 4 weeks. So a change that stays becomes the usual, and the nudge ends."""
    normal, run = usual.lately(today, days), []
    for day in sorted((d for d in days if today - LONGEST <= d < today), reverse=True):
        if normal is None or round(days[day] - normal, 1) < HEART_MORE:
            break
        run.insert(0, Reading(day, days[day], normal))
    if len(run) < HEART_DAYS or run[-HEART_DAYS].day < today - RECENT:
        return None
    return Nudge(HEART, tuple(run), normal)


def sleep(today: date, nights: dict[date, float], last_night_is_over: bool) -> Nudge | None:
    """`nights`: hours, by the morning each ended. The last 7 on average, against the last 4 weeks. A night still going on, or whose last
    piece hasn't arrived, would look short: last night counts once it can't get longer."""
    week = sorted(d for d in nights if today - RECENT < d <= today and (d < today or last_night_is_over))
    normal = usual.lately(today, nights)
    if len(week) < SLEEP_NIGHTS or normal is None or round(normal - statistics.fmean(nights[d] for d in week), 2) < SLEEP_LESS:
        return None
    return Nudge(SLEEP, tuple(Reading(d, nights[d], normal) for d in week), normal)


def weight(today: date, days: dict[date, float]) -> Nudge | None:
    """The newest weight against the one most unlike it in the 2 weeks before. It rests on every weight from those 2 weeks: with a reason for
    only two of them, the others would bring the same change up again."""
    newest = max(days, default=None)
    if newest is None or newest < today - WEIGHT_WITHIN:
        return None
    window = {d: kg for d, kg in sorted(days.items()) if newest - WEIGHT_WITHIN <= d}
    earlier = max(window, key=lambda d: (abs(window[d] - window[newest]), d))
    if round(abs(window[newest] - window[earlier]), 1) < WEIGHT_CHANGE:
        return None
    return Nudge(WEIGHT, tuple(Reading(d, kg, window[earlier]) for d, kg in window.items()), window[earlier], earlier)


def pressure(week: list[Day], target: Target | None) -> AboveTarget | None:
    """`week`: the days of the blood pressure chart, so it shows all that this rests on. Each day counts once, by its average, as it does
    there: after a high reading people measure again, and one such day would outweigh the others."""
    above = compared(week, target)
    return above if above and above.measured >= PRESSURE_DAYS and 2 * above.days > above.measured else None
