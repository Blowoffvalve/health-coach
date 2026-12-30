"""The owner's devices (#163): what measured a record, whether a watch, band or sensor is still theirs, and how late each one's readings come.

A device counts as the owner's once it has sent something, and until KEPT passes without any. Pages, settings and messages mention one
only then (ADR 0009)."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from coach.schema import DEVICE_TYPES, UNKNOWN_DEVICE, utc_text

KEPT = timedelta(days=30)  # the app has it too (`HomeRules`; tests/fixtures/home.json)
GLUCOSE = "type = 'blood_glucose'"

# The apps that write each device's readings. Google's app writes the Fitbit's now.
FITBIT_APPS = ("com.google.android.apps.fitness", "com.fitbit.FitbitMobile")
SAMSUNG_APP = "com.sec.android.app.shealth"
LINGO_APP = "com.abbott.lingo.wellness"
# The phone's own step counter: this, or it with a dot and the device's id.
PHONE_APP = "com.android.healthconnect.phone"

# The rows of `health_record` that a watch or band measured. The app that wrote one doesn't tell: Samsung Health also counts steps with the
# phone alone. A Fitbit whose records name no type counts by its app, but not by a weight, which is typed in there or from a scale.
WORN = (f"(device_type IN ('watch', 'band') OR device_type = '{UNKNOWN_DEVICE}' AND type <> 'weight'"
        f" AND source IN ({', '.join(repr(app) for app in FITBIT_APPS)}))")


@dataclass(frozen=True)
class Timing:
    """How late a device's readings come, and what follows from it. The values here are the careful ones, for a device nobody has measured.
    They are guesses, also for a Galaxy Watch, until a real one has been measured (#163).

    `recent_steps`: steps reach the server late, so "lately" has to reach back at least this far. Not longer for an unmeasured device:
    whoever walked to bed would count as up.
    `sleep_settle`: how long after a sleep session ends its next piece may still come, whatever the steps say. After that they count as
    asleep until they are up, for at most `sleep_pieces`: past that, someone sitting still at a desk is awake. (Waiting for steps alone
    could keep a sedentary morning quiet all day.)
    `burn`: calories that end longer ago than this are stale. The rest of the day goes at the profile's rate, so too long costs little,
    and too short makes the target jump between two syncs.
    `is_measured`: whether a heart rate that hasn't come means the device is off the wrist; otherwise it may only be late.
    `delays`: what the sync status says of it. `steps_delay`: how late steps are, for Home."""
    recent_steps: timedelta = timedelta(minutes=45)
    sleep_settle: timedelta = timedelta(hours=2)
    sleep_pieces: timedelta = timedelta(hours=3)
    burn: timedelta = timedelta(hours=6)
    is_measured: bool = False
    delays: str | None = None
    steps_delay: str | None = None


UNMEASURED = Timing()
# Measured in ticket 01 (#2). Steps reach Health Connect 0-21 min late and the phone uploads every ~15 min, so they can reach the server ~40
# min after they happen. A night comes in pieces, each a record extending the last, 10-35 min after its end; the last can land 1-2 h after the
# first. They are awake only once no new record has arrived for ~45 min: counted from the session's end (a record's arrival time moves
# whenever Fitbit rewrites it hours later), that is 35 + 45 min. Calories come within ~20 min.
FITBIT = Timing(recent_steps=timedelta(minutes=45), sleep_settle=timedelta(minutes=80), sleep_pieces=timedelta(hours=2), burn=timedelta(hours=3),
                is_measured=True, steps_delay="5–20 min",
                delays="Fitbit steps, heart rate and calories within minutes; sleep, HRV and resting heart rate ~15 min after you wake")
# Every 5 min, ~3 h late. What a rise in it means is in `engine`.
LINGO = Timing(is_measured=True, delays="Lingo glucose ~3 h")
# The phone's own steps wait only for its next upload.
PHONE = Timing(recent_steps=timedelta(minutes=45), burn=timedelta(hours=3), is_measured=True)

TIMINGS = {**dict.fromkeys(FITBIT_APPS, FITBIT), LINGO_APP: LINGO}
LONGEST_SLEEP_PIECES = max(t.sleep_pieces for t in (UNMEASURED, *TIMINGS.values()))


@dataclass(frozen=True)
class SyncsWith:
    """The app a device brings its data in with: `screen` is what a tap on the message opens, by the name the coach app knows it by."""
    name: str
    screen: str


# By the app that writes the readings of a watch or band.
SYNCS_WITH = {**dict.fromkeys(FITBIT_APPS, SyncsWith("Google Health", "google_health")), SAMSUNG_APP: SyncsWith("Samsung Health", "samsung_health")}
# The devices whose HRV comes with sleep, likewise (`coach/missing_sleep.py`).
SLEEP_WITH_HRV = {app: SYNCS_WITH[app] for app in FITBIT_APPS}


@dataclass(frozen=True)
class Newest:
    """The newest reading of a watch or band: when it ended, the app that wrote it, and which of `schema.DEVICE_TYPES` measured it."""
    at: datetime
    source: str
    type: str


def timing(source: str) -> Timing:
    """By the app that wrote the record: how late a reading is depends on when that syncs."""
    if source == PHONE_APP or source.startswith(f"{PHONE_APP}."):
        return PHONE
    return TIMINGS.get(source, UNMEASURED)


def device_type(said) -> str:
    """What a phone says measured a record. An older app says nothing, and a newer one may know types this server doesn't."""
    return said if isinstance(said, str) and said in DEVICE_TYPES else UNKNOWN_DEVICE


class Devices:
    def __init__(self, circle):
        """`circle`: its CircleCoach."""
        self._circle, self._data = circle, circle.data

    @property
    def since(self) -> str:
        """A device with nothing after this no longer counts as theirs."""
        return utc_text(self._circle.clock() - KEPT)

    def _sending(self, where: str) -> set[str]:
        """The apps with a record of that kind lately enough for its device to be still theirs."""
        return {app for (app,) in self._data.rows("health_record", "DISTINCT source", f"{where} AND start_utc > ?", (self.since,))}

    @property
    def has_watch(self) -> bool:
        """A watch or a band."""
        return bool(self._sending(WORN))

    def wears(self, app: str) -> bool:
        """Whether a watch or band of theirs brings its readings in with this app."""
        return app in self._sending(WORN)

    @property
    def has_glucose_sensor(self) -> bool:
        return bool(self._sending(GLUCOSE))

    def _timings(self) -> list[Timing]:
        """Those of the devices they have, each once; not a glucose sensor's with Glucose off."""
        theirs = self._sending(WORN) | (self._sending(GLUCOSE) if "glucose" in self._circle._modules_on() else set())
        return list(dict.fromkeys(t for app, t in TIMINGS.items() if app in theirs))

    def delays(self) -> list[str]:
        """How late the readings of the devices they have usually are, for those that were measured."""
        return [t.delays for t in self._timings() if t.delays]

    def steps_delay(self) -> str | None:
        return next((t.steps_delay for t in self._timings() if t.steps_delay), None)

    def newest_reading(self) -> Newest | None:
        """Of any type, from whichever watch or band of theirs sent last."""
        row = self._data.row("health_record", "COALESCE(end_utc, start_utc) AS at, source, device_type", f"{WORN} AND start_utc > ? AND start_utc <= ?",
                             (self.since, utc_text(self._circle.clock())), "ORDER BY at DESC LIMIT 1")
        return row and Newest(datetime.fromisoformat(row[0]), *row[1:])

    def newest_heart_rate(self) -> tuple[str, str] | None:
        """When their watch or band last measured a heart rate, and the app that wrote it; None if none that is theirs has."""
        return self._data.row("health_record", "COALESCE(end_utc, start_utc) AS at, source", f"type = 'heart_rate' AND {WORN} AND start_utc > ?",
                              (self.since,), "ORDER BY at DESC LIMIT 1")
