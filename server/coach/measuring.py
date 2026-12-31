"""Reminders to measure blood pressure, and to set the watch up with a cuff again (#157), which need the module `blood_pressure`. The one that
a watch or band stopped sending (`coach/silent_device.py`) reaches the phone with them, whatever the modules.

The steps of a medicine's reminder (`medicines.Ladder`), cut short: the phone's home screen, then a silent notification, then one sound at
most, in the evening. It never speaks. The server decides each step (`engine.measure`), as the notifications count towards the daily cap,
which only the server knows. The phone shows whatever `for_phone` says there is, and asks again when the stream tells it to.

Samsung's watch stops measuring 28 days after it was last set up with a cuff, and nothing tells the coach when that was: someone says so
(`set_up_done`)."""
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from coach import engine, medicines
from coach.blood_pressure import MODULE
from coach.changes import clock
from coach.devices import SAMSUNG_APP as SAMSUNG
from coach.errors import ApiError
from coach.medicines import HOME_SCREEN_STEP, LOCK_SCREEN_STEP, SOUND_STEP, Schedule
from coach.schema import utc_text

# What the form starts with.
FIRST_TIME = "09:00"
# How far apart two times a day must be: closer, the second would ask again right after the first was done.
APART = timedelta(hours=2)
# A reading from this long before the time counts for it.
EARLY = timedelta(hours=1)
# How long the phone says that it is done, or was put off, with a way to undo that.
SHOWN_DONE = timedelta(hours=1)
# A sound the phone hears of later than this isn't made any more.
SOUND_KEPT = timedelta(hours=1)

# How long the watch measures after it was set up with a cuff, and how long before that ends the owner is reminded.
SET_UP_LASTS, REMIND_BEFORE = timedelta(days=28), timedelta(days=3)
# The time of day those reminders count from.
SET_UP_TIME = time(10)
# Someone has a watch that measures blood pressure for this long after its last reading (or its last set-up), if it still counts as theirs
# (`coach/devices.py`).
MEASURED_WITHIN = timedelta(days=60)

READINGS = "/people/mine/blood-pressure"

PRESSURE, CUFF, DEVICE = "pressure", "cuff", "device"

# A reminder put off before this comes back then: when its sound may be made.
EVENING = engine.MEASURE_SOUND_FROM


class PuttingOff:
    """What the button that puts a reminder off does now, the same for each that has one. Before the evening it comes back then; in the
    evening, or if that is in quiet hours, another day."""

    def __init__(self, now: datetime, quiet_among, at: datetime | None = None, may_return: bool = True):
        """`now` and `at`, when it was put off (None if it wasn't), on the owner's clock. `quiet_among`: `Medication.quiet_among`. `may_return`:
        False if this one can't come back in the evening."""
        has_evening = not quiet_among([f"{EVENING:%H:%M}"])
        is_evening = has_evening and now.time() >= EVENING
        self.comes_back = may_return and has_evening and (at or now).time() < EVENING
        if at and self.comes_back and is_evening:
            at, self.comes_back = None, False
        # When it was put off, None if it isn't or is back.
        self.at = at
        # In the evening it is another reminder: an answer from before then, which the phone could only send later, isn't about it.
        self.suffix = "-evening" if is_evening else ""
        # What promises the evening goes then, also on a phone without a connection.
        self.until = datetime.combine(now.date(), EVENING, now.tzinfo) if self.comes_back else None

    def button(self, otherwise: str) -> str:
        return "Remind me later" if self.comes_back else otherwise

    def said(self, otherwise: str) -> str:
        """The title once it was tapped."""
        return "We'll remind you this evening" if self.comes_back else otherwise


@dataclass(frozen=True)
class Watch:
    """The owner's watch, one that measures blood pressure. `set_up`: the day it was last set up with a cuff; or, unless someone `said` so,
    the latest day that can have been."""
    set_up: date
    said: bool

    @property
    def due(self) -> date:
        """The last day it measures."""
        return self.set_up + SET_UP_LASTS

    def needs_cuff(self, today: date) -> bool:
        return today >= self.due - REMIND_BEFORE


@dataclass(frozen=True)
class Reminder:
    """One the phone shows, of `kind` PRESSURE (measure), CUFF (set the watch up) or DEVICE (it isn't sending). `state`: "open", "done" or "skipped"; the last two are shown for a while. `due`: when its steps count from.
    `button` opens `page`, or another `app` (as `SyncsWith.screen`). `can_skip`: it has a button that puts it off, or "Undo" after that. `later`: what that
    button says; `if_tapped`: the title and detail the phone shows after either, until the server says the same.
    `is_plain`: it is shown in full also to someone who hides what reminders are about. `about`: the id its notifications count under. `until`: when the
    phone stops showing it by itself, the end of the day without."""
    kind: str
    at: str  # the time, or the day, it is for
    title: str
    detail: str
    state: str
    due: datetime
    button: str | None = None
    page: str | None = None
    can_skip: bool = False
    app: str | None = None
    later: str | None = None
    if_tapped: tuple[str, str] | None = None
    is_plain: bool = False
    about: str | None = None
    until: datetime | None = None

    @property
    def id(self) -> str:
        return f"{self.kind}-{self.at}"


class Measuring:
    def __init__(self, circle, clock):
        """`circle`: its CircleCoach."""
        self._circle, self._data, self._clock = circle, circle.data, clock
        self._told = None  # what `look` last saw
        # Whether the phone's app has the server's words on the button that puts it off. Not kept: after a restart its next sync says so again.
        self._says_later = False

    def _now(self) -> datetime:
        """On the owner's clock."""
        return self._clock().astimezone(self._circle.zone)

    @property
    def is_on(self) -> bool:
        return MODULE in self._circle._modules_on()

    @property
    def is_quiet(self) -> bool:
        """Whether it is in the owner's quiet hours now."""
        return bool(self._circle.medication.quiet_among([f"{self._now():%H:%M}"]))

    # When to measure --------------------------------------------------------------------

    def reminders(self) -> dict:
        """The setting: `on`, `time`, `second` (or None) and `days`, in words."""
        on, first, second, weekdays, _ = self._setting()
        return {"on": bool(on), "time": first, "second": second, "days": medicines.days_text(weekdays)}

    @property
    def schedule(self) -> Schedule:
        """Also while it is off."""
        _, first, second, weekdays, _ = self._setting()
        return Schedule(tuple(t for t in (first, second) if t), weekdays)

    def _setting(self) -> tuple:
        return self._data.row("measure_reminder", "is_on, time, second_time, weekdays, since_utc") or (0, FIRST_TIME, None, medicines.EVERY_DAY, utc_text(self._clock()))

    def set_reminders(self, payload: dict) -> None:
        """`on`, `times` (one or two) and `weekdays`. Call through `CircleCoach.change_setting`, which records who did. A time that has
        passed today isn't asked about, unless it is being asked about already. ApiError(400), in words for the page."""
        times, weekdays = payload["times"], payload["weekdays"]
        if not times or not all(map(medicines.is_time, times)):
            raise ApiError(400, "Pick a time.")
        first, *second = sorted(set(times))
        if second and datetime.strptime(second[0], "%H:%M") - datetime.strptime(first, "%H:%M") < APART:
            raise ApiError(400, "Leave at least 2 hours between the two times.")
        if not weekdays:
            raise ApiError(400, "Pick at least one day.")
        now = (int(payload["on"]), first, second[0] if second else None, weekdays)
        # Saved as it was, what is being asked goes on.
        if now != self._setting()[:-1]:
            local = self._now()
            asked, since = self._due(local), self._setting()[-1]
            save = lambda since: self._data.add("measure_reminder", "REPLACE", **dict(zip(("is_on", "time", "second_time", "weekdays"), now)),
                                                since_utc=since)
            save(since)
            if asked is None or self._due(local) != asked:
                save(utc_text(local))

    def _due(self, now: datetime) -> datetime | None:
        """Today's latest time that has come."""
        on, *_, since = self._setting()
        if not on:
            return None
        midnight = datetime.combine(now.date(), time(), now.tzinfo)
        due = self.schedule.between(max(midnight - timedelta(minutes=1), datetime.fromisoformat(since)), now)
        return due[-1] if due else None

    def _pressure(self, now: datetime, watch: Watch | None) -> Reminder | None:
        """The reminder to measure, from its time to the end of the day."""
        due = self._due(now)
        if due is None:
            return None
        at = medicines.local_key(due)
        off = self._putting_off(now)
        measured = self._measured(due, now)
        if (measured or off.at) and now - (measured or off.at) > SHOWN_DONE:
            return None
        if measured:
            return Reminder(PRESSURE, at, "Blood pressure measured", f"Next: {_when(self.schedule.next(now), now)}", "done", due)
        has_watch = watch and now.date() <= watch.due
        asks = ("Measure your blood pressure", "Sit still for 5 minutes, then use your watch. This goes away when the reading arrives." if has_watch else
                "Sit still for 5 minutes, then use your cuff.")
        # Put off to another day, the other time today is too.
        back = self.schedule.next(datetime.combine(now.date(), time(23, 59), now.tzinfo))
        is_tomorrow = back.date() == now.date() + timedelta(days=1)
        put_off = (off.said(f"We'll remind you {'tomorrow' if is_tomorrow else f'on {medicines.DAYS[back.weekday()]}'}"),
                   "If a reading arrives before then, we won't." if off.comes_back else f"At {clock(f'{back:%H:%M}')}")
        there = dict(at=at + (off.suffix if self._says_later else ""), about=f"{PRESSURE}-{at}", due=due, can_skip=True, until=off.until)
        if off.at:
            return Reminder(PRESSURE, title=put_off[0], detail=put_off[1], state="skipped", if_tapped=asks, **there)
        button, page = ((None, None) if has_watch else ("Say the reading", f"{READINGS}/readings/say") if self._circle.can_speak else
                        ("Type in the reading", f"{READINGS}/readings/add"))
        return Reminder(PRESSURE, title=asks[0], detail=asks[1], state="open", button=button, page=page,
                        later=off.button("Remind me tomorrow" if is_tomorrow else "Remind me next time"), if_tapped=put_off, **there)

    def _measured(self, due: datetime, now: datetime) -> datetime | None:
        """When the reading was taken that counts for that time."""
        return next((r.at for r in self._circle.blood_pressure.readings(due - EARLY) if r.at <= now), None)

    def _putting_off(self, now: datetime) -> PuttingOff:
        """Today's. A reading for the time that was put off until the evening ends that, so the day's second time asks again."""
        quiet_among = self._circle.medication.quiet_among
        row = self._data.row("measure_skipped", "skipped_at, until_evening", "local_date = ?", (f"{now:%Y-%m-%d}",))
        if row:
            at = datetime.fromisoformat(row[0]).astimezone(now.tzinfo)
            if not row[1] or not self._measured(self._due(at) or at, now):
                return PuttingOff(now, quiet_among, at, may_return=bool(row[1]))
        return PuttingOff(now, quiet_among, may_return=self._says_later)

    def shows(self, kinds: list[str]) -> None:
        """What the phone's app says it can show. The first that knew a silent device is also the first with the server's words on the button; an
        older one has "Not today" there, which is until another day."""
        self._says_later = DEVICE in kinds

    def skip(self, reminder: str, skipped: bool) -> None:
        """The owner puts it off, or takes that back. One about something else, another day, or from before the evening, is let go."""
        now = self._now()
        about = re.fullmatch(rf"{PRESSURE}-({now:%Y-%m-%d}T\d\d:\d\d)(-evening)?", reminder)
        if not self.is_on or not about:
            return
        off = self._putting_off(now)
        if self._says_later and (about[2] or "") != off.suffix:
            return
        if not skipped:
            self._data.remove("measure_skipped")
        elif off.at or off.comes_back and medicines.is_time(about[1][-5:]) and self._measured(datetime.fromisoformat(about[1]).replace(tzinfo=now.tzinfo), now):
            pass  # put off already, or done before the phone could say so: the day's second time still asks
        else:
            self._data.add("measure_skipped", "REPLACE", local_date=f"{now:%Y-%m-%d}", skipped_at=utc_text(now), until_evening=int(off.comes_back))

    # The watch and the cuff -------------------------------------------------------------

    def watch(self) -> Watch | None:
        """None for someone without a watch that measures blood pressure. Blood pressure in Samsung Health can be typed in there,
        so they must have a watch that syncs with it too."""
        if not self.is_on:
            return None
        now, zone = self._now(), self._circle.zone
        with self._data.transaction():
            measured = [datetime.fromisoformat(at).astimezone(zone).date() for (at,) in self._data.rows(
                "health_record", "start_utc", "type = 'blood_pressure' AND source = ? AND start_utc <= ?", (SAMSUNG, utc_text(now)), "ORDER BY start_utc")]
            worn = self._circle.devices.wears(SAMSUNG)
            done = self._data.row("watch_set_up", "done_on")
        done = done and date.fromisoformat(done[0])
        if not measured or not worn or max(measured[-1], done or measured[-1]) < now.date() - MEASURED_WITHIN:
            return None
        if done:
            return Watch(done, True)
        set_up = measured[0]
        for day in measured:
            # It still measures after that time, so it was set up again: this day at the latest.
            if day > set_up + SET_UP_LASTS:
                set_up = day
        return Watch(set_up, False)

    def set_up_done(self, person: int) -> None:
        """Someone says that the watch has just been set up with a cuff."""
        now = self._now()
        with self._data.transaction():
            self._circle._still_agreed()
            self._data.add("watch_set_up", "REPLACE", done_on=f"{now:%Y-%m-%d}", done_by=person, done_at=utc_text(now))
        self.look()

    def _cuff(self, now: datetime, watch: Watch | None) -> Reminder | None:
        """The reminder to set the watch up again: each day anew, from REMIND_BEFORE it stops measuring."""
        if watch is None:
            return None
        today = now.date()
        at, due = f"{today}", datetime.combine(today, SET_UP_TIME, now.tzinfo)
        if watch.needs_cuff(today):
            detail = ("It may have stopped measuring blood pressure." if today > watch.due else
                      f"By {day_month(watch.due)}, or it stops measuring blood pressure." if watch.said else
                      f"It stops measuring blood pressure by {day_month(watch.due)} at the latest.")
            return Reminder(CUFF, at, "Your watch needs the cuff again", detail, "open", due, "Show me how", f"{READINGS}/watch")
        done = self._data.row("watch_set_up", "done_at")
        if watch.said and now - datetime.fromisoformat(done[0]) <= SHOWN_DONE:
            return Reminder(CUFF, at, "Your watch is set up again", f"Next by {day_month(watch.due)}", "done", due)
        return None

    # Reminding ----------------------------------------------------------------------------

    def _all(self, now: datetime, watch: Watch | None) -> list[Reminder]:
        pressure = (self._pressure(now, watch), self._cuff(now, watch)) if self.is_on else ()
        return [r for r in (*pressure, self._circle.silent_device.reminder()) if r]

    def to_measure(self) -> tuple[engine.ToMeasure, ...]:
        """What the engine may send a notification about. Once the watch has stopped measuring, the home screen alone says so: every day
        a sound would be too much. One about a device takes no place while the phone may be off."""
        now = self._now()
        watch = self.watch()
        return tuple(engine.ToMeasure(r.about or r.id, r.title, r.detail, r.due, "device" if r.kind == DEVICE else "measure") for r in self._all(now, watch)
                     if r.state == "open" and not (r.kind == CUFF and now.date() > watch.due)
                     and not (r.kind == DEVICE and not self._circle.is_in_touch))

    def for_phone(self) -> dict:
        """`on`: whether anything about blood pressure may ever show, for the app to offer its place on the home screen. `reminders`: what to show now, until
        `until`; from `step` 2 on also as a notification. `sound`: a name for the sound to make with it, once; null for none."""
        now = self._now()
        midnight = datetime.combine(now.date() + timedelta(days=1), time(), now.tzinfo)
        watch = self.watch()
        there = self._all(now, watch)
        sent = {key: datetime.fromisoformat(at) for key, at in self._circle._sent("key, created_utc", "kind IN ('measure', 'device') AND created_utc > ?",
                                                                                (utc_text(now - timedelta(days=1)),))} if there else {}
        reminders = []
        for r in there:
            about = r.about or r.id
            sound = f"{engine.MEASURE_SOUND}{now.date()}:{about}"
            loud = r.state == "open" and sound in sent and now - sent[sound] < SOUND_KEPT and not self.is_quiet
            step = SOUND_STEP if sound in sent else LOCK_SCREEN_STEP if f"{engine.MEASURE_SHOWN}{about}" in sent else HOME_SCREEN_STEP
            reminders.append({"id": r.id, "title": r.title, "detail": r.detail, "state": r.state, "button": r.button, "page": r.page,
                              "can_skip": r.can_skip, "app": r.app, "later": r.later, "plain": r.is_plain,
                              "if_tapped": r.if_tapped and dict(zip(("title", "detail"), r.if_tapped)), "step": step, "sound": sound if loud else None, "until": utc_text(r.until or midnight)})
        return {"on": self.is_on and (bool(self._setting()[0]) or watch is not None), "reminders": reminders}

    def look(self) -> None:
        """Tells the phone to ask again if there is something else to show."""
        there = self.for_phone()
        if there != self._told:
            self._told = there
            self._circle.medication.changed()


def day_month(day: date) -> str:
    return f"{day.day} {day:%B}"


def _when(at: datetime, now: datetime) -> str:
    """"tomorrow, 9 am"."""
    days = (at.date() - now.date()).days
    return f"{ {0: 'today', 1: 'tomorrow'}.get(days) or medicines.DAYS[at.weekday()]}, {clock(f'{at:%H:%M}')}"
