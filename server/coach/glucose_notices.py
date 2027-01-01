"""Tells the caregivers who chose it about the owner's glucose (#327): the same two things as the owner (`engine.clinician_flags`), a low that
isn't from lying on the sensor, and repeated very high readings. It is a notice, never an alert: nobody says they'll check, and it says nothing
about what a reading means (ADR 0000).

Each is a `notification` per caregiver, a card on "Your people" until they tap OK, and a message of kind 'alert' beside it that only says there
is something to see (ADR 0008). That one waits for their quiet hours to end, unless they chose "wake me" for this owner and the reading is less
than FRESH old. It goes by the reading's age, never by which sensor it came from.

A low is told once, however long it lasts, and lows less than SAME_LOW apart are one. Very high readings are told once a day, counted from the
reading the card began with. Until they tap OK, the card goes on with the readings that come in. Sleep can arrive after a low was told: if it
shows that the low came from lying on the sensor, the card and a message that hasn't gone are taken back."""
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
    """One reading, on the owner's clock, and when it first arrived."""
    time: datetime
    mgdl: float
    at: datetime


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
            readings = self._readings(now)
            (lows, lying), high = self._lows(readings, now), _very_high(readings, now)
            for person in readers:
                self._take_back(person, lows, lying)
                for low in lows:
                    if low[-1].time >= now - engine.FLAG_LOOKBACK:
                        self._tell_low(person, low, now)
                if high:
                    self._tell_high(person, high, now)

    def stop(self) -> None:
        """The owner is turning off coach: nobody sees their readings any more."""
        self._take_away(())

    def _take_away(self, but_from) -> None:
        """The cards of everyone else. What they were told of isn't told again."""
        for person in {p for (p,) in self._data.rows("notification", "recipient_id", UNREAD)} - set(but_from):
            self._data.change("notification", {"delivered_utc": utc_text(self._server.clock())}, f"{UNREAD} AND recipient_id = ?", (person,))

    def _take_back(self, person: int, lows: list[list[Arrived]], lying: list[list[Arrived]]) -> None:
        """The unread cards about a low that turned out to be from lying on the sensor, with their messages. They are forgotten rather than
        marked as read, so if it was a real one after all, they are told."""
        for i, key in self._data.rows("notification", "id, key", f"{UNREAD} AND kind = ? AND recipient_id = ?", (GLUCOSE_LOW, person)):
            at = _began(key)
            if any(low[0].time <= at <= low[-1].time for low in lying) and not any(_is_same_low(low, at) for low in lows):
                self._data.remove("notification", "id = ? OR (key = ? AND recipient_id = ?)", (i, f"alert:{key}", person))

    # What there is to tell ----------------------------------------------------------------

    def _readings(self, now: datetime) -> list[Arrived]:
        """One source's, the same one as for the owner, oldest first."""
        rows = self._data.rows("health_record", "start_utc, value, source, received_at", "type = 'blood_glucose' AND start_utc >= ? AND start_utc <= ?",
                               (utc_text(now - engine.FASTING_LOOKBACK), utc_text(now)))
        arrived = {(datetime.fromisoformat(at), source): received for at, _, source, received in rows}
        there = engine.one_source([engine.GlucoseReading(datetime.fromisoformat(at), value, source) for at, value, source, _ in rows])
        return [Arrived(r.at.astimezone(now.tzinfo), r.mg_dl, datetime.fromisoformat(arrived[r.at, r.source]).astimezone(now.tzinfo))
                for r in there]

    def _lows(self, readings: list[Arrived], now: datetime) -> tuple[list[list[Arrived]], list[list[Arrived]]]:
        """(the lows, those close together as one; those from lying on the sensor). Also older ones than are told, so that one doesn't look
        like another once its beginning is that old."""
        lows = engine.lows(readings)
        if not lows:
            return [], []
        set_times = self._circle._sleep_settings()
        window = (engine.SleepWindow(time.fromisoformat(set_times["bedtime"]), time.fromisoformat(set_times["wake"]))
                  if set_times["bedtime"] else None)
        sleep = engine.spans([engine.SleepSession(datetime.fromisoformat(a), datetime.fromisoformat(b))
                              for a, b in self._circle._sleep_between(readings[0].time, now)])
        joined, lying = [], []
        for low in lows:
            if engine.is_compression(readings, sleep, window, low):
                lying.append(low)
            elif window is None and self._may_be_asleep(readings, low, now):
                continue
            elif joined and low[0].time - joined[-1][-1].time < SAME_LOW:
                joined[-1] += low
            else:
                joined.append(list(low))
        return joined, lying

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

    def _tell_low(self, person: int, low: list[Arrived], now: datetime) -> None:
        """Names its lowest reading, of the last FRESH while there are any: what it is now comes before what it was."""
        named = min([r for r in low if now - r.time < FRESH] or low, key=lambda r: r.mgdl)
        told = self._told(person, GLUCOSE_LOW, lambda at: _is_same_low(low, at))
        self._keep(person, GLUCOSE_LOW, told, named, {}, now)

    def _tell_high(self, person: int, high: list[Arrived], now: datetime) -> None:
        told = self._told(person, GLUCOSE_HIGH, lambda at: abs(high[-1].time - at) < DAY)
        self._keep(person, GLUCOSE_HIGH, told, high[-1], {"times": len(high)}, now)

    def _told(self, person: int, kind: str, is_same) -> tuple[int, bool] | None:
        """What they were already told of this, by the time of the reading it began with: (its id, whether it is still on their page)."""
        rows = self._data.rows("notification", "id, key, delivered_utc", "kind = ? AND recipient_id = ?", (kind, person), "ORDER BY id DESC")
        return next(((i, read is None) for i, key, read in rows if is_same(_began(key))), None)

    def _keep(self, person: int, kind: str, told: tuple[int, bool] | None, named: Arrived, more: dict, now: datetime) -> None:
        facts = json.dumps({"at": utc_text(named.time), "mg_dl": named.mgdl, "arrived_at": utc_text(named.at), **more})
        if told:
            there, is_unread = told
            if is_unread:
                self._data.change("notification", {"body": facts}, "id = ?", (there,))
            return
        key = f"{kind}:{utc_text(named.time)}"
        sent = {"recipient_id": person, "status": "sent", "title": TITLE, "screen": "home", "created_utc": utc_text(now),
                "local_date": now.date().isoformat()}
        self._data.add("notification", kind=kind, key=key, body=facts, expires_utc=utc_text(now + NOTICE_KEPT), **sent)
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


def _very_high(readings: list[Arrived], now: datetime) -> list[Arrived]:
    """The very high readings of the day up to the latest, if that is one to tell of and not the only one."""
    high = [r for r in readings if r.mgdl > engine.HIGH_MG_DL]
    if not high or high[-1].time < now - engine.FLAG_LOOKBACK:
        return []
    day = [r for r in high if high[-1].time - r.time < DAY]
    return day if len(day) >= engine.HIGH_REPEATS else []
