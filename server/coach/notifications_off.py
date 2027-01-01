"""That notifications are off on the owner's phone (#267), for their caregivers: the owner finds out only when they open the app. Nobody is
sent anything, as the phone still works and a missed medicine alerts caregivers anyway. The pages are in `coach/notifications_off_pages.py`."""
from datetime import datetime

from coach.medicines import PHONE_SILENT


class NotificationsOff:
    def __init__(self, circle, store):
        """`circle`: its CircleCoach."""
        self._circle, self._data, self._store = circle, circle.data, store

    @property
    def shows(self) -> bool:
        """Whether caregivers are told: there is a reminder that can't show, and the phone is in touch. While it isn't, something else is
        wrong, and medicine reminders still come: after a day, that it is offline has a card of its own (`coach/alerts.py`)."""
        report = self._store.phone_report(self._data.circle_id)
        if report is None or report.can_notify or not self._data.agreed or self._circle.alerts.is_phone_offline:
            return False
        # A report counts by itself: after a restart it may be all there is from a phone that can read no health data.
        heard = max(filter(None, (datetime.fromisoformat(report.reported_at), self._circle.heard_at())))
        return self._circle.clock() - heard < PHONE_SILENT and self._has_reminder()

    def _has_reminder(self) -> bool:
        """Whether one that can be switched off is on, with something to remind of. Not the one about a silent watch or band, which can't be."""
        there, on = self._circle, self._circle._modules_on()
        return ("weigh_in" in on
                or "meals" in on and bool(there._meal_windows())
                or "walk" in on and bool(there._walk_times())
                or "sleep" in on and there._sleep_settings()["bedtime"] is not None
                or "blood_pressure" in on and there.measuring.reminders()["on"]
                or "medication" in on and any(not m.is_paused for m in there.medication.confirmed()))

    # Who said OK to the card -------------------------------------------------------------

    def shows_card(self, reader: int) -> bool:
        """Whether a caregiver still has the card, and the line in their summary."""
        return self.shows and self._data.row("notifications_off_dismissed", "1", "person_id = ?", (reader,)) is None

    def dismiss(self, reader: int) -> None:
        """From an old page, it may come after the phone said that notifications are on: then it mustn't hide the next time they are off."""
        with self._data.transaction():
            report = self._store.phone_report(self._data.circle_id)
            if report and not report.can_notify:
                self._data.add("notifications_off_dismissed", "IGNORE", person_id=reader)

    def is_over(self) -> None:
        """The phone says that notifications are on: the next time they are off, everyone has the card again."""
        self._data.remove("notifications_off_dismissed")
