"""The owner's last days next to what is usual for them (`coach/usual.py`): for Home, and the overview and charts caregivers see (#136)."""
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from statistics import median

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
# How far apart, in minutes, the points of a day's climb of steps are, and what its steps are added up by: every time zone is a multiple of it.
CLIMB_EVERY, QUARTER = 30, 15 * 60
# In `settings_change`: someone left days out, and someone counted them again.
LEFT_OUT, COUNTED_AGAIN = "reason", "counted_again"


@dataclass(frozen=True)
class Day:
    """One day's measurement. `value`: None without any. `usual`: None until there is one; `same_weekday`: it is of that weekday
    only. `counts`: there was enough data that day, and nobody left it out. `is_left_out`: someone did. `asleep`: for a night, from
    when to when, in hours from the midnight before its morning; more than one if they were up in between."""
    day: date
    value: float | None
    usual: float | None = None
    same_weekday: bool = False
    counts: bool = True
    is_left_out: bool = False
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


@dataclass(frozen=True)
class Glucose:
    """In mg/dL: the last SHOWN days, oldest first and today last, and the newest reading of any source, `at` the owner's time."""
    days: tuple[Range, ...]
    newest: float
    at: datetime


@dataclass(frozen=True)
class Tap:
    """One tap on "Leave these days out", which is undone as a whole. `id`: its entry in `settings_change`; `at`: when, as stored there.
    `days`: those it added, oldest first."""
    id: int
    person: int
    at: str
    days: tuple[date, ...]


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
        """The steps of each day from `first` until `today` that has any record of them, and of those that count: with enough data, and not
        left out."""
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
        """The days someone left out."""
        return {date.fromisoformat(day) for (day,) in self._data.rows("explained_day", "local_date", "about = ?", (about,))}

    def explain(self, about: str, days: list[date], person: int) -> Tap | None:
        """`person` leaves these days out. None if all of them were already: a second tap changes nothing."""
        with self._data.transaction():
            new = [day for day in sorted(days) if self._data.add("explained_day", "IGNORE", about=about, local_date=day.isoformat()) is not None]
            if not new:
                return None
            entry = self._circle.record(person, LEFT_OUT, None, {"about": about, "first": new[0].isoformat(), "last": new[-1].isoformat(),
                                                                 "days": [day.isoformat() for day in new]})
            return next(tap for tap in self.taps(about) if tap.id == entry)

    def taps(self, about: str) -> list[Tap]:
        """Those that left days out and haven't been undone, oldest first."""
        with self._data.transaction():
            entries = self._data.rows("settings_change", "id, person_id, at_utc, setting, new_value", "setting IN (?, ?)", (LEFT_OUT, COUNTED_AGAIN),
                                      then="ORDER BY id")
            out = {day.isoformat() for day in self.explained(about)}
        there = {}
        for entry, person, at, setting, new in entries:
            new = json.loads(new)
            if setting == COUNTED_AGAIN:
                there.pop(new["entry"], None)
            elif new["about"] == about:
                there[entry] = person, at, new
        # An entry from before #199 has only its first and last day. Those two are its own for sure; of the days in between, those no other
        # entry accounts for. A day in between of two such entries goes to the earlier one, which left out all it could.
        days = {entry: set(new.get("days") or (new["first"], new["last"])) for entry, (*_, new) in there.items()}
        taken = set().union(*days.values())
        for entry, (*_, new) in there.items():
            if "days" not in new:
                between = {day for day in out - taken if new["first"] < day < new["last"]}
                days[entry] |= between
                taken |= between
        return [Tap(entry, person, at, tuple(map(date.fromisoformat, sorted(days[entry])))) for entry, (person, at, _) in there.items()]

    def count_again(self, about: str, tap: Tap, person: int) -> bool:
        """`person` undoes a tap: all of its days count again, and no others. False if someone just did."""
        with self._data.transaction():
            if tap not in self.taps(about):
                return False
            for day in tap.days:
                self._data.remove("explained_day", "about = ? AND local_date = ?", (about, day.isoformat()))
            self._circle.record(person, COUNTED_AGAIN, None, {"about": about, "first": tap.days[0].isoformat(), "last": tap.days[-1].isoformat(),
                                                              "entry": tap.id})
            return True

    def shown(self, about: str, zone) -> list[date]:
        """The days on its chart, oldest first; for weight, those in the list."""
        if about == nudges.WEIGHT:
            return [day for day, _ in reversed(self.weights(zone))]
        # A night is shown by the morning it ended, so last night is today's.
        newest = self._circle._day(zone)[0] - timedelta(days=0 if about == nudges.SLEEP else 1)
        return [newest - timedelta(days=n) for n in range(SHOWN - 1, -1, -1)]

    def usual_steps(self, zone, today: date) -> tuple[int | None, bool]:
        return usual.for_day(today, self._walked(zone, today - usual.LOOKBACK, today)[1])

    def _climbs(self, zone, days: set[date]) -> dict[date, list[int]]:
        """How many steps each of `days` had by midnight, 00:30 and so on until the next midnight, by the busiest source, as
        `CircleCoach._steps_between` counts them."""
        if not days:
            return {}
        rows = self._data.rows("health_record", f"source, unixepoch(start_utc) / {QUARTER}, SUM(value)", "type = 'steps' AND start_utc >= ? AND start_utc < ?",
                               (utc_text(self._circle._day(zone, min(days))[1]), utc_text(self._circle._day(zone, max(days))[2])), "GROUP BY 1, 2")
        walked = {}
        for source, quarter, count in rows:
            at = datetime.fromtimestamp(quarter * QUARTER, zone)
            if at.date() in days:
                walked.setdefault(at.date(), {}).setdefault(source, []).append((at.hour * 60 + at.minute, count))
        busiest = {day: max(sources.values(), key=lambda steps: sum(n for _, n in steps)) for day, sources in walked.items()}
        return {day: [int(sum(n for minute, n in steps if minute < until)) for until in range(0, 24 * 60 + 1, CLIMB_EVERY)]
                for day, steps in busiest.items()}

    def usual_for_charts(self, zone) -> dict:
        """What the app's charts compare with, as it can't work that out itself: the usual steps of the last SHOWN days and today, with how
        they climb over the day, and between which values the resting heart rate mostly is."""
        today = self._circle._day(zone)[0]
        counting = self._walked(zone, today - timedelta(days=SHOWN) - usual.LOOKBACK, today)[1]
        climbs = self._climbs(zone, set(counting))
        days = []
        for day in (today - timedelta(days=n) for n in range(SHOWN, -1, -1)):
            (steps, same_weekday), like = usual.for_day(day, counting), usual.like(day, counting)[0]
            days.append({"date": day.isoformat(), "usual": steps, "same_weekday": same_weekday,
                         "climb": [round(median(at)) for at in zip(*(climbs[d] for d in like))] or None})
        resting = usual.range_lately(today, self._resting(zone, one_source=True)[1])
        return {"date": today.isoformat(), "steps": days, "resting": resting and {"low": resting[0], "high": resting[1]}}

    def steps(self, zone) -> Chart | None:
        """Up to yesterday; None if there have been no steps in LOOKBACK."""
        today = self._circle._day(zone)[0]
        days, counting = self._walked(zone, today - nudges.LONGEST - usual.LOOKBACK, today)
        explained = self.explained(nudges.STEPS)
        if not any(day >= today - usual.LOOKBACK for day in days):
            return None
        return Chart(tuple(Day(day, days.get(day), *usual.for_day(day, counting), day in counting, day in explained) for day in self.shown(nudges.STEPS, zone)),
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
        """Those that count: with enough data, and not left out."""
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
        return Chart(tuple(Day(day, hours(nights.get(day)), counts=day in full, is_left_out=day in explained, asleep=_asleep(day, pieces.get(day, [])))
                           for day in self.shown(nudges.SLEEP, zone)),
                     hours(usual.lately(today, full)), nudge)

    def _resting(self, zone, one_source: bool = False) -> tuple[dict[date, float], dict[date, float]]:
        """The resting heart rate of each day lately, up to yesterday, and of those that count: nobody left them out. `one_source`: only of the
        device with the most days, and of two with as many the newest, as the app draws it (`Charts.resting`)."""
        today, until, _ = self._circle._day(zone)
        since = self._circle._day(zone, today - usual.LATELY)[1]
        rows = [(source, at, datetime.fromisoformat(at).astimezone(zone).date(), bpm) for source, at, bpm in self._data.rows(
            "health_record", "source, start_utc, value", "type = 'resting_heart_rate' AND start_utc >= ? AND start_utc < ?", (utc_text(since), utc_text(until)))]
        if one_source and rows:
            days_of = lambda source: {day for s, _, day, _ in rows if s == source}
            best = max({row[0] for row in rows}, key=lambda source: (len(days_of(source)), max(at for s, at, *_ in rows if s == source), source))
            rows = [row for row in rows if row[0] == best]
        by_day = {}
        for _, _, day, bpm in rows:
            by_day.setdefault(day, []).append(bpm)
        days, explained = {day: sum(v) / len(v) for day, v in by_day.items()}, self.explained(nudges.HEART)
        return days, {day: bpm for day, bpm in days.items() if day not in explained}

    def heart(self, zone) -> Chart | None:
        """The resting heart rate up to yesterday; None if there has been none lately."""
        today = self._circle._day(zone)[0]
        days, counting = self._resting(zone)
        if not days:
            return None
        explained = self.explained(nudges.HEART)
        return Chart(tuple(Day(day, days.get(day), counts=day in counting, is_left_out=day in explained)
                           for day in self.shown(nudges.HEART, zone)),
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
        return _each_day(first, measured) if measured else None

    def glucose(self, zone) -> Glucose | None:
        """None with the Glucose module off, or without a reading in the days shown. Each day's range is of the source with the most
        readings that day, as two would disagree; by day, so that changing to another sensor hides none. The newest reading is of any source,
        as in `GET /today`, so that caregivers and the owner see the same one."""
        if "glucose" not in self._circle._modules_on():
            return None
        first = self._circle._day(zone)[0] - timedelta(days=SHOWN - 1)
        readings = [engine.GlucoseReading(datetime.fromisoformat(at).astimezone(zone), mg_dl, source)
                    for at, mg_dl, source in self._circle._glucose_since(self._circle._day(zone, first)[1], self._circle.clock())]
        if not readings:
            return None
        by_day = {}
        for r in readings:
            by_day.setdefault(r.at.date(), []).append(r)
        newest, ranges = max(readings, key=lambda r: r.at), {}
        for day, taken in by_day.items():
            values = [r.mg_dl for r in engine.one_source(taken)]
            ranges[day] = Range(day, min(values), max(values))
        return Glucose(tuple(_each_day(first, ranges)), newest.mg_dl, newest.at)

    def weights(self, zone, back: timedelta = WEIGHTS_BACK) -> list[tuple[date, Weight]]:
        """The newest of each day, newest first."""
        since = self._circle._day(zone, self._circle._day(zone)[0] - back)[1]
        return sorted({w.at.astimezone(zone).date(): w for w in self._circle.weights.between(since)}.items(), key=lambda day: day[0], reverse=True)

    def weight_nudge(self, zone, weights: list[tuple[date, Weight]]) -> Nudge | None:
        """`weights`: from `weights()`."""
        explained = self.explained(nudges.WEIGHT)
        return nudges.weight(self._circle._day(zone)[0], {day: w.kg for day, w in weights if day not in explained})

    def weight_change(self, weights: list[tuple[date, Weight]]) -> float | None:
        """`two_weeks_change` of `weights()` without those left out; None if the newest is one of them."""
        explained = self.explained(nudges.WEIGHT)
        return None if weights and weights[0][0] in explained else two_weeks_change([(day, w) for day, w in weights if day not in explained])


def _each_day(first: date, measured: dict[date, Range]) -> list[Range]:
    """The SHOWN days from `first`, also those without a reading."""
    return [measured.get(day, Range(day)) for day in (first + timedelta(days=n) for n in range(SHOWN))]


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
