"""One circle's owner turning off coach, and turning it back on within OFF_KEPT (#76). After that the scheduler deletes the circle
(`Store.delete_circle`).

Off, the required consent is withdrawn, so every route, page and rule that waits for it stops as it does before an owner has
agreed, and no caregiver has a role in the circle (`Store.roles`). Nothing is deleted, so turning it back on needs only a new
yes, and the medicines to start from then."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from coach import consent, engine
from coach.errors import ApiError
from coach.schema import utc_text
from coach.store import OFF_KEPT

# How long before the data is deleted the owner is told, once.
TELL_BEFORE = timedelta(days=3)


class TurningOff:
    def __init__(self, circle, server):
        """`circle`: its CircleCoach; `server`: the Coach."""
        self._circle, self._data, self._server, self._store = circle, circle.data, server, server.store

    @property
    def since(self) -> datetime | None:
        """Since when coach is off; None if it is on."""
        return self._store.off_since(self._data.circle_id)

    def _deleted_on(self, since: datetime):
        """The day the data is deleted, where the owner is."""
        return (since + OFF_KEPT).astimezone(ZoneInfo(self._data.time_zone)).date()

    @property
    def deleted_on(self):
        since = self.since
        return self._deleted_on(since) if since else None

    def state(self) -> dict:
        """For the owner's app. `turned_off`: null while coach is on. `days_off`: since when it was off and for how
        many minutes, while the owner hasn't said whether to add those days. `recount`: whether medicines have a count from before."""
        with self._data.transaction():
            off, asked = self.deleted_on, self._unanswered()
            return {"turned_off": {"deleted_on": off.isoformat()} if off else None,
                    "days_off": None if off or not asked else {
                        "from": min(at for at, _ in asked).isoformat(),
                        "minutes": int(sum((on - at for at, on in asked), timedelta()) / timedelta(minutes=1))},
                    "recount": off is None and self._data.agreed and self._circle.medication.is_on
                    and any(m.needs_count for m in self._circle.medication.confirmed())}

    def turn_off(self) -> dict:
        """Twice does nothing more."""
        with self._data.transaction():
            if self.since is None:
                if not self._data.agreed:
                    raise ApiError(409, "there is nothing to turn off yet")
                now = self._server.clock()
                # What was due up to now is settled, and nobody is asked or told about it any more.
                self._circle.medication.stop()
                self._circle.alerts.stop()
                self._circle.glucose_notices.stop()
                # A message the phone hasn't had yet isn't sent now, nor when coach is back on.
                self._data.change("notification", {"expires_utc": utc_text(now)}, "status = 'sent' AND recipient_id = ?"
                                  " AND delivered_utc IS NULL AND expires_utc > ?", (self._data.owner_id, utc_text(now)))
                self._store.forget_invitations(self._data.circle_id)
                self._data.add("time_off", off_at=utc_text(now))
                self._data.change("consent", {"withdrawn_at": utc_text(now)}, "asked_about = ? AND agreed = 1 AND withdrawn_at IS NULL",
                                  (consent.CLOUD_AND_CIRCLE,))
                self._server.access.turned_off(self._data.circle_id)
        return self.state()

    def turn_on(self) -> dict:
        """Everything as it was. Twice does nothing more."""
        with self._data.transaction():
            if self.since is not None:
                now = utc_text(self._server.clock())
                self._data.change("time_off", {"on_at": now}, "on_at IS NULL")
                # The same yes as before, to the same text.
                version, present = self._data.row("consent", "text_version, who_was_present", "asked_about = ? AND agreed = 1",
                                                  (consent.CLOUD_AND_CIRCLE,), "ORDER BY id DESC LIMIT 1")
                self._data.add("consent", asked_about=consent.CLOUD_AND_CIRCLE, agreed=1, text_version=version, answered_at=now,
                               who_was_present=present)
                self._data.remove("notification", "kind = 'deletion'")
                self._circle.medication.start_again()
                self._server.access.turned_on(self._data.circle_id)
        return self.state()

    def _unanswered(self) -> list[tuple[datetime, datetime]]:
        return [(datetime.fromisoformat(off), datetime.fromisoformat(on)) for off, on in self._data.rows(
            "time_off", "off_at, on_at", "on_at IS NOT NULL AND add_days IS NULL")]

    def add_days(self, payload: dict) -> dict:
        """Whether to add what the phone still has from the days coach was off. The app sends it again after a yes."""
        if not isinstance(payload.get("add"), bool):
            raise ApiError(400, "add must be true or false")
        self._data.change("time_off", {"add_days": int(payload["add"])}, "on_at IS NOT NULL AND add_days IS NULL")
        return self.state()

    def without_days_off(self, records: list[dict]) -> list[dict]:
        """The health records that may be stored: none that reaches into a time coach was off, unless the owner asked for it."""
        off = self._data.rows("time_off", "off_at, on_at", "on_at IS NOT NULL AND add_days IS NOT 1")
        return [r for r in records if not any(r["start_utc"] < on and (r["start_utc"] >= at or (r["end_utc"] or "") > at) for at, on in off)]

    def said(self) -> list[tuple[datetime, datetime | None]]:
        """The times coach was off, oldest first, whose days aren't in the data."""
        return [(datetime.fromisoformat(off), datetime.fromisoformat(on) if on else None) for off, on in self._data.rows(
            "time_off", "off_at, on_at", "add_days IS NOT 1", then="ORDER BY off_at")]

    def tick(self) -> list[dict]:
        """While it is off: tells the owner, once, that the data is about to be deleted. Nothing else is sent."""
        since = self.since
        if since is None or self._server.clock() < since + OFF_KEPT - TELL_BEFORE:
            return []
        sent = self._circle.send_as_written(engine.Candidate(
            "deletion", f"deletion:{utc_text(since)}", f"Your data will be deleted on {self._deleted_on(since):%A}",
            "Open the app to save a copy or to turn coach back on."))
        return [sent] if sent else []
