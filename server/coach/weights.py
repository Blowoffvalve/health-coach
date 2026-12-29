"""The owner's weights: typed in, or sent by a scale or watch through Health Connect (#165). Both are kept, and the newest is the
current weight, whichever it is. A synced one is a health record like any other, so the phone corrects and deletes it, and never a typed one."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from coach.schema import utc_text

# The weights that count, in kg (the profile's bounds). Typing in another is refused. One a device sent stays a health record and is left out
# here: a scale also weighs bags and children, and refusing the upload would hold back everything after it.
WEIGHT_KG = (35, 300)


@dataclass(frozen=True)
class Weight:
    """`at`: on the clock where it was measured. `source`: the app a device's came from; None: typed in."""
    id: str
    at: datetime
    kg: float
    source: str | None = None


class Weights:
    def __init__(self, circle, clock):
        """`circle`: its CircleCoach."""
        self._circle, self._data, self._clock = circle, circle.data, clock

    def between(self, since: datetime | None = None, until: datetime | None = None) -> list[Weight]:
        """Those measured from `since` until `until`, oldest first."""
        return self._found(since, until)

    def current(self) -> float | None:
        """The newest in kg, by when it was measured; of two typed in for one time, the one given last."""
        newest = self._found(newest_only=True)
        return newest[-1].kg if newest else None

    def find(self, typed: str) -> Weight:
        """One that was typed in."""
        measured, offset, kg = self._data.row("weight", "measured_utc, measured_offset, weight_kg", "id = ?", (typed,))
        return Weight(typed, self._local(measured, offset), kg)

    def type_in(self, weight_id: str, measured: datetime, kg: float) -> None:
        """Stores one, once: a retry with the same id changes nothing."""
        self._data.add("weight", "IGNORE", id=weight_id, measured_utc=utc_text(measured), measured_offset=int(measured.utcoffset().total_seconds()),
                       weight_kg=float(kg), created_at=utc_text(self._clock()))

    def _found(self, since: datetime | None = None, until: datetime | None = None, newest_only: bool = False) -> list[Weight]:
        span = (utc_text(since) if since else "", utc_text(until) if until else "~")
        down, most = (" DESC", " LIMIT 1") if newest_only else ("", "")
        with self._data.transaction():
            typed = self._data.rows("weight", "id, measured_utc, measured_offset, weight_kg", "measured_utc >= ? AND measured_utc < ?", span,
                                    f"ORDER BY measured_utc{down}, created_at{down}, rowid{down}{most}")
            # A device whose clock is ahead would otherwise be the newest until that day comes.
            sent = self._data.rows("health_record", "key, start_utc, start_offset, value, source",
                                   "type = 'weight' AND start_utc >= ? AND start_utc < ? AND start_utc <= ? AND value BETWEEN ? AND ?",
                                   (*span, utc_text(self._clock()), *WEIGHT_KG), f"ORDER BY start_utc{down}{most}")
        found = [Weight(key, self._local(at, offset), kg, source) for key, at, offset, kg, source in sent]
        # Sorting keeps the order of two at one time, so a typed one counts over a synced one.
        return sorted([*found, *(Weight(i, self._local(at, offset), kg) for i, at, offset, kg in typed)], key=lambda w: w.at)

    def _local(self, utc: str, offset: int | None) -> datetime:
        """A record may come without an offset: then where the owner is now."""
        return datetime.fromisoformat(utc).astimezone(self._circle.zone if offset is None else timezone(timedelta(seconds=offset)))
