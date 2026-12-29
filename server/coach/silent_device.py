"""A watch or band that stops sending (#166): the owner's reminder, and the line caregivers see. No app can make a watch sync, but opening
the one it syncs with may bring the readings in.

The reminder takes the steps of one to measure blood pressure (`coach/measuring.py`), once a day, for at most DAYS in one silence. The
silence ends with a reading that isn't AFTER old itself. While the owner's phone isn't in touch nothing is said: it may just be off."""
from datetime import datetime, time, timedelta

from coach import engine, medicines
from coach.changes import clock
from coach.devices import SYNCS_WITH, Newest
from coach.measuring import DEVICE, SHOWN_DONE, Reminder
from coach.schema import utc_text

# So long after the newest reading the owner is reminded, and caregivers see the line.
AFTER, CAREGIVERS_AFTER = timedelta(hours=12), timedelta(hours=24)
DAYS = 3
# On the later days it comes from this time on.
NEXT_DAYS_FROM = time(9)
# Put off before this, it comes back then: when its sound may be made.
EVENING = engine.MEASURE_SOUND_FROM


class SilentDevice:
    def __init__(self, circle):
        """`circle`: its CircleCoach."""
        self._circle, self._data = circle, circle.data
        # Whether the phone's app can show the reminder. Not kept: after a restart its next sync says so again.
        self._is_shown = False

    def _now(self) -> datetime:
        """On the owner's clock."""
        return self._circle.clock().astimezone(self._circle.zone)

    def outage(self, lasting: timedelta = AFTER) -> Newest | None:
        """The newest reading, if none has come for that long; None for someone without a watch or band. While coach was off nothing
        was stored, so then it counts from when it was turned on again."""
        newest = self._circle.devices.newest_reading()
        if newest is None:
            return None
        since = max([newest.at] + [on for _, on in self._circle.turning_off.said() if on])
        return newest if self._circle.clock() - since >= lasting else None

    # The owner's reminder ----------------------------------------------------------------

    def shows(self, kinds: list[str]) -> None:
        """What the phone's app says it can show. An older one would open the wrong app."""
        self._is_shown = DEVICE in kinds

    def tick(self) -> None:
        """Starts today's reminder once it is due, and notes that a silence is over."""
        now = self._now()
        with self._data.transaction():
            days, last = self._data.row("device_reminder", "days, local_date") or (0, "")
            if self.outage() is None:
                if days:
                    # The day stays: at most one a day.
                    self._data.change("device_reminder", {"days": 0})
            elif (self._is_shown and self._circle.is_in_touch and not self._circle.is_quiet(now) and days < DAYS and last < f"{now:%Y-%m-%d}"
                  and not (days and now.time() < NEXT_DAYS_FROM)):
                self._data.add("device_reminder", "REPLACE", days=days + 1, local_date=f"{now:%Y-%m-%d}", shown_from=utc_text(now), put_off_at=None)

    def reminder(self) -> Reminder | None:
        """Today's, once it has started; put off, only for a while."""
        now, device = self._now(), self.outage()
        row = self._data.row("device_reminder", "days, shown_from, put_off_at", "local_date = ? AND days > 0", (f"{now:%Y-%m-%d}",))
        if row is None or device is None:
            return None
        nth, shown_from, put_off = row[0], datetime.fromisoformat(row[1]).astimezone(now.tzinfo), row[2] and datetime.fromisoformat(row[2]).astimezone(now.tzinfo)
        if shown_from.date() != now.date():
            return None  # they flew west, and the day it was for comes again
        at = (put_off or now).time()
        comes_back = at < EVENING and not self._circle.medication.quiet_among([f"{EVENING:%H:%M}"])
        if put_off and comes_back and now.time() >= EVENING:
            put_off, comes_back = None, False
        what, app = _what(device), SYNCS_WITH.get(device.source)
        asks = (f"Your {what} isn't sending readings", f"The last one was {_last(device.at, now)}. Put the {what} on and check that it's charged."
                + (f" If that doesn't help, open {app.name}." if app else ""))
        put_away = (("We'll remind you this evening" if comes_back else "We'll remind you tomorrow", f"If your {what} sends readings before then, we won't.")
                    if comes_back or nth < DAYS else ("Closed", f"We won't remind you again until your {what} has sent readings and stopped again."))
        # Another one in the evening: an answer from before then, which the phone could only send later, isn't about it.
        day = f"{now:%Y-%m-%d}"
        # What promises the evening goes then, also on a phone without a connection.
        until = datetime.combine(now.date(), EVENING, now.tzinfo) if comes_back else None
        there = dict(until=until, kind=DEVICE, at=f"{day}-evening" if now.time() >= EVENING else day, about=f"{DEVICE}-{day}", due=shown_from, can_skip=True, is_plain=True)
        if put_off:
            return Reminder(title=put_away[0], detail=put_away[1], state="skipped", if_tapped=asks, **there) if now - put_off <= SHOWN_DONE else None
        return Reminder(title=asks[0], detail=asks[1], state="open", button=f"Open {app.name}" if app else None, app=app.screen if app else None,
                        later="Remind me later" if comes_back else "Remind me tomorrow" if nth < DAYS else "Close", if_tapped=put_away, **there)

    def put_off(self, reminder: str, is_off: bool) -> None:
        """The owner puts it off, or takes that back. One about something else, or from before the evening, is let go."""
        there = self.reminder()
        if there and there.id == reminder and is_off == (there.state == "open"):
            self._data.change("device_reminder", {"put_off_at": utc_text(self._now()) if is_off else None})

    # Caregivers ---------------------------------------------------------------------------

    def line(self, whose: str) -> tuple[str, str] | None:
        """What a caregiver sees, who calls the owner `whose`: that it isn't sending, and since when. Its day is named when it is read
        (`medicines.with_days`)."""
        device = self.outage(CAREGIVERS_AFTER)
        if device is None or not self._circle.is_in_touch:
            return None
        at = device.at.astimezone(self._circle.zone)
        return (f"{whose}’s {_what(device)} isn’t sending readings",
                f"The last one was {medicines.stored_day(at.date(), on=True)} at {clock(f'{at:%H:%M}')}.")


def _what(device: Newest) -> str:
    return device.type if device.type in ("watch", "band") else "watch or band"


def _last(at: datetime, now: datetime) -> str:
    """"at 9 pm yesterday", "on Monday at 9 pm"."""
    at = at.astimezone(now.tzinfo)
    day, hour = medicines.day_name(at.date(), now.date(), on=True), clock(f"{at:%H:%M}")
    return f"at {hour} {day}" if (now.date() - at.date()).days < 2 else f"{day} at {hour}"
