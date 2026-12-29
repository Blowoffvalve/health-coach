"""The owner's last days next to what is usual for them (`coach/usual.py`): for Home, and the overview and charts caregivers see (#136)."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from coach import devices, engine, usual, weekly
from coach.schema import utc_text
from coach.weights import Weight

# How many days a chart has, and how far back weights are listed.
SHOWN = 7
WEIGHTS_BACK = timedelta(weeks=8)
# A weight is compared with the one nearest to 2 weeks before it, if there is one this close to that.
TWO_WEEKS, CLOSE = timedelta(days=14), timedelta(days=3)
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Day:
    """One day's measurement. `value`: None without any. `usual`: None until there is one; `same_weekday`: it is of that weekday
    only. `counts`: there was enough data that day."""
    day: date
    value: float | None
    usual: float | None = None
    same_weekday: bool = False
    counts: bool = True


@dataclass(frozen=True)
class Chart:
    """The last SHOWN days, oldest first. `usual`: one for all of them, for sleep (hours) and heart rate."""
    days: tuple[Day, ...]
    usual: float | None = None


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
        """The steps of each day from `first` until `today` that has any record of them, and of those that count."""
        days = {}
        for n in range((today - first).days):
            day, start, end = self._circle._day(zone, first + timedelta(days=n))
            if (count := self._circle._steps_between(start, end)) is not None:
                days[day] = count
        heart = self._hours("heart_rate", self._circle._day(zone, first - devices.KEPT)[1], zone, devices.WORN)
        walked = self._hours("steps", self._circle._day(zone, first)[1], zone)
        return days, {day: n for day, n in days.items() if usual.is_enough(day, heart, walked)}

    def usual_steps(self, zone, today: date) -> tuple[int | None, bool]:
        return usual.for_day(today, self._walked(zone, today - usual.LOOKBACK, today)[1])

    def steps(self, zone) -> Chart | None:
        """Up to yesterday; None if there have been no steps in LOOKBACK."""
        today = self._circle._day(zone)[0]
        shown = [today - timedelta(days=n) for n in range(SHOWN, 0, -1)]
        days, counting = self._walked(zone, shown[0] - usual.LOOKBACK, today)
        if not any(day >= today - usual.LOOKBACK for day in days):
            return None
        return Chart(tuple(Day(day, days.get(day), *usual.for_day(day, counting), day in counting) for day in shown))

    def nights(self, zone, today: date) -> dict[date, timedelta]:
        """How long was slept each night lately, by the morning it ended, last night included; see `weekly.nights`."""
        since = self._circle._day(zone, today - usual.LATELY)[1]
        # On the clock where they slept: a night in Lagos stays a night after the phone moves to Chicago.
        there = lambda offset: zone if offset is None else timezone(timedelta(seconds=offset))
        slept = self._circle._sleep_between(since, self._circle.clock(), "start_utc, end_utc, start_offset")
        sessions = [engine.SleepSession(*(datetime.fromisoformat(t).astimezone(there(offset)) for t in (a, b))) for a, b, offset in slept]
        return weekly.nights(engine.spans(sessions))

    @staticmethod
    def usual_sleep(nights: dict[date, timedelta], today: date) -> timedelta | None:
        return usual.lately(today, {day: slept for day, slept in nights.items() if slept >= weekly.NIGHT})

    def sleep(self, zone) -> Chart | None:
        """Hours a night, up to last night, by the morning each ended; None if there has been none lately."""
        today = self._circle._day(zone)[0]
        nights = {day: slept for day, slept in self.nights(zone, today).items() if day <= today}
        if not nights:
            return None
        hours = lambda slept: None if slept is None else slept / HOUR
        return Chart(tuple(Day(day, hours(nights.get(day)), counts=nights.get(day, timedelta()) >= weekly.NIGHT)
                           for day in (today - timedelta(days=n) for n in range(SHOWN - 1, -1, -1))),
                     hours(self.usual_sleep(nights, today)))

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
        days = {day: sum(v) / len(v) for day, v in by_day.items()}
        return Chart(tuple(Day(day, days.get(day), counts=day in days) for day in (today - timedelta(days=n) for n in range(SHOWN, 0, -1))),
                     usual.lately(today, days))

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

    def weights(self, zone) -> list[tuple[date, Weight]]:
        """The newest of each day, newest first."""
        since = self._circle._day(zone, self._circle._day(zone)[0] - WEIGHTS_BACK)[1]
        return sorted({w.at.astimezone(zone).date(): w for w in self._circle.weights.between(since)}.items(), key=lambda day: day[0], reverse=True)


def two_weeks_change(weights: list[tuple[date, Weight]]) -> float | None:
    """How much more the newest weight is than the one about 2 weeks before it; None without one."""
    if not weights:
        return None
    newest, now = weights[0]
    apart = lambda w: abs(newest - w[0] - TWO_WEEKS)
    before = min(weights[1:], key=apart, default=None)
    return now.kg - before[1].kg if before and apart(before) <= CLOSE else None
