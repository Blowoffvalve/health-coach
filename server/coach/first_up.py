"""When the owner is first up each day (#137): the day's first sign of it, which is phone use (unlocking it, or
answering a reminder), steps or the end of a night's sleep.

A day's morning begins EARLY before the set wake time, so someone up early counts as up, and a look at the phone at 2 am doesn't. Nor
does one while a watch or band says they slept on, but for LIE_IN: a watch can take a while to notice. What comes in later, an earlier
sign or more of the night, corrects the day. The phone's unlocks are kept for today only, so for a day before it what was worked out
then counts with what has come in since."""
import statistics
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from coach import devices, engine, usual
from coach.schema import utc_text

EARLY = timedelta(hours=3)
LIE_IN = timedelta(minutes=30)
# When someone who hasn't set a wake time is taken to have set it.
WAKE = time(7)
# How far back days are worked out from the steps and sleep there are, and how many months the chart lists.
LOOK_BACK, MONTHS = timedelta(days=366), 12
# A watch or band says they are resting by a heart rate this recent: one takes up to about 40 minutes to get here.
RECENT_HEART = timedelta(minutes=90)
MINUTE, DAY = timedelta(minutes=1), timedelta(days=1)
# What the time they are expected up rests on: that weekday, every day, or the set wake time until there are enough days.
WEEKDAY, ALL_DAYS, SET = "weekday", "all days", "set"


@dataclass(frozen=True)
class Expected:
    """When they are expected up on a day, in minutes after midnight. `basis`: WEEKDAY or ALL_DAYS for what is usual, or SET, the set wake
    time, while there isn't enough to say what is."""
    minutes: int
    basis: str


@dataclass(frozen=True)
class Day:
    """`up`: when they were first up, on the clock where they were; None without a sign of it."""
    day: date
    up: datetime | None
    expected: Expected | None

    @property
    def minutes(self) -> int | None:
        return None if self.up is None else minutes(self.up)


def minutes(at: datetime | time) -> int:
    """After midnight."""
    return at.hour * 60 + at.minute


def morning_begins(wake: time | None) -> time:
    """From when on a sign counts as being up."""
    wake = wake or WAKE
    return (datetime.combine(date.min + DAY, wake) - min(EARLY, timedelta(hours=wake.hour, minutes=wake.minute))).time()


def first_sign(signs: list[datetime], night: datetime | None) -> datetime | None:
    """The first of the day's signs, the end of the night's sleep being one of them; None without any."""
    if night is None:
        return min(signs, default=None)
    return min([s for s in signs if s >= night - LIE_IN] + [night])


def night_end(sleep: list[tuple[datetime, datetime]], day: date, wake: time | None) -> datetime | None:
    """When the night's sleep before `day` ended, in the morning; None if there is no telling, or it was too short for a night. `sleep`:
    sessions as (start, end) on the owner's clock. A night can come in pieces; a nap after the wake time is no part of it."""
    since, until = datetime.combine(day - DAY, engine.NIGHT_FROM), datetime.combine(day, wake or WAKE)
    pieces = [(a, b) for a, b in sleep if since <= a.replace(tzinfo=None) < until]
    if sum((b - a for a, b in pieces), timedelta()) < engine.NIGHT:
        return None
    end = max(b for _, b in pieces)
    return end if end.date() == day and end.time() >= morning_begins(wake) else None


class FirstUp:
    def __init__(self, circle):
        """`circle`: its CircleCoach."""
        self._circle, self._data = circle, circle.data

    @property
    def _wake(self) -> time | None:
        wake = self._circle._sleep_settings()["wake"]
        return time.fromisoformat(wake) if wake else None

    def _now(self) -> datetime:
        return self._circle.clock().astimezone(self._circle.zone)

    def morning(self, day: date) -> datetime:
        """When `day`'s morning begins, where the owner is now."""
        return datetime.combine(day, morning_begins(self._wake), self._circle.zone)

    # Working it out ---------------------------------------------------------------------

    def look(self, since: datetime | None = None) -> None:
        """Works out the days from `since` on again, at least yesterday and today. The first time, every day there are steps or sleep of."""
        with self._data.transaction():
            now = self._now()
            first = now.date() - DAY
            if since is None and self._data.row("first_up", "1") is None:
                [(oldest,)] = self._data.rows("health_record", "MIN(start_utc)", "type IN ('steps', 'sleep')")
                since = datetime.fromisoformat(oldest) if oldest else None
            if since is not None:
                first = max(min(first, since.astimezone(now.tzinfo).date() - DAY), now.date() - LOOK_BACK)
            known, signs, sleep = self._kept(first), self._signs(first, now), self._sleep(first, now)
            for n in range((now.date() - first).days + 1):
                day = first + n * DAY
                was = known.get(day)
                up = first_sign(signs.get(day, []) + ([was] if was else []), night_end(sleep, day, self._wake))
                if up and up != was:
                    self._data.add("first_up", "REPLACE", local_date=day.isoformat(), up_utc=utc_text(up),
                                   up_offset=int(up.utcoffset().total_seconds()))

    def _there(self, at: str, offset: int | None, now: datetime) -> datetime:
        """A stored time on the clock where it was; today, on the owner's clock now: it is their day that is asked about."""
        at = datetime.fromisoformat(at)
        here = at.astimezone(now.tzinfo)
        return here if offset is None or here.date() == now.date() else at.astimezone(timezone(timedelta(seconds=offset)))

    def _signs(self, first: date, now: datetime) -> dict[date, list[datetime]]:
        """Phone use and steps by day, each from when its morning began. Steps are a sign once one device counted enough for more than a
        trip to the bathroom."""
        begins, since = morning_begins(self._wake), utc_text(datetime.combine(first, time(), now.tzinfo) - DAY)
        signs = [self._there(at, None, now) for at in (self._data.about("first_unlock_at"), self._data.about("morning_unlock_at")) if at]
        # An answer to a reminder can be tapped without unlocking the phone.
        signs += [self._there(at, None, now) for (at,) in self._data.rows("dose", "answered_at", "answered_at >= ? AND answered_by = ?",
                                                                         (since, self._data.owner_id))]
        walked = {}
        for at, offset, count, source in self._data.rows("health_record", "start_utc, start_offset, value, source",
                                                         "type = 'steps' AND start_utc >= ?", (since,), "ORDER BY start_utc"):
            at = self._there(at, offset, now)
            if at.time() >= begins:
                before = walked.get((at.date(), source), 0)
                walked[at.date(), source] = before + count
                if before < engine.UP_STEPS <= before + count:
                    signs.append(at)
        days = {}
        for at in signs:
            if at.time() >= begins and at <= now:
                days.setdefault(at.date(), []).append(at)
        return days

    def _sleep(self, first: date, now: datetime) -> list[tuple[datetime, datetime]]:
        since = datetime.combine(first - DAY, time(), now.tzinfo)
        return engine.spans([engine.SleepSession(self._there(a, offset, now), self._there(b, offset, now)) for a, b, offset in
                             self._circle._sleep_between(since, now, "start_utc, end_utc, start_offset") if datetime.fromisoformat(b) <= now])

    def _kept(self, since: date) -> dict[date, datetime]:
        return {date.fromisoformat(day): datetime.fromisoformat(at).astimezone(timezone(timedelta(seconds=offset))) for day, at, offset in
                self._data.rows("first_up", "local_date, up_utc, up_offset", "local_date >= ?", (since.isoformat(),))}

    def add_unlock(self, at: datetime) -> bool:
        """The phone was unlocked `at` a time today. Kept if it is the first since the morning began; answers whether it could be."""
        kept = self._data.about("morning_unlock_at")
        begins = self.morning(at.date())
        if at < begins:
            return False
        if kept is None or not begins <= datetime.fromisoformat(kept) <= at:
            self._data.set_about("morning_unlock_at", utc_text(at))
        return True

    # Asking about it --------------------------------------------------------------------

    def since(self, day: date) -> datetime | None:
        """When they were first up on `day` or the first one after it with a sign; None without any."""
        return min(self._kept(day).values(), default=None)

    def expected(self, day: date) -> Expected | None:
        """The usual time of a day like `day`, from those before it, or else the set wake time. None without either."""
        return self._expected(day, self._minutes(day - usual.LOOKBACK))

    def _minutes(self, since: date) -> dict[date, int]:
        return {day: minutes(up) for day, up in self._kept(since).items()}

    def _expected(self, day: date, days: dict[date, int]) -> Expected | None:
        middle, same_weekday = usual.for_day(day, days)
        if middle is not None:
            return Expected(middle, WEEKDAY if same_weekday else ALL_DAYS)
        return Expected(minutes(self._wake), SET) if self._wake else None

    def today(self) -> Day:
        today = self._now().date()
        return Day(today, self._kept(today).get(today), self.expected(today))

    def week(self) -> list[Day]:
        """The last 7 days up to yesterday, oldest first; empty without a sign on any day of the last 8 weeks."""
        today = self._now().date()
        first = today - 7 * DAY
        ups, before = self._kept(first), self._minutes(first - usual.LOOKBACK)
        if not any(day >= today - usual.LOOKBACK for day in before):
            return []
        return [Day(day, ups.get(day), self._expected(day, before)) for day in (first + n * DAY for n in range(7))]

    def months(self) -> list[tuple[date, int]]:
        """The usual time in each of the last MONTHS whole months with enough days: (its first day, minutes after midnight), newest first."""
        this_month, months = self._now().date().replace(day=1), {}
        for day, up in self._minutes(this_month - LOOK_BACK).items():
            if day < this_month:
                months.setdefault(day.replace(day=1), []).append(up)
        return [(month, round(statistics.median(ups))) for month, ups in sorted(months.items(), reverse=True) if len(ups) >= usual.ENOUGH][:MONTHS]

    def steps_since(self, day: date) -> int:
        """The steps since `day`'s morning began, too few to say they are up."""
        return self._circle._steps_between(self.morning(day), self._circle.clock()) or 0

    def is_worn(self) -> bool | None:
        """Whether their watch or band measured a heart rate lately. None without one that does, or if the reading may only be late: then
        nobody mentions it."""
        newest = self._circle.devices.newest_heart_rate()
        if newest is None:
            return None
        at, source = newest
        if self._circle.clock() - datetime.fromisoformat(at) <= RECENT_HEART:
            return True
        return False if devices.timing(source).is_measured else None
