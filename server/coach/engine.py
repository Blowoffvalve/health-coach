"""The coach engine: a pure decision function. Given the state and the time, it returns the notifications to send now.

Rules (meal prompts, the weigh-in, walks; later tickets: wind-down, summaries) each look at the state and propose
candidates; `decide` keeps at most DAILY_CAP a day, the higher priority first, and never sends the same key twice.
While the user is asleep it sends nothing: time-bound prompts are dropped for good, summaries are held until wake.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta

DAILY_CAP = 10
# Highest priority first. "test" is the operator's check that delivery works: outside the engine and the cap.
KINDS = ("meal_prompt", "weigh_in", "walk", "wind_down", "summary")
# How long a message is worth delivering: a meal or walk prompt the phone gets hours late is noise, so a phone that
# reconnects after this gets nothing. Summaries keep for a day.
LIFETIME = {
    "meal_prompt": timedelta(hours=1),
    "weigh_in": timedelta(hours=3),
    "walk": timedelta(minutes=30),
    "wind_down": timedelta(hours=1),
    "summary": timedelta(hours=24),
    "test": timedelta(hours=1),
}
# Kinds that wait while the user sleeps and go out at wake. Every other kind is about the moment it was proposed for:
# suppressed while asleep, it is dropped and never sent late.
DEFERRED = ("summary",)


@dataclass(frozen=True)
class Candidate:
    """A notification a rule would like sent. `key` names it uniquely (e.g. "meal_prompt:2026-12-08:lunch"), so a
    rule can propose it on every tick and it still goes out once. `fallback` is the text to use, as (title, body),
    when model-written text fails the tone check; templated text has none."""
    kind: str
    key: str
    title: str
    body: str
    screen: str = "home"
    fallback: tuple[str, str] | None = None


@dataclass(frozen=True)
class MealWindow:
    """One of the user's usual meal times, local to the phone: lunch from 12:00 to 14:00."""
    name: str
    start: time
    end: time


# Sleep detection, from the arrival times measured in ticket 01 (#2):
# Fitbit steps reach Health Connect 0-21 min late and the phone uploads every ~15 min, so steps can reach the server
# ~40 min after they happen. "Recent" has to reach back further than that, or steps would never look recent.
RECENT_STEPS = timedelta(minutes=45)
# Steps in that time that mean the user is up: more than a trip to the bathroom.
UP_STEPS = 100
# Fitbit sends a night in pieces, each a record extending the last, arriving 10-35 min after its end; the last can land
# 1-2 h after the first. Ticket 01: treat the user as awake only once no new record has arrived for ~45 min. Counted
# from the session's end (a record's arrival time moves whenever Fitbit rewrites it hours later), that is 35 + 45 min:
# SLEEP_SETTLE, whatever the steps say. After that, asleep until they are up (UP_STEPS), for at most SLEEP_PIECES: past
# that, someone sitting still at a desk is awake (a departure from "and steps have resumed", which alone could keep a
# sedentary morning quiet all day).
SLEEP_SETTLE = timedelta(minutes=80)
SLEEP_PIECES = timedelta(hours=2)

# The weigh-in asks once the user is awake after a night: a sleep session at least NIGHT long ending today, or (sessions
# land late) steps after the usual wake time. It asks only within WEIGH_IN_WINDOW of waking: past that it's no longer
# the morning weigh-in. A shorter session is a nap and doesn't count as waking for the day.
NIGHT = timedelta(hours=3)
WEIGH_IN_WINDOW = timedelta(hours=4)
# Walks: after a meal, from WALK_FROM (time to finish eating) until WALK_WITHIN, when the calendars leave at least
# WALK_GAP free from now. A walk covers every meal eaten in the WALK_WITHIN after it (a dessert logged on its own).
WALK_FROM = timedelta(minutes=15)
WALK_WITHIN = timedelta(minutes=60)
WALK_GAP = timedelta(minutes=15)
# The "have you eaten?" prompt waits out a meeting for a gap at least this long.
MEAL_GAP = timedelta(minutes=15)
# How far back the state's sleep sessions and steps reach: far enough for sleep detection and for the weigh-in.
LOOKBACK = max(SLEEP_PIECES, WEIGH_IN_WINDOW)


@dataclass(frozen=True)
class SleepWindow:
    """The user's usual night, local to the phone: from bedtime to wake time, across midnight when bedtime is later."""
    bedtime: time
    wake: time

    def __contains__(self, t: time) -> bool:
        if self.bedtime < self.wake:
            return self.bedtime <= t < self.wake
        return t >= self.bedtime or t < self.wake


@dataclass(frozen=True)
class StepRecord:
    """Steps counted from `start` to `end` (aware datetimes) by one source app."""
    start: datetime
    end: datetime
    count: float
    source: str


@dataclass(frozen=True)
class Busy:
    """A stretch the calendars say the user is busy, `start` to `end` (aware datetimes)."""
    start: datetime
    end: datetime


def merge_busy(blocks) -> tuple[Busy, ...]:
    """Busy blocks sorted, with those that overlap or touch (from two calendars, or back-to-back meetings) joined."""
    out = []
    for b in sorted(blocks, key=lambda b: b.start):
        if out and b.start <= out[-1].end:
            out[-1] = Busy(out[-1].start, max(out[-1].end, b.end))
        else:
            out.append(b)
    return tuple(out)


@dataclass(frozen=True)
class RecentMeal:
    """A logged meal (its id) and when it was eaten (aware)."""
    id: str
    eaten: datetime


@dataclass(frozen=True)
class SleepSession:
    """A sleep session from Fitbit, `start` to `end` (aware datetimes)."""
    start: datetime
    end: datetime


@dataclass(frozen=True)
class State:
    """What the rules and the cap look at. `now` is local to the phone's zone. `sent_today` lists the kinds sent so
    far on the phone's day (test messages aside); `sent_keys` the keys sent today and yesterday. `meal_windows` are
    the user's usual meal times; `meals_today` when today's logged meals were eaten, each local to where it was eaten.
    `held` are summaries put off while the user slept, already through the tone check; their keys are in `sent_keys`
    too, as are those of prompts dropped while asleep. `sleep_window` is the user's usual night; `sleep_sessions` the
    sleep sessions running or ended within LOOKBACK; `recent_steps` the step records ending within LOOKBACK.
    `weighed_today`: whether the user has logged a weight measured today. `unlocks`: when the phone's screen was
    unlocked, within LOOKBACK. `busy`: when the calendars say the user is busy, merged, from yesterday on; None when
    no calendar has been read, so nothing is known. `no_calendars`: the user has said they don't use one. `recent_meals`: the meals eaten within WALK_WITHIN; `walks_sent` when walk prompts went out, within the last day."""
    now: datetime
    sent_today: tuple[str, ...]
    sent_keys: frozenset[str]
    meal_windows: tuple[MealWindow, ...] = ()
    meals_today: tuple[datetime, ...] = ()
    sleep_window: SleepWindow | None = None
    held: tuple[Candidate, ...] = ()
    sleep_sessions: tuple[SleepSession, ...] = ()
    recent_steps: tuple[StepRecord, ...] = ()
    weighed_today: bool = False
    unlocks: tuple[datetime, ...] = ()
    busy: tuple[Busy, ...] | None = None
    no_calendars: bool = False
    recent_meals: tuple[RecentMeal, ...] = ()
    walks_sent: tuple[datetime, ...] = ()


def steps_since(state: State, since: datetime) -> float:
    """Steps from `since` to now, by the busiest source (Fitbit and the phone both count, so adding would double).
    A record that straddles `since` counts for the part after it."""
    by_source = {}
    for r in state.recent_steps:
        after = (min(r.end, state.now) - max(r.start, since)).total_seconds()
        if after > 0:
            by_source[r.source] = by_source.get(r.source, 0) + r.count * after / (r.end - r.start).total_seconds()
    return max(by_source.values(), default=0)


def asleep(state: State) -> bool:
    """Whether the user is asleep now: inside a sleep session, or (because sessions land late) inside their usual
    sleep window with no recent steps. A session that has ended still counts while its next piece may be on the way:
    for SLEEP_SETTLE, then until the user is up, for at most SLEEP_PIECES."""
    for session in state.sleep_sessions:
        if session.start <= state.now < session.end + SLEEP_SETTLE:
            return True
        if state.now < session.end + SLEEP_PIECES and steps_since(state, session.end) < UP_STEPS:
            return True
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return steps_since(state, state.now - RECENT_STEPS) < UP_STEPS
    return False


def meal_prompt(state: State) -> list[Candidate]:
    """"Have you eaten?" once per meal window, unless a meal eaten in the window is logged, from `meal_prompt_time`
    until the window ends. Tapping it opens the camera."""
    for w in state.meal_windows:
        if any(w.start <= meal.time() < w.end for meal in state.meals_today):
            continue
        start = datetime.combine(state.now.date(), w.start, state.now.tzinfo)
        end = datetime.combine(state.now.date(), w.end, state.now.tzinfo)
        if meal_prompt_time(state, start, end) <= state.now < end:
            return [Candidate("meal_prompt", f"meal_prompt:{state.now.date()}:{w.name.casefold()}", "Have you eaten?",
                              f"If {w.name} has happened, tap to photograph your plate and see what's left for today.",
                              "camera")]
    return []


def meal_prompt_time(state: State, start: datetime, end: datetime) -> datetime:
    """When the prompt for a meal window from `start` to `end` goes, so it doesn't land mid-meeting. Its own time is
    halfway, if the calendars leave MEAL_GAP free then; else the first moment after halfway that does (a meeting's
    end); else, with meetings from halfway to the end, the last moment before halfway that does; else (or with no
    calendar data) halfway."""
    halfway = start + (end - start) / 2
    if state.busy is None:
        return halfway
    for at in [halfway] + sorted(b.end for b in state.busy if halfway < b.end < end):
        if has_room(state, at, MEAL_GAP):
            return at
    # Each free stretch's last moment with MEAL_GAP left: MEAL_GAP before a meeting starts.
    for at in sorted((b.start - MEAL_GAP for b in state.busy), reverse=True):
        if start <= at < halfway and has_room(state, at, MEAL_GAP):
            return at
    return halfway


def woke(state: State) -> datetime | None:
    """When the user last woke today, if they have: the end of a night of sleep (a session at least NIGHT long, ended
    today), or, as sessions land late (or never come, the Fitbit charging overnight), the usual wake time once steps
    since it, or the phone unlocked since it, show them up. The later wins: a first piece of the night that ended at
    01:30 isn't the morning once the user is up after the usual wake time."""
    today = state.now.date()
    woken = [s.end for s in state.sleep_sessions
             if s.end - s.start >= NIGHT and s.end <= state.now and s.end.astimezone(state.now.tzinfo).date() == today]
    if state.sleep_window is not None:
        wake = datetime.combine(today, state.sleep_window.wake, state.now.tzinfo)
        if wake <= state.now and (steps_since(state, wake) >= UP_STEPS or any(u >= wake for u in state.unlocks)):
            woken.append(wake)
    return max(woken, default=None)


def weigh_in(state: State) -> list[Candidate]:
    """"Morning weigh-in", once a day, as soon as the user is awake after a night, within WEIGH_IN_WINDOW of waking,
    unless they have already logged today's weight. Not proposed while asleep (proposed then, it would be dropped for
    the day), nor inside the usual sleep window: up in the night between pieces of sleep isn't the morning. Tapping it
    opens weight entry."""
    if state.weighed_today or asleep(state):
        return []
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return []
    at = woke(state)
    if at is None or state.now >= at + WEIGH_IN_WINDOW:
        return []
    return [Candidate("weigh_in", f"weigh_in:{state.now.date()}", "Morning weigh-in",
                      "Step on the scale and type in the number: it keeps today's budget true to you.", "weight")]


def free_until(state: State, at: datetime) -> datetime | None:
    """When the user's free stretch from `at` ends (the next busy block's start); `at` itself if busy then, None if
    nothing later is busy. Only call with calendar data (`state.busy` not None)."""
    for b in state.busy:
        if b.start <= at < b.end:
            return at
        if b.start > at:
            return b.start
    return None


def has_room(state: State, at: datetime, length: timedelta) -> bool:
    """Whether the calendars leave at least `length` free from `at`."""
    until = free_until(state, at)
    return until is None or until - at >= length


def walk(state: State) -> list[Candidate]:
    """"Time for a short walk?" after a logged meal, from WALK_FROM after it was eaten until WALK_WITHIN, only when
    the calendars leave WALK_GAP free from now: never in a meeting. Without calendar data, only if the user has said
    they don't use a calendar (then there are no meetings to avoid). One walk per meal, and a meal eaten within
    WALK_WITHIN of a walk shares it."""
    if state.busy is None:
        if not state.no_calendars:
            return []
    elif not has_room(state, state.now, WALK_GAP):
        return []
    for meal in sorted(state.recent_meals, key=lambda m: m.eaten, reverse=True):
        if not meal.eaten + WALK_FROM <= state.now < meal.eaten + WALK_WITHIN:
            continue
        if any(sent >= meal.eaten - WALK_WITHIN for sent in state.walks_sent):
            continue
        walk = "a 10-15 minute walk now helps your body use that meal."
        if state.busy is None:
            body = walk[0].upper() + walk[1:]
        else:
            until = free_until(state, state.now)
            room = ("Your calendar is clear" if until is None
                    else f"You're free until {until.astimezone(state.now.tzinfo):%H:%M}")
            body = f"{room}: {walk}"
        return [Candidate("walk", f"walk:{meal.id}", "Time for a short walk?", body)]
    return []


# The rules the server runs, in no particular order: `decide` sorts by priority.
RULES = (meal_prompt, weigh_in, walk)


@dataclass(frozen=True)
class Decision:
    """What to do with this tick's proposals: `send` now, `hold` until the user wakes (summaries proposed while
    asleep), `drop` for good (time-bound prompts proposed while asleep)."""
    send: list[Candidate]
    hold: list[Candidate]
    drop: list[Candidate]


def decide(state: State, rules, write=lambda c: c) -> Decision:
    """Every rule's proposals, less any already sent, held or dropped, as `write` puts them (the tone check: None drops
    a proposal before it can take a place).

    Awake: the held summaries and the proposals, highest priority first, as many as the day's cap still allows, are
    sent. A proposal that misses out is not queued: its rule proposes it again on a later tick if it still applies; a
    held summary that misses out stays held. Asleep: nothing is sent; summaries are held, everything else dropped."""
    new, keys = [], set()
    for rule in rules:
        for c in rule(state):
            if c.kind not in KINDS or c.key in state.sent_keys or c.key in keys:
                continue
            keys.add(c.key)
            new.append(c)
    if asleep(state):
        return Decision([], [w for c in new if c.kind in DEFERRED and (w := write(c)) is not None],
                        [c for c in new if c.kind not in DEFERRED])
    proposed = list(state.held) + [w for c in new if (w := write(c)) is not None]
    proposed.sort(key=lambda c: KINDS.index(c.kind))
    return Decision(proposed[:max(0, DAILY_CAP - len(state.sent_today))], [], [])
