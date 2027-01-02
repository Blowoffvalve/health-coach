"""Tells the caregivers who chose it about the owner's glucose (#327): the same two things as the owner (`engine.clinician_flags`), a low that
isn't from lying on the sensor, and repeated very high readings. It is a notice, never an alert: nobody says they'll check, and it says nothing
about what a reading means (ADR 0000).

Each is a `notification` per caregiver, a card on "Your people" until they tap OK, and a message of kind 'alert' beside it that only says there
is something to see (ADR 0008). That one waits for their quiet hours to end, unless they chose "wake me" for this owner and the reading is less
than FRESH old. It goes by the reading's age, never by which sensor it came from.

A low is told once, however long it lasts, and lows less than SAME_LOW apart are one. Very high readings are told once a day, counted from the
reading the card began with. Until they tap OK, the card goes on with the readings that come in. Once what is stored no
longer holds what it tells of, the card and a message that hasn't gone are taken back: the readings were deleted or corrected, or sleep that
arrived later shows that a low came from lying on the sensor."""
import json
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from coach import engine
from coach.alerts import BEDTIME, GLUCOSE_HIGH, GLUCOSE_LOW, PAGE_LIFETIME, TITLE
from coach.changes import clock
from coach.first_up import WAKE
from coach.medicines import day_name
from coach.schema import utc_text
from coach.store import NOTICE_KEPT

MODULE = "glucose"
KINDS = (GLUCOSE_LOW, GLUCOSE_HIGH)
FRESH = timedelta(hours=1)
SAME_LOW = timedelta(hours=1)
DAY = timedelta(hours=24)
# A night's sleep that hasn't arrived by now never will.
NIGHT_KNOWN = time(12)
UNREAD = f"kind IN {KINDS} AND delivered_utc IS NULL"


@dataclass(frozen=True)
class Arrived:
    """One reading, on the owner's clock, and when it first arrived. `source`: the app it came from."""
    time: datetime
    mgdl: float
    at: datetime
    source: str


class GlucoseNotices:
    def __init__(self, circle, server):
        """`circle`: its CircleCoach; `server`: the Coach."""
        self._circle, self._data, self._server, self._store = circle, circle.data, server, server.store

    @property
    def is_on(self) -> bool:
        return MODULE in self._circle._modules_on()

    def look(self) -> None:
        """Every minute, as soon as readings arrive, and when someone changed what they want to be told of."""
        readers = [c.person_id for c in self._circle.caregivers() if c.glucose] if self.is_on else []
        with self._data.transaction():
            self._take_away(readers)
            if not readers:
                return
            now = self._server.clock().astimezone(self._circle.zone)
            readings, usual = self._readings(now)
            lows, high = self._lows(usual, now)[0], _very_high(usual)
            since = now - engine.FLAG_LOOKBACK
            for person in readers:
                self._look_again(person, readings, now)
                for low in lows:
                    if low[-1].time >= since and not self._is_told(person, GLUCOSE_LOW, lambda at: _is_same_low(low, at)):
                        self._tell(person, GLUCOSE_LOW, _low_facts(low, now), now)
                if high and high[-1].time >= since and not self._is_told(person, GLUCOSE_HIGH, lambda at: abs(high[-1].time - at) < DAY):
                    self._tell(person, GLUCOSE_HIGH, _high_facts(high), now)

    def stop(self) -> None:
        """The owner is turning off coach: nobody sees their readings any more."""
        self._take_away(())

    def _take_away(self, but_from) -> None:
        """The cards of everyone else. What they were told of isn't told again."""
        for person in {p for (p,) in self._data.rows("notification", "recipient_id", UNREAD)} - set(but_from):
            self._data.change("notification", {"delivered_utc": utc_text(self._server.clock())}, f"{UNREAD} AND recipient_id = ?", (person,))

    def _look_again(self, person: int, readings: dict[str, list[Arrived]], now: datetime) -> None:
        """Brings the unread cards up to date, each from the source it was about, or takes them back. One that is taken back is forgotten rather
        than marked as read, so if it was true after all, they are told."""
        for i, kind, key, body in self._data.rows("notification", "id, kind, key, body", f"{UNREAD} AND recipient_id = ?", (person,)):
            began, theirs = _began(key), readings.get(json.loads(body)["source"], [])
            if began < now - engine.FASTING_LOOKBACK + DAY:
                # Some of its readings may be too old to be looked at: that says nothing about it.
                continue
            if kind == GLUCOSE_LOW:
                lows, unsure = self._lows(theirs, now)
                facts = next((_low_facts(low, now) for low in lows if _is_same_low(low, began)), None)
                if facts is None and any(_is_same_low(low, began) for low in unsure):
                    continue
            else:
                high = _very_high([r for r in theirs if r.time < began + DAY])
                # What is left may be what another card told of, the day before.
                is_its_own = high and (high[-1].time >= began or not self._is_told(person, kind, lambda at: at != began and abs(high[-1].time - at) < DAY))
                facts = _high_facts(high) if is_its_own and high[-1].time > began - DAY else None
            if facts:
                self._data.change("notification", {"body": json.dumps(facts)}, "id = ?", (i,))
            else:
                self._data.remove("notification", "id = ? OR (key = ? AND recipient_id = ?)", (i, f"alert:{key}", person))

    # What there is to tell ----------------------------------------------------------------

    def _readings(self, now: datetime) -> tuple[dict[str, list[Arrived]], list[Arrived]]:
        """(each source's, oldest first; those of the one source the owner is told about)."""
        rows = self._data.rows("health_record", "start_utc, value, source, received_at", "type = 'blood_glucose' AND start_utc >= ? AND start_utc <= ?",
                               (utc_text(now - engine.FASTING_LOOKBACK), utc_text(now)), "ORDER BY start_utc")
        local = lambda at: datetime.fromisoformat(at).astimezone(now.tzinfo)
        by_source = {}
        for at, value, source, received in rows:
            by_source.setdefault(source, []).append(Arrived(local(at), value, local(received), source))
        usual = engine.one_source([engine.GlucoseReading(datetime.fromisoformat(at), value, source) for at, value, source, _ in rows])
        return by_source, by_source[usual[0].source] if usual else []

    def _lows(self, readings: list[Arrived], now: datetime) -> tuple[list[list[Arrived]], list[list[Arrived]]]:
        """(the lows, those close together as one; those of which it can't be told yet). Without those from lying on the sensor. Also older
        ones than are told, so that one doesn't look like another once its beginning is that old."""
        lows = engine.lows(readings)
        if not lows:
            return [], []
        set_times = self._circle._sleep_settings()
        window = (engine.SleepWindow(time.fromisoformat(set_times["bedtime"]), time.fromisoformat(set_times["wake"]))
                  if set_times["bedtime"] else None)
        sleep = engine.spans([engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b))
                              for a, b in self._circle._sleep_between(readings[0].time, now)])
        joined, unsure = [], []
        for low in lows:
            if engine.is_compression(readings, sleep, window, low):
                continue
            elif window is None and self._may_be_asleep(readings, low, now):
                unsure.append(low)
            elif joined and low[0].time - joined[-1][-1].time < SAME_LOW:
                joined[-1] += low
            else:
                joined.append(list(low))
        return joined, unsure

    def _may_be_asleep(self, readings: list[Arrived], low: list[Arrived], now: datetime) -> bool:
        """Whether a low in the night, of an owner with no set sleep times, would be from lying on the sensor if they were asleep, and their
        sleep may still arrive: it does some time after they got up. The owner isn't told of one before that either."""
        start = low[0].time
        if start.time() not in engine.SleepWindow(BEDTIME, WAKE) or not engine.is_fast_and_short(readings, low):
            return False
        morning = start.date() + timedelta(days=1 if start.time() >= BEDTIME else 0)
        up = self._circle.first_up.since(morning)
        return now < datetime.combine(morning, NIGHT_KNOWN, now.tzinfo) and (up is None or now < up + engine.SUMMARY_WAIT)

    # Telling ------------------------------------------------------------------------------

    def _is_told(self, person: int, kind: str, is_same) -> bool:
        """Whether they were already told of this, by the time of the reading a card began with."""
        return any(is_same(_began(key)) for (key,) in self._data.rows("notification", "key", "kind = ? AND recipient_id = ?", (kind, person)))

    def _tell(self, person: int, kind: str, facts: dict, now: datetime) -> None:
        key = f"{kind}:{facts['at']}"
        sent = {"recipient_id": person, "status": "sent", "title": TITLE, "screen": "home", "created_utc": utc_text(now),
                "local_date": now.date().isoformat()}
        self._data.add("notification", kind=kind, key=key, body=json.dumps(facts), expires_utc=utc_text(now + NOTICE_KEPT), **sent)
        # Waits by itself (`is_waiting`), so it can still go at once when a fresher reading comes in.
        self._data.add("notification", kind="alert", key=f"alert:{key}", body="", expires_utc=utc_text(now + PAGE_LIFETIME), **sent)

    def is_waiting(self, key: str, person: int) -> bool:
        """Whether the message about the card with this key is worth sending to `person` now: they haven't said OK, and it is outside their quiet
        hours or may wake them."""
        c, now = self._store.caregiver(self._data.circle_id, person), self._server.clock()
        row = self._data.row("notification", "body", f"{UNREAD} AND key = ? AND recipient_id = ?", (key, person))
        if row is None or c is None or not c.glucose or not self.is_on:
            return False
        is_fresh = now - datetime.fromisoformat(json.loads(row[0])["at"]) < FRESH
        return c.wake_me and is_fresh or not self._store.preferences(person).is_quiet(now)

    # What the card says ---------------------------------------------------------------------

    def said(self, notice: int, reader: int) -> dict:
        """One card, in a caregiver's words as they are now: its `title`, `about` in sentences, and `whose_times` if theirs is another time."""
        kind, body = self._data.row("notification", "kind, body", "id = ?", (notice,))
        facts, apart, whose = json.loads(body), self._circle.apart(reader), self._store.owner_name(self._data.circle_id, reader)
        at, arrived = (datetime.fromisoformat(facts[t]).astimezone(self._circle.zone) for t in ("at", "arrived_at"))
        on = lambda t: f"{clock(f'{t:%H:%M}')} {day_name(t.date(), apart.there.date(), on=True, is_named=apart.is_other_day)}"
        reading, arrival = f"{_shown(facts['mg_dl'], kind)} mg/dL at {on(at)}.", f"{clock(f'{arrived:%H:%M}') if arrived.date() == at.date() else on(arrived)}."
        if kind == GLUCOSE_LOW:
            title, about = f"{whose}’s glucose was under {engine.LOW_MG_DL}", [f"It was {reading}", f"The reading arrived at {arrival}"]
        else:
            times = "twice" if facts["times"] == 2 else f"{facts['times']} times"
            title = f"{whose}’s glucose was over {engine.HIGH_MG_DL} more than once"
            about = [f"It was over {engine.HIGH_MG_DL} {times} {'in the last day' if apart.there - at < DAY else 'within a day'}.",
                     f"The latest was {reading}", f"That reading arrived at {arrival}"]
        return {"title": title, "about": about, "whose_times": None if apart.is_same else f"Days and times are where {whose} is."}


def _began(key: str) -> datetime:
    """When the reading was taken that a card began with, from its key."""
    return datetime.fromisoformat(key.split(":", 1)[1])


def _is_same_low(low: list[Arrived], at: datetime) -> bool:
    """Whether a card that began with a reading taken `at` is about this low. A little wider than the low: a reading can be written again with
    another time."""
    return low[0].time - SAME_LOW < at < low[-1].time + SAME_LOW


def _shown(mg_dl: float, kind: str) -> str:
    """Whole mg/dL, or tenths where that would read as if it weren't past the limit: "69.6", not "70", under 70."""
    limit, past = (engine.LOW_MG_DL, -0.1) if kind == GLUCOSE_LOW else (engine.HIGH_MG_DL, 0.1)
    if round(mg_dl) != limit:
        return f"{mg_dl:.0f}"
    return f"{mg_dl if round(mg_dl, 1) != limit else limit + past:.1f}"


def _facts(reading: Arrived) -> dict:
    """What a card keeps of the reading it names."""
    return {"at": utc_text(reading.time), "mg_dl": reading.mgdl, "arrived_at": utc_text(reading.at), "source": reading.source}


def _low_facts(low: list[Arrived], now: datetime) -> dict:
    """Names its lowest reading, of the last FRESH while there are any: what it is now comes before what it was."""
    return _facts(min([r for r in low if now - r.time < FRESH] or low, key=lambda r: r.mgdl))


def _high_facts(high: list[Arrived]) -> dict:
    return {**_facts(high[-1]), "times": len(high)}


def _very_high(readings: list[Arrived]) -> list[Arrived]:
    """The very high readings of the day up to the latest; none if that is the only one."""
    high = [r for r in readings if r.mgdl > engine.HIGH_MG_DL]
    day = [r for r in high if high[-1].time - r.time < DAY]
    return day if len(day) >= engine.HIGH_REPEATS else []
