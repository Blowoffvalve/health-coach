"""Sleep that stops arriving while the rest of the device's data still does (#164). It was once lost for days without anyone noticing
(#87), because nothing compared the types that should arrive together.

A night's HRV is measured in that night's sleep, so a sleep session covering it should come too. One that hasn't a day after its HRV
arrived is missing. A night without either can't be seen."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from coach import engine
from coach.schema import utc_text


@dataclass(frozen=True)
class SyncsWith:
    """The app a device brings its data in with: `screen` is what a tap on the message opens, by the name the coach app knows it by."""
    name: str
    screen: str


# The devices whose HRV comes with sleep, by the app that writes it. Whatever is set per device belongs in one place: this moves to #163's.
GOOGLE_HEALTH = SyncsWith("Google Health", "google_health")
SLEEP_WITH_HRV = {"com.fitbit.FitbitMobile": GOOGLE_HEALTH, "com.google.android.apps.fitness": GOOGLE_HEALTH}
# How long after its HRV a night's sleep may take. It can land hours later, and Fitbit rewrites it later still.
WAIT = timedelta(hours=24)
# How far back is looked. Notifications are kept as long, so an outage this long is told again.
LOOK_BACK = timedelta(days=90)
# Two versions of a night start less than this apart; two nights, more.
SAME_NIGHT = timedelta(hours=12)
KIND = "missing_sleep"


@dataclass(frozen=True)
class _Outage:
    """`since`: the last night that arrived, None if none did. `noticed`: when the first HRV without its sleep arrived."""
    since: tuple[datetime, datetime] | None
    noticed: datetime
    app: SyncsWith

    @property
    def key(self) -> str:
        return f"{KIND}:{utc_text(self.since[0]) if self.since else 'none'}"


class MissingSleep:
    def __init__(self, circle):
        """`circle`: its CircleCoach."""
        self._circle, self._data = circle, circle.data
        # What the phone says it sends. Not kept: after a restart its next upload says so again.
        self._follows = frozenset()

    def follows(self, types: list[str] | None) -> None:
        """The record types the phone may read and has sent all it had of. None from an app that doesn't say: it couldn't show the message as
        it is meant either."""
        self._follows = frozenset(types or ())

    def is_missing(self) -> bool:
        """Whether what the owner was last told still holds; if they never were, whether a night's HRV is here without its sleep, also
        before WAIT is over. A late night can end the outage they were told of and leave a newer one."""
        outage = self._outage()
        return outage is not None and (self._last_told() is None or self._was_told(outage))

    def _last_told(self) -> str | None:
        """The key of the newest message about it."""
        row = self._data.row("notification", "key", "kind = ?", (KIND,), "ORDER BY id DESC LIMIT 1")
        return row[0] if row else None

    def _was_told(self, outage: _Outage) -> bool:
        """Whether the newest message is about this outage: the same last night, whose times may have been rewritten since."""
        told = self._last_told()
        if told is None:
            return False
        night = told.removeprefix(f"{KIND}:")
        if night == "none" or outage.since is None:
            return told == outage.key
        return abs(datetime.fromisoformat(night) - outage.since[0]) < SAME_NIGHT

    def message(self, now: datetime) -> engine.Candidate | None:
        """What to tell the owner now, if they haven't been told of this outage. `now`: local to them. Someone who hasn't allowed sleep to be
        read isn't told: opening the other app wouldn't help."""
        if "sleep" not in self._follows or self._circle.is_quiet(now):
            return None
        outage = self._outage()
        if outage is None or now < outage.noticed + WAIT or self._was_told(outage):
            return None
        title = f"Your sleep hasn't arrived since {_day(outage.since[1], now)}" if outage.since else "Your sleep isn't arriving"
        return engine.Candidate(KIND, outage.key, title, f"Opening {outage.app.name} may help.", outage.app.screen, awake=True)

    def take_back(self) -> None:
        """Once sleep is back, a phone that hasn't had the message yet doesn't get it. One that shows it takes it down when it uploads."""
        now = utc_text(self._circle.clock())
        where, args = "kind = ? AND expires_utc > ?", (KIND, now)
        if self._data.row("notification", "1", where, args) and not self.is_missing():
            self._data.change("notification", {"expires_utc": now}, where, args)

    def _outage(self) -> _Outage | None:
        since = utc_text(self._circle.clock() - LOOK_BACK)
        with self._data.transaction():
            hrv = [(datetime.fromisoformat(at), datetime.fromisoformat(arrived), SLEEP_WITH_HRV[app]) for at, arrived, app in self._data.rows(
                "health_record", "start_utc, received_at, source", "type = 'hrv' AND start_utc > ?", (since,), "ORDER BY start_utc")
                if app in SLEEP_WITH_HRV]
            sleep = [(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in self._data.rows(
                "health_record", "start_utc, end_utc", "type = 'sleep' AND start_utc > ?", (since,))]
            times_off = [(off, on) for off, on in self._circle.turning_off.said() if on]
        # A night is long, or short and with an HRV. A nap is neither.
        nights = [(a, b) for a, b in sleep if b - a >= engine.NIGHT or any(a <= at <= b for at, _, _ in hrv)]
        last = max(nights, key=lambda night: night[1], default=None)
        # A night in which coach was turned off or on: its sleep reaches into the time off, so it was left out.
        cut = lambda at: any(off - WAIT < at < on + WAIT for off, on in times_off)
        missing = [(arrived, app) for at, arrived, app in hrv
                   if (last is None or at > last[1]) and not any(a <= at <= b for a, b in sleep) and not cut(at)]
        return _Outage(last, *min(missing, key=lambda m: m[0])) if missing else None


def _day(at: datetime, now: datetime) -> str:
    """A day in the week before `now` by its name, an earlier one by its date."""
    at = at.astimezone(now.tzinfo)
    return f"{at:%A}" if (now.date() - at.date()).days < 7 else f"{at.day} {at:%B}"
