"""The owner's last days next to what is usual for them (`coach/usual.py`): for Home, and the overview and charts caregivers see (#136)."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from coach import devices, engine, nudges, usual, weekly
from coach.nudges import Nudge
from coach.schema import utc_text
from coach.weights import Weight

# How many days a chart has, and how far back weights are listed.
SHOWN = 7
WEIGHTS_BACK = timedelta(weeks=8)
# How far back the small chart of the weight goes: 3 months.
WEIGHTS_CHARTED = timedelta(weeks=13)
# A weight is compared with the one nearest to 2 weeks before it, if there is one this close to that.
TWO_WEEKS, CLOSE = timedelta(days=14), timedelta(days=3)
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Day:
    """One day's measurement. `value`: None without any. `usual`: None until there is one; `same_weekday`: it is of that weekday
    only. `counts`: there was enough data that day, and nobody gave a reason for it. `has_reason`: someone did. `asleep`: for a night, from
    when to when, in hours from the midnight before its morning; more than one if they were up in between."""
    day: date
    value: float | None
    usual: float | None = None
    same_weekday: bool = False
    counts: bool = True
    has_reason: bool = False
    asleep: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True)
class Chart:
    """The last SHOWN days, oldest first. `usual`: one for all of them, for sleep (hours) and heart rate."""
    days: tuple[Day, ...]
    usual: float | None = None
    nudge: Nudge | None = None


@dataclass(frozen=True)
class Range:
    """One day's lowest and highest reading; None on a day without any."""
    day: date
    low: float | None = None
    high: float | None = None


class Overview:
    def __init__(self, circle):
        """`circle`: its CircleCoach."""
        self._circle, self._data = circle, circle.data

    def _hours(self, kind: str, since: datetime, zone, where: str = "1") -> dict[date, int]:
        """In how many different hours of each day there was a record of `kind` with something in it, by the hours it spans. `where`: which
        of them count."""
        spans = self._data.rows(
            "health_record", "DISTINCT substr(start_utc, 1, 13), substr(COALESCE(end_utc, start_utc), 1, 13), substr(end_utc, 15, 5) = '00:00'",
            f"type = ? AND start_utc >= ? AND value > 0 AND {where}", (kind, utc_text(since)))
        hours = set()
        for first, last, is_sharp in spans:
            at, last = (datetime.fromisoformat(f"{t}:00:00+00:00") for t in (first, last))
            hours.add(at)
            # A record that ends on the hour has nothing in the one it ends at.
            last -= HOUR if is_sharp else timedelta()
            while (at := at + HOUR) <= last:
                hours.add(at)
        days = {}
        for at in hours:
            day = at.astimezone(zone).date()
            days[day] = days.get(day, 0) + 1
        return days

    def _walked(self, zone, first: date, today: date) -> tuple[dict[date, int], dict[date, int]]:
        """The steps of each day from `first` until `today` that has any record of them, and of those that count: with enough data, and without
        a reason."""
        days = {}
        for n in range((today - first).days):
            day, start, end = self._circle._day(zone, first + timedelta(days=n))
            if (count := self._circle._steps_between(start, end)) is not None:
                days[day] = count
        heart = self._hours("heart_rate", self._circle._day(zone, first - devices.KEPT)[1], zone, devices.WORN)
        walked = self._hours("steps", self._circle._day(zone, first)[1], zone)
        explained = self.explained(nudges.STEPS)
        return days, {day: n for day, n in days.items() if usual.is_enough(day, heart, walked) and day not in explained}

    def explained(self, about: str) -> set[date]:
        """The days someone gave a reason for."""
        return {date.fromisoformat(day) for (day,) in self._data.rows("explained_day", "local_date", "about = ?", (about,))}

    def explain(self, about: str, days: list[date], person: int) -> None:
        """`person` says there is a reason for these days. Once: a second tap changes nothing."""
        with self._data.transaction():
            new = [day for day in sorted(days) if self._data.add("explained_day", "IGNORE", about=about, local_date=day.isoformat()) is not None]
            if new:
                self._circle.record(person, "reason", None, {"about": about, "first": new[0].isoformat(), "last": new[-1].isoformat()})

    def usual_steps(self, zone, today: date) -> tuple[int | None, bool]:
        return usual.for_day(today, self._walked(zone, today - usual.LOOKBACK, today)[1])

    def steps(self, zone) -> Chart | None:
        """Up to yesterday; None if there have been no steps in LOOKBACK."""
        today = self._circle._day(zone)[0]
        shown = [today - timedelta(days=n) for n in range(SHOWN, 0, -1)]
        days, counting = self._walked(zone, today - nudges.LONGEST - usual.LOOKBACK, today)
        explained = self.explained(nudges.STEPS)
        if not any(day >= today - usual.LOOKBACK for day in days):
            return None
        return Chart(tuple(Day(day, days.get(day), *usual.for_day(day, counting), day in counting, day in explained) for day in shown),
                     nudge=nudges.steps(today, counting))

    def nights(self, zone, today: date) -> dict[date, timedelta]:
        """How long was slept each night lately, by the morning it ended, last night included; see `weekly.nights`."""
        return weekly.nights(self._sleep(zone, today))

    def _sleep(self, zone, today: date) -> list[tuple[datetime, datetime]]:
        """From when to when they slept lately, each on the clock where they were."""
        since = self._circle._day(zone, today - usual.LATELY)[1]
        # On the clock where they slept: a night in Lagos stays a night after the phone moves to Chicago.
        there = lambda offset: zone if offset is None else timezone(timedelta(seconds=offset))
        slept = self._circle._sleep_between(since, self._circle.clock(), "start_utc, end_utc, start_offset")
        sessions = [engine.SleepSession(*(datetime.fromisoformat(t).astimezone(there(offset)) for t in (a, b))) for a, b, offset in slept]
        return engine.spans(sessions)

    def _full(self, nights: dict[date, timedelta]) -> dict[date, timedelta]:
        """Those that count: with enough data, and without a reason."""
        explained = self.explained(nudges.SLEEP)
        return {day: slept for day, slept in nights.items() if slept >= weekly.NIGHT and day not in explained}

    def usual_sleep(self, nights: dict[date, timedelta], today: date) -> timedelta | None:
        return usual.lately(today, self._full(nights))

    def sleep(self, zone) -> Chart | None:
        """Hours a night, up to last night, by the morning each ended; None if there has been none lately."""
        today = self._circle._day(zone)[0]
        sleep = self._sleep(zone, today)
        nights = {day: slept for day, slept in weekly.nights(sleep).items() if day <= today}
        if not nights:
            return None
        hours = lambda slept: None if slept is None else slept / HOUR
        full, explained, pieces = self._full(nights), self.explained(nudges.SLEEP), weekly.by_night(sleep)
        is_over = self._circle.clock().astimezone(zone).time() >= weekly.NIGHT_UNTIL
        nudge = nudges.sleep(today, {day: hours(slept) for day, slept in full.items()}, is_over)
        return Chart(tuple(Day(day, hours(nights.get(day)), counts=day in full, has_reason=day in explained, asleep=_asleep(day, pieces.get(day, [])))
                           for day in (today - timedelta(days=n) for n in range(SHOWN - 1, -1, -1))),
                     hours(usual.lately(today, full)), nudge)

    def heart(self, zone) -> Chart | None:
        """The resting heart rate up to yesterday; None if there has been none lately."""
        today, until, _ = self._circle._day(zone)
        since = self._circle._day(zone, today - usual.LATELY)[1]
        by_day = {}
        for at, bpm in self._data.rows("health_record", "start_utc, value", "type = 'resting_heart_rate' AND start_utc >= ? AND start_utc < ?",
                                       (utc_text(since), utc_text(until))):
            by_day.setdefault(datetime.fromisoformat(at).astimezone(zone).date(), []).append(bpm)
        if not by_day:
            return None
        days, explained = {day: sum(v) / len(v) for day, v in by_day.items()}, self.explained(nudges.HEART)
        counting = {day: bpm for day, bpm in days.items() if day not in explained}
        return Chart(tuple(Day(day, days.get(day), counts=day in counting, has_reason=day in explained)
                           for day in (today - timedelta(days=n) for n in range(SHOWN, 0, -1))),
                     usual.lately(today, counting), nudges.heart(today, counting))

    def oxygen_since(self, first: date, zone) -> list[Range]:
        """The blood oxygen (SpO2), in percent, of each day from `first` that has any, oldest first. A device that couldn't measure may
        send 0."""
        by_day = {}
        for at, percent in self._data.rows("health_record", "start_utc, value", "type = 'spo2' AND value > 0 AND start_utc >= ? AND start_utc <= ?",
                                           (utc_text(self._circle._day(zone, first)[1]), utc_text(self._circle.clock()))):
            by_day.setdefault(datetime.fromisoformat(at).astimezone(zone).date(), []).append(percent)
        return [Range(day, min(values), max(values)) for day, values in sorted(by_day.items())]

    def oxygen(self, zone) -> list[Range] | None:
        """The last SHOWN days, today last; None if there has been none."""
        today = self._circle._day(zone)[0]
        first = today - timedelta(days=SHOWN - 1)
        measured = {d.day: d for d in self.oxygen_since(first, zone)}
        return [measured.get(day, Range(day)) for day in (first + timedelta(days=n) for n in range(SHOWN))] if measured else None

    def weights(self, zone, back: timedelta = WEIGHTS_BACK) -> list[tuple[date, Weight]]:
        """The newest of each day, newest first."""
        since = self._circle._day(zone, self._circle._day(zone)[0] - back)[1]
        return sorted({w.at.astimezone(zone).date(): w for w in self._circle.weights.between(since)}.items(), key=lambda day: day[0], reverse=True)

    def weight_nudge(self, zone, weights: list[tuple[date, Weight]]) -> Nudge | None:
        """`weights`: from `weights()`."""
        explained = self.explained(nudges.WEIGHT)
        return nudges.weight(self._circle._day(zone)[0], {day: w.kg for day, w in weights if day not in explained})


def _asleep(morning: date, pieces: list[tuple[datetime, datetime]]) -> tuple[tuple[float, float], ...]:
    """See `Day.asleep`. As long as `weekly.nights` says, also when the clock changed that night."""
    midnight = datetime.combine(morning, time())
    starts = [(a.replace(tzinfo=None) - midnight) / HOUR for a, _ in pieces]
    return tuple((start, start + (b - a) / HOUR) for start, (a, b) in zip(starts, pieces))


def two_weeks_change(weights: list[tuple[date, Weight]]) -> float | None:
    """How much more the newest weight is than the one about 2 weeks before it; None without one."""
    if not weights:
        return None
    newest, now = weights[0]
    apart = lambda w: abs(newest - w[0] - TWO_WEEKS)
    before = min(weights[1:], key=apart, default=None)
    return now.kg - before[1].kg if before and apart(before) <= CLOSE else None
