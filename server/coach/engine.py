"""The coach engine: a pure decision function. Given the state and the time, it returns the notifications to send now.

Rules (meal prompts, at learned meal times once there is enough history; the weigh-in, walks, missed meals, the
wind-down, reminders, the morning summary and the weekly report) each look at the state and propose candidates;
`decide` keeps at most DAILY_CAP a day, the higher priority first, and never sends the same key twice.
While the user is asleep it sends nothing: time-bound prompts are dropped for good, summaries are held until wake.
"""
import math
import statistics
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone

from coach import glucose as metrics
from coach import weekly

DAILY_CAP = 10
# Highest priority first. "test" is the operator's check that delivery works: outside the engine and the cap.
# "data_stall" (glucose stopped reaching the coach) is decided and shown by the phone, which asks for a place under
# the cap first (POST /notifications/phone); it is listed so the cap counts it and for where it would rank.
KINDS = ("meal_prompt", "weigh_in", "data_stall", "walk", "missed_meal", "wind_down", "reminder", "summary", "weekly")
# How long a message is worth delivering: a meal or walk prompt the phone gets hours late is noise, so a phone that
# reconnects after this gets nothing. Summaries keep for a day.
LIFETIME = {
    "meal_prompt": timedelta(hours=1),
    "weigh_in": timedelta(hours=3),
    "walk": timedelta(minutes=30),
    # About a meal hours ago already (glucose arrives ~3 h late): still worth answering when the phone gets it later.
    "missed_meal": timedelta(hours=6),
    "wind_down": timedelta(hours=1),
    "reminder": timedelta(hours=24),
    # Shown by the phone, never streamed: expired as it is stored.
    "data_stall": timedelta(0),
    "summary": timedelta(hours=24),
    "weekly": timedelta(hours=24),
    "test": timedelta(hours=1),
}
# Kinds that wait while the user sleeps and go out at wake. Every other kind is about the moment it was proposed for:
# suppressed while asleep, it is dropped and never sent late.
DEFERRED = ("summary", "reminder", "weekly")


@dataclass(frozen=True)
class Candidate:
    """A notification a rule would like sent. `key` names it uniquely (e.g. "meal_prompt:2026-12-08:lunch"), so a
    rule can propose it on every tick and it still goes out once. `fallback` is the text to use, as (title, body),
    when model-written text fails the tone check; templated text has none. `facts`: what a model may write the message
    from instead of its templated text (the morning summary's); the server's writer decides."""
    kind: str
    key: str
    title: str
    body: str
    screen: str = "home"
    fallback: tuple[str, str] | None = None
    facts: dict | None = field(default=None, compare=False)


@dataclass(frozen=True)
class MealWindow:
    """One of the user's usual meal times, local to the phone: lunch from 12:00 to 14:00. "Have you eaten?" goes at
    `ask`, or halfway when it is None (the user's own windows). `learned`: worked out from the meals the user logged
    (`learn_meal_windows`), not set by them."""
    name: str
    start: time
    end: time
    learned: bool = False
    ask: time | None = None

    def asks_at(self) -> time:
        """When the prompt for this window goes, calendars aside."""
        if self.ask is not None:
            return self.ask
        return _clock((_minutes(self.start) + _minutes(self.end)) // 2)


# Learned meal times (ticket 13, #14). The parent spec: onboarding windows until "at least 14 days of logged meal times",
# then learned ones. LEARN_DAYS counts days with any meal logged, within LEARN_LOOKBACK: twice that, so patchy logging
# still gets there, and a habit from a month ago (another job, another season) fades out. Each meal is read on the clock
# where it was eaten.
LEARN_DAYS = 14
LEARN_LOOKBACK = timedelta(days=28)
# The same meal is eaten at different times on different days: up to HABIT_REACH either side of its usual time. A time
# of day is part of a habit when, on at least HABIT_SHARE of the days with meals logged, a meal was eaten within
# HABIT_REACH of it: one day in three is a regular meal even with patchy logging, and an odd snack between meals (rarer
# than that) doesn't join them into one. The habit's window is that stretch of the day, so it starts HABIT_REACH before
# the usual earliest time and a meal eaten a little early still counts.
HABIT_REACH = timedelta(minutes=45)
HABIT_SHARE = 1 / 3
# The prompt goes PROMPT_AFTER the time by which the meal was eaten on three days in four (time enough to log it): with
# nothing logged by then, a meal not logged is likely. It may go for at least ASK_FOR after that (a meeting can push it).
PROMPT_AFTER = timedelta(minutes=15)
ASK_FOR = timedelta(minutes=30)
# A habit within MEAL_NEAR of a window of the user's that no habit overlaps is that meal, eaten later or earlier than
# they said: it takes the window's name and place, rather than adding a second prompt for the same meal.
MEAL_NEAR = timedelta(minutes=90)
# Learned times are on a 5-minute grid: "12:35", not "12:37".
GRID = 5


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _clock(minutes: int) -> time:
    return time(minutes // 60, minutes % 60)


def _mins(d: timedelta) -> int:
    return d // timedelta(minutes=1)


def _rank(sorted_values: list, q: float):
    """The nearest-rank q-quantile of `sorted_values`."""
    return sorted_values[max(0, math.ceil(q * len(sorted_values)) - 1)]


def meal_days(meals) -> int:
    """On how many days (each meal's own, where it was eaten) meals were logged."""
    return len({m.date() for m in meals})


def learn_meal_windows(own: tuple[MealWindow, ...], meals) -> tuple[MealWindow, ...]:
    """The meal windows prompts use: the user's `own`, or, once `meals` (aware, each in the offset it was eaten at)
    span LEARN_DAYS days, the habits learned from them (see HABIT_REACH). A habit takes the name of the user's window
    it overlaps most, or else one within MEAL_NEAR, so it is the same meal (and prompt) as before; one with neither is
    named for its time of day. A meal the user rarely logs isn't a habit and keeps the user's own window, unless a
    learned one overlaps it: prompts exist for the meals that go unlogged. No windows of their own means the user wants
    no prompts: nothing is learned."""
    days = meal_days(meals)
    if not own or days < LEARN_DAYS:
        return tuple(own)
    eaten = [(_minutes(m.time()), m.date()) for m in meals]
    reach = _mins(HABIT_REACH)
    spans = []  # [start, end, ask] in minutes past midnight
    for at in range(0, 24 * 60, GRID):
        if len({d for t, d in eaten if abs(t - at) <= reach}) < days * HABIT_SHARE:
            continue
        if spans and at - spans[-1][1] == GRID:
            spans[-1][1] = at
        else:
            spans.append([at, at, None])
    for span in spans:
        usual = sorted(t for t, _ in eaten if span[0] - reach <= t <= span[1] + reach)
        span[2] = -(-(_rank(usual, 0.75) + _mins(PROMPT_AFTER)) // GRID) * GRID
        span[1] = max(span[1], span[2] + _mins(ASK_FOR))
    for a, b in zip(spans, spans[1:]):
        a[1] = min(a[1], b[0])
    for span in spans:
        span[1] = min(span[1], 24 * 60 - 1)
        span[2] = min(span[2], span[1] - 1)
    names = _claim(spans, own)
    kept = [w for w in own if w.name not in names.values()
            and all(_apart(span, w) >= 0 for span in spans)]
    taken = {w.name.casefold() for w in kept} | {n.casefold() for n in names.values()}
    learned = []
    for i, (start, end, ask) in enumerate(spans):
        name = names.get(i)
        if name is None:
            name = _time_of_day(ask)
            if name in taken:
                name = f"{name} {_clock(start):%H:%M}"
            taken.add(name)
        learned.append(MealWindow(name, _clock(start), _clock(end), learned=True, ask=_clock(ask)))
    return tuple(sorted(learned + kept, key=lambda w: w.start))


def _apart(span, w: MealWindow) -> int:
    """Minutes between a learned span and a window of the user's: negative when they overlap, by that much."""
    return max(_minutes(w.start) - span[1], span[0] - _minutes(w.end))


def _claim(spans, own) -> dict[int, str]:
    """Which of the user's windows each learned span is (span index -> name): first by most overlap, then the nearest
    within MEAL_NEAR. Each window goes to one span at most."""
    names = {}
    pairs = sorted((_apart(span, w), i, w.name) for i, span in enumerate(spans) for w in own)
    for limit in (0, _mins(MEAL_NEAR)):
        for gap, i, name in pairs:
            if gap < limit and i not in names and name not in names.values():
                names[i] = name
    return names


def _time_of_day(minutes: int) -> str:
    """A name for a meal asked about `minutes` past midnight."""
    for before, name in ((10 * 60 + 30, "breakfast"), (15 * 60, "lunch"), (17 * 60 + 30, "snack"),
                         (21 * 60 + 30, "dinner")):
        if minutes < before:
            return name
    return "late meal"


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
# the morning weigh-in. A shorter session is a nap and doesn't count as waking for the day. It asks once a week (issue
# #48): not while a weight measured in the WEIGH_IN_EVERY days up to today is logged, so weighed on a Monday, the next
# Monday. Unanswered, it asks again each morning until one is.
NIGHT = timedelta(hours=3)
WEIGH_IN_WINDOW = timedelta(hours=4)
WEIGH_IN_EVERY = 7
# Walks: after a meal, from WALK_FROM (time to finish eating) until WALK_WITHIN, when the calendars leave at least
# WALK_GAP free from now. A walk covers every meal eaten in the WALK_WITHIN after it (a dessert logged on its own).
WALK_FROM = timedelta(minutes=15)
WALK_WITHIN = timedelta(minutes=60)
WALK_GAP = timedelta(minutes=15)
# The "have you eaten?" prompt waits out a meeting for a gap at least this long.
MEAL_GAP = timedelta(minutes=15)
# Missed meals. Lingo's glucose reaches the server ~3 h late, every 5 min, clipped to 55-200 mg/dL. A rise is a reading
# at least RISE_MG_DL above the lowest reading in the RISE_WITHIN before it: a meal, not a slow drift (dawn). The lowest
# reading counts as no less than BASELINE_FLOOR, so climbing out of a compression low (lying on the sensor, read low or
# clipped at 55) isn't a meal. A reading of 200 means "200 or more", which still counts as the rise it is.
RISE_MG_DL = 30
RISE_WITHIN = timedelta(minutes=60)
BASELINE_FLOOR = 70
# A low under BASELINE_FLOOR is a compression low (or a hypo): the rise out of it is measured from the highest reading in
# the RISE_WITHIN before it, so getting back to a usual fasting 108 isn't a meal. A rise starts at the last reading within
# START_NOISE of its low, not at the single lowest one: sensor noise of a few mg/dL earlier in the hour isn't the start.
START_NOISE = 5
# Rises are looked for up to RISE_LOOKBACK ago: long enough for a rise in the evening to be asked about after a night.
RISE_LOOKBACK = timedelta(hours=12)
# A meal eaten from MEAL_BEFORE_RISE before a rise started to MEAL_AFTER_RISE after it explains the rise. A rise shows on
# the sensor 10-15 min after the blood and starts 15-30 min into a meal; a slow, fatty meal can take longer.
MEAL_BEFORE_RISE = timedelta(minutes=90)
MEAL_AFTER_RISE = timedelta(minutes=30)
# Rises starting within this of each other are the same rise, seen again with more (or backfilled) readings: one
# prompt, and one "no" answers both.
SAME_RISE = timedelta(minutes=45)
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
class GlucoseReading:
    """One glucose reading (mg/dL) taken `at` (aware) by `source`."""
    at: datetime
    mg_dl: float
    source: str


@dataclass(frozen=True)
class Rise:
    """A rise in glucose: it started `start`, from `baseline` mg/dL (the level it is measured from), and reached
    `peak` mg/dL (a lower bound when clipped at 200) at `peak_at`."""
    start: datetime
    baseline: float
    peak: float
    peak_at: datetime


def find_rises(readings) -> list[Rise]:
    """The rises in `readings`, oldest first, from the busiest source only (two sources' readings side by side would
    make rises out of their disagreement). A reading at least RISE_MG_DL above the lowest one in the RISE_WITHIN up to
    it (see `baseline`) is part of a rise that started at the last reading within START_NOISE of that low. Readings
    rising on from one rise belong to it, until a new low after its peak starts another."""
    series = one_source(readings)
    rises = []
    for i, r in enumerate(series):
        window = [w for w in series[:i] if w.at >= r.at - RISE_WITHIN]
        if not window:
            continue
        low = min(window, key=lambda w: w.mg_dl)
        base = baseline(series, low)
        if r.mg_dl - base < RISE_MG_DL:
            continue
        start = max(w.at for w in window if w.mg_dl <= low.mg_dl + START_NOISE)
        last = rises[-1] if rises else None
        if last is not None and (start <= last.peak_at or start - last.start < SAME_RISE):
            if r.mg_dl > last.peak:
                rises[-1] = Rise(last.start, last.baseline, r.mg_dl, r.at)
            continue
        rises.append(Rise(start, base, r.mg_dl, r.at))
    return rises


def one_source(readings) -> list[GlucoseReading]:
    """The readings of the source with the most, oldest first: two sources side by side would disagree."""
    counts = {}
    for r in readings:
        counts[r.source] = counts.get(r.source, 0) + 1
    if not counts:
        return []
    source = max(counts, key=counts.get)
    return sorted((r for r in readings if r.source == source), key=lambda r: r.at)


def baseline(series, low: GlucoseReading) -> float:
    """The level a rise out of `low` is measured from: the low itself, but never under BASELINE_FLOOR; out of a low
    under it (a compression low, lying on the sensor), the highest reading in the RISE_WITHIN before the low."""
    if low.mg_dl >= BASELINE_FLOOR:
        return low.mg_dl
    before = [w.mg_dl for w in series if low.at - RISE_WITHIN <= w.at < low.at]
    return max([BASELINE_FLOOR] + before)


@dataclass(frozen=True)
class Reminder:
    """Something the user has to do, due now: the app lists it on Home until they mark it done."""
    id: str
    title: str
    body: str


@dataclass(frozen=True)
class Morning:
    """What the morning summary is written from. `eaten_kcal` and `target_kcal` (None without a profile or burn) are
    yesterday's budget, `steps` yesterday's (busiest source), `meals` when yesterday's meals were eaten; `glucose` the
    readings from FASTING_LOOKBACK ago; `sleep` the sleep sessions ending since NIGHT_FROM yesterday."""
    eaten_kcal: int
    target_kcal: int | None
    steps: int
    meals: tuple[datetime, ...] = ()
    glucose: tuple[GlucoseReading, ...] = ()
    sleep: tuple[SleepSession, ...] = ()


@dataclass(frozen=True)
class State:
    """What the rules and the cap look at. `now` is local to the phone's zone. `sent_today` lists the kinds sent so
    far on the phone's day (test messages don't count against the cap: `cap_left`); `sent_keys` the keys sent today and yesterday. `meal_windows` are
    the user's usual meal times; `meals_today` when today's logged meals were eaten, each local to where it was eaten.
    `held` are summaries put off while the user slept, already through the tone check; their keys are in `sent_keys`
    too, as are those of prompts dropped while asleep. `sleep_window` is the user's usual night; `sleep_sessions` the
    sleep sessions running or ended within LOOKBACK; `recent_steps` the step records ending within LOOKBACK.
    `weighed_lately`: whether the user has logged a weight measured today or in the WEIGH_IN_EVERY - 1 days before. `unlocks`: when the phone's screen was
    unlocked, within LOOKBACK. `busy`: when the calendars say the user is busy, merged, from yesterday on; None when
    no calendar has been read, so nothing is known. `no_calendars`: the user has said they don't use one. `recent_meals`: the meals eaten within WALK_WITHIN; `walks_sent` when walk prompts went out, within the last day.
    `glucose`: the readings taken within RISE_LOOKBACK + RISE_WITHIN. `meals_lately`: when the meals were eaten, from
    RISE_LOOKBACK + MEAL_BEFORE_RISE ago. `rises_declined`: the starts of rises the user said they didn't eat for.
    `sleep_lately`: sleep sessions ending within RISE_LOOKBACK. `reminders_due`: reminders due and not yet done.
    `wind_down_check`: the device or routine check the user wants named at wind-down, if any. `morning`: the summary's
    inputs, while today's summary is still to go (None once it has gone, so the server doesn't read them every tick).
    `week`: the weekly report's inputs, on the report's day until it has gone; None otherwise."""
    now: datetime
    sent_today: tuple[str, ...]
    sent_keys: frozenset[str]
    meal_windows: tuple[MealWindow, ...] = ()
    meals_today: tuple[datetime, ...] = ()
    sleep_window: SleepWindow | None = None
    held: tuple[Candidate, ...] = ()
    sleep_sessions: tuple[SleepSession, ...] = ()
    recent_steps: tuple[StepRecord, ...] = ()
    weighed_lately: bool = False
    unlocks: tuple[datetime, ...] = ()
    busy: tuple[Busy, ...] | None = None
    no_calendars: bool = False
    recent_meals: tuple[RecentMeal, ...] = ()
    walks_sent: tuple[datetime, ...] = ()
    glucose: tuple[GlucoseReading, ...] = ()
    meals_lately: tuple[datetime, ...] = ()
    rises_declined: tuple[datetime, ...] = ()
    sleep_lately: tuple[SleepSession, ...] = ()
    reminders_due: tuple[Reminder, ...] = ()
    wind_down_check: str | None = None
    morning: Morning | None = None
    week: weekly.Week | None = None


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
        ask = datetime.combine(state.now.date(), w.asks_at(), state.now.tzinfo)
        if meal_prompt_time(state, start, ask, end) <= state.now < end:
            return [Candidate("meal_prompt", f"meal_prompt:{state.now.date()}:{w.name.casefold()}", "Have you eaten?",
                              f"If {w.name} has happened, tap to photograph your plate and see what's left for today.",
                              "camera")]
    return []


def meal_prompt_time(state: State, start: datetime, ask: datetime, end: datetime) -> datetime:
    """When the prompt for a meal window from `start` to `end` goes, so it doesn't land mid-meeting. Its own time is
    `ask` (halfway, for the user's own windows; see MealWindow), if the calendars leave MEAL_GAP free then; else the
    first moment after `ask` that does (a meeting's end); else, with meetings from `ask` to the end, the last moment
    before it that does; else (or with no calendar data) `ask`."""
    if state.busy is None:
        return ask
    for at in [ask] + sorted(b.end for b in state.busy if ask < b.end < end):
        if has_room(state, at, MEAL_GAP):
            return at
    # Each free stretch's last moment with MEAL_GAP left: MEAL_GAP before a meeting starts.
    for at in sorted((b.start - MEAL_GAP for b in state.busy), reverse=True):
        if start <= at < ask and has_room(state, at, MEAL_GAP):
            return at
    return ask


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
    """"Weekly weigh-in", as soon as the user is awake after a night, within WEIGH_IN_WINDOW of waking, unless they
    have logged a weight this past week (WEIGH_IN_EVERY); at most once a day. Not proposed while asleep (proposed then, it would be dropped for
    the day), nor inside the usual sleep window: up in the night between pieces of sleep isn't the morning. Tapping it
    opens weight entry."""
    if state.weighed_lately or asleep(state):
        return []
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return []
    at = woke(state)
    if at is None or state.now >= at + WEIGH_IN_WINDOW:
        return []
    return [Candidate("weigh_in", f"weigh_in:{state.now.date()}", "Weekly weigh-in",
                      "Step on the scale and type in the number: once a week keeps your budget true to you.",
                      "weight")]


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


def open_rises(state: State) -> list[Rise]:
    """The rises still waiting for an answer, newest first: started within RISE_LOOKBACK, not while asleep (a sleep
    session), with no meal logged near their start, and not declined ("I didn't eat")."""
    out = []
    for rise in find_rises(state.glucose):
        if rise.start < state.now - RISE_LOOKBACK:
            continue
        if any(s.start <= rise.start < s.end for s in state.sleep_lately):
            continue
        if any(rise.start - MEAL_BEFORE_RISE <= m <= rise.start + MEAL_AFTER_RISE for m in state.meals_lately):
            continue
        if any(abs(rise.start - d) < SAME_RISE for d in state.rises_declined):
            continue
        out.append(rise)
    return sorted(out, key=lambda r: r.start, reverse=True)


# A missed-meal prompt's key is this and its rise's start (UTC ISO), so later ticks can tell which rises were asked about.
MISSED_MEAL_KEY = "missed_meal:"


def missed_meal(state: State) -> list[Candidate]:
    """"Did you eat around 12:00?" for the newest open rise that started after every rise already asked about: one
    prompt per batch of glucose, however many rises it shows (the screen it opens lists them all). The time is the
    rise's start in the phone's zone. Not while asleep: proposed then it would be dropped, so it waits for waking.
    Tapping it opens the missed-meal screen."""
    if asleep(state):
        return []
    asked = [datetime.fromisoformat(k.removeprefix(MISSED_MEAL_KEY)) for k in state.sent_keys
             if k.startswith(MISSED_MEAL_KEY)]
    for rise in open_rises(state):
        if any(rise.start < a + SAME_RISE for a in asked):
            return []
        at = rise.start.astimezone(state.now.tzinfo)
        key = MISSED_MEAL_KEY + rise.start.astimezone(timezone.utc).isoformat()
        return [Candidate("missed_meal", key, f"Did you eat around {at:%H:%M}?",
                          "Your glucose started rising then. If you ate, tap to log it: the same as an earlier meal, "
                          "a photo, or a few words about what it was.", "missed_meal")]
    return []


def reminders(state: State) -> list[Candidate]:
    """Each reminder that is due, once (it stays on Home until done). Held while asleep, like a summary."""
    return [Candidate("reminder", f"reminder:{r.id}", r.title, r.body) for r in state.reminders_due]


# The wind-down reminder goes WIND_DOWN_BEFORE the usual bedtime: time to put screens away and run the user's check.
WIND_DOWN_BEFORE = timedelta(minutes=30)


def wind_down(state: State) -> list[Candidate]:
    """"Time to wind down", once a night, from WIND_DOWN_BEFORE the usual bedtime until bedtime, naming the user's
    device or routine check if they set one. Never in a meeting: it waits for the meeting's end, and is gone at bedtime.
    Its key is the bedtime's date, so a bedtime after midnight still sends one a night."""
    if state.sleep_window is None:
        return []
    if state.busy is not None and free_until(state, state.now) == state.now:
        return []
    for day in (state.now.date(), state.now.date() + timedelta(days=1)):
        bed = datetime.combine(day, state.sleep_window.bedtime, state.now.tzinfo)
        if bed - WIND_DOWN_BEFORE <= state.now < bed:
            check = (f"Your check: {state.wind_down_check.rstrip('.')}." if state.wind_down_check
                     else "Screens down, lights low: sleep comes easier.")
            return [Candidate("wind_down", f"wind_down:{day}", "Time to wind down", f"Bed at {bed:%H:%M}. {check}")]
    return []


# The morning summary goes once the user is awake after a night (`woke`). It waits for the night's sleep to land
# (sessions arrive 35 min to 2 h after waking) for up to SUMMARY_WAIT after the user was first seen up, then goes
# without it. A late wake defers it, however late: waking is the user's, not the clock's. Last night is the sleep
# ending since NIGHT_FROM.
SUMMARY_WAIT = timedelta(hours=2)
NIGHT_FROM = time(18)
SUMMARY_TITLE = "Your morning summary"
# Clinician flags (CLAUDE.md's guardrails): a low under LOW_MG_DL that isn't a compression low; at least HIGH_REPEATS
# readings over HIGH_MG_DL; fasting (the 03:00-06:00 mean, as in the glucose report) with a median of FASTING_MG_DL or
# more over the latest FASTING_NIGHTS mornings. Lows and highs are looked for in the FLAG_LOOKBACK before now: a day,
# and glucose's 3 h delay, and some, so nothing falls between two summaries (a reading can show in two). Fasting looks
# back FASTING_LOOKBACK. Lingo through Health Connect is clipped at 200, so only another source can read over 250.
LOW_MG_DL = 70
HIGH_MG_DL = 250
HIGH_REPEATS = 2
FASTING_MG_DL = 126
FASTING_NIGHTS = 3
FLAG_LOOKBACK = timedelta(hours=30)
FASTING_LOOKBACK = timedelta(days=7)
# A low is a compression low (lying on the sensor) when it starts while asleep and came on fast: a reading at least
# COMPRESSION_FALL above its lowest within COMPRESSION_WITHIN before it. A slow slide through the night is a real low.
# One lasting over COMPRESSION_MAX isn't one: a real low in the night can come on fast too. Readings under LOW_MG_DL at
# most LOW_GAP apart are one low, and a low needs LOW_READINGS of them: a single odd reading is noise.
COMPRESSION_FALL = 20
COMPRESSION_WITHIN = timedelta(minutes=20)
COMPRESSION_MAX = timedelta(minutes=60)
LOW_GAP = timedelta(minutes=15)
LOW_READINGS = 2
# A morning counts towards fasting with at least FASTING_READINGS readings from 03:00 to 06:00 (2 of its 3 h at Lingo's
# 5 min): this morning's, read ~3 h late, is partial at summary time and would swing the median.
FASTING_READINGS = 24
# Lingo through Health Connect stops at CLIPPED_AT: a peak there is "that or more".
CLIPPED_AT = 200


def _spans(sessions) -> list[tuple[datetime, datetime]]:
    """Sleep sessions as (start, end) with overlapping or touching ones (pieces, two sources) joined, oldest first."""
    out = []
    for s in sorted(sessions, key=lambda s: s.start):
        if out and s.start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], s.end))
        else:
            out.append((s.start, s.end))
    return out


def morning_summary(state: State) -> list[Candidate]:
    """"Your morning summary", once a day after waking (see SUMMARY_WAIT): last night's sleep, overnight glucose,
    yesterday's calories against the target and steps, and any clinician flags. Proposed with its templated text and
    the facts a model writes it from. Not while asleep, nor inside the usual sleep window, as for the weigh-in."""
    m = state.morning
    if m is None or asleep(state):
        return []
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return []
    at = woke(state)
    if at is None:
        return []
    night = [(a, b) for a, b in _spans(m.sleep) if b <= state.now]
    if not any(b - a >= NIGHT for a, b in night) and state.now < seen_up(state, at) + SUMMARY_WAIT:
        return []
    facts = summary_facts(state, night, at)
    return [Candidate("summary", f"summary:{state.now.date()}", SUMMARY_TITLE, summary_text(facts), facts=facts)]


def seen_up(state: State, since: datetime) -> datetime:
    """When the user was first seen up since `since` (the usual wake time): the first unlock or step record after it.
    Signs older than LOOKBACK are gone from the state; then `since`, which is longer ago than that."""
    signs = [u for u in state.unlocks if u >= since] + [r.start for r in state.recent_steps if r.end > since]
    return max(since, min(signs, default=since))


def summary_facts(state: State, night, woke_at: datetime) -> dict:
    """The morning summary's numbers, local to the phone: what the template says and the model is given."""
    m, zone = state.morning, state.now.tzinfo
    hhmm = lambda t: f"{t.astimezone(zone):%H:%M}"
    readings = [metrics.Reading(r.at.astimezone(zone), r.mg_dl) for r in one_source(m.glucose)]
    if night:
        start, end = night[0][0], night[-1][1]
    elif state.sleep_window is not None:
        start = datetime.combine(woke_at.date(), state.sleep_window.bedtime, zone)
        start -= timedelta(days=1) if start >= woke_at else timedelta(0)
        end = woke_at
    else:
        start, end = woke_at - NIGHT, woke_at
    overnight = [r for r in readings if start <= r.time < end]
    glucose = None
    if overnight:
        g = metrics.summary(overnight)
        glucose = {"readings": g["n"], "from": hhmm(overnight[0].time), "to": hhmm(overnight[-1].time),
                   "mean_mg_dl": round(g["mean"]), "time_in_70_140_pct": round(g["tight"]),
                   "cv_pct": round(g["cv"], 1), "lowest_mg_dl": round(min(r.mgdl for r in overnight))}
    responses = metrics.meal_responses(readings, [(t.astimezone(zone), "") for t in sorted(m.meals)])
    top = max(responses, key=lambda r: r.rise, default=None)
    return {
        "date": state.now.date().isoformat(),
        "sleep": {"asleep_minutes": sum(_mins(b - a) for a, b in night), "from": hhmm(night[0][0]),
                  "to": hhmm(night[-1][1])} if night else None,
        "overnight_glucose": glucose,
        "yesterday": {"eaten_kcal": m.eaten_kcal, "target_kcal": m.target_kcal, "steps": m.steps,
                      "biggest_meal_rise": None if top is None else {
                          "meal_at": hhmm(top.time), "rise_mg_dl": round(top.rise), "peak_mg_dl": round(top.peak),
                          "peak_clipped": top.peak >= CLIPPED_AT, "back_to_baseline_min": top.minutes_to_baseline}},
        "flags": clinician_flags(state, readings, _spans(m.sleep)),
    }


def clinician_flags(state: State, readings: list, sleep) -> list[str]:
    """A sentence for each clinician flag that fires (see LOW_MG_DL), each suggesting contacting a clinician.
    `readings` are one source's, local, oldest first; `sleep` the sleep spans, for telling compression lows."""
    now = state.now
    recent = [r for r in readings if r.time >= now - FLAG_LOOKBACK]
    flags = []
    lows, run = [], []
    for r in recent:
        if r.mgdl < LOW_MG_DL:
            if run and r.time - run[-1].time > LOW_GAP:
                lows.append(run)
                run = []
            run.append(r)
        elif run:
            lows.append(run)
            run = []
    if run:
        lows.append(run)
    real = [min(low, key=lambda r: r.mgdl) for low in lows
            if len(low) >= LOW_READINGS and not _compression(state, readings, sleep, low)]
    if real:
        low = min(real, key=lambda r: r.mgdl)
        flags.append(f"Glucose read {low.mgdl:.0f} mg/dL at {low.time:%H:%M} {_day_word(now, low.time)}, under "
                     f"{LOW_MG_DL} and not from lying on the sensor. Worth telling your clinician, and sooner if you "
                     f"felt shaky, sweaty or unwell.")
    highs = sum(1 for r in recent if r.mgdl > HIGH_MG_DL)
    if highs >= HIGH_REPEATS:
        flags.append(f"Glucose read over {HIGH_MG_DL} mg/dL {highs} times in the last day. Please contact your "
                     f"clinician about it.")
    week = [r for r in readings if r.time >= now - FASTING_LOOKBACK]
    counts = {}
    for r in week:
        if 3 <= r.time.hour < 6:
            counts[r.time.date()] = counts.get(r.time.date(), 0) + 1
    fasting = {d: v for d, v in metrics.overnight_by_day(week).items() if counts[d] >= FASTING_READINGS}
    latest = [fasting[d] for d in sorted(fasting)[-FASTING_NIGHTS:]]
    if len(latest) == FASTING_NIGHTS and statistics.median(latest) >= FASTING_MG_DL:
        flags.append(f"Overnight (fasting) glucose has been {FASTING_MG_DL} mg/dL or more on recent mornings (a median "
                     f"of {statistics.median(latest):.0f} over the last {FASTING_NIGHTS}). Please book a check with "
                     f"your clinician.")
    return flags


def _compression(state: State, readings: list, sleep, low: list) -> bool:
    """Whether a low (its readings) is a compression low: it started while asleep (a sleep span, or the usual window),
    came on fast and was over within COMPRESSION_MAX (see COMPRESSION_FALL)."""
    start = low[0].time
    asleep_then = any(a <= start < b for a, b in sleep) or (
        state.sleep_window is not None and start.time() in state.sleep_window)
    bottom = min(r.mgdl for r in low)
    fast = any(start - COMPRESSION_WITHIN <= r.time < start and r.mgdl >= bottom + COMPRESSION_FALL for r in readings)
    return asleep_then and fast and low[-1].time - start <= COMPRESSION_MAX


def _day_word(now: datetime, t: datetime) -> str:
    days = (now.date() - t.date()).days
    return {0: "today", 1: "yesterday"}.get(days, f"on {t:%a %d %b}")


def summary_text(facts: dict) -> str:
    """The morning summary as a template writes it, flags last: what goes when the model can't write it."""
    parts = []
    sleep = facts["sleep"]
    if sleep:
        parts.append(f"Slept {sleep['asleep_minutes'] // 60} h {sleep['asleep_minutes'] % 60} min "
                     f"({sleep['from']}-{sleep['to']}).")
    else:
        parts.append("Last night's sleep hasn't arrived from the Fitbit yet.")
    g = facts["overnight_glucose"]
    if g:
        parts.append(f"Overnight glucose averaged {g['mean_mg_dl']} mg/dL, {g['time_in_70_140_pct']}% in 70-140, "
                     f"variability {g['cv_pct']:.0f}% (readings up to {g['to']} so far).")
    else:
        parts.append("No overnight glucose has arrived yet.")
    y = facts["yesterday"]
    eaten = f"{y['eaten_kcal']} kcal eaten" + (f" against a {y['target_kcal']} target" if y["target_kcal"] else "")
    parts.append(f"Yesterday: {eaten}, {y['steps']} steps.")
    rise = y["biggest_meal_rise"]
    if rise:
        back = (f"back to baseline in {rise['back_to_baseline_min']} min" if rise["back_to_baseline_min"] is not None
                else "not back to baseline within 3 h")
        more = " or more" if rise["peak_clipped"] else ""
        parts.append(f"Biggest rise after a meal: +{rise['rise_mg_dl']} mg/dL{more} after {rise['meal_at']}, {back}.")
    return " ".join(parts + facts["flags"])


def weekly_report(state: State) -> list[Candidate]:
    """"Your weekly report", on the report's day (weekly.WEEKLY_DAY) once the user is up after a night, as for the
    weigh-in: this week against the week before, and any change to the target (see weekly.recalibrate)."""
    if state.week is None or asleep(state):
        return []
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return []
    if woke(state) is None:
        return []
    facts = weekly.facts(state.week)
    return [Candidate("weekly", f"weekly:{state.week.today}", weekly.TITLE, weekly.text(facts),
                      facts=facts)]


# The rules the server runs, in no particular order: `decide` sorts by priority.
RULES = (meal_prompt, weigh_in, walk, missed_meal, wind_down, reminders, morning_summary, weekly_report)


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
    return Decision(proposed[:cap_left(state.sent_today)], [], [])


def cap_left(sent_today) -> int:
    """How many more may go out today, given the kinds sent so far on the phone's day: test messages don't count."""
    return max(0, DAILY_CAP - sum(1 for kind in sent_today if kind != "test"))
