"""The coach engine: a pure decision function. Given the state and the time, it returns the notifications to send now.

Rules (meal prompts, at learned meal times once there is enough history; the weigh-in, walks at the user's times,
missed meals, the wind-down, reminders, measuring blood pressure, the morning summary and the weekly report) each look at the state and propose
candidates; `decide` keeps at most DAILY_CAP a day, the higher priority first, and never sends the same key twice.
While the user is asleep time-bound prompts are dropped for good and summaries held until wake; all but the
wind-down go at the first sign that they are up.
"""
import bisect
import math
import statistics
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone

from coach import glucose as metrics
from coach import weekly
from coach.devices import LONGEST_SLEEP_PIECES, timing
from coach.schema import MODULES

DAILY_CAP = 10
# Highest priority first. "test" is the operator's check that delivery works: outside the engine and the cap.
# "data_stall" (glucose stopped reaching the coach) is decided and shown by the phone, which asks for a place under
# the cap first (POST /notifications/phone); it is listed so the cap counts it and for where it would rank.
# "measure" (measure blood pressure, or set the watch up with a cuff again) is decided here and shown by the phone, which asks for it;
# likewise "device" (a watch or band isn't sending).
KINDS = ("flags", "meal_prompt", "weigh_in", "measure", "device", "data_stall", "walk", "missed_meal", "wind_down", "reminder", "missing_sleep", "summary", "weekly")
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
    # True until sleep is back, when it is taken down (`coach/missing_sleep.py`).
    "missing_sleep": timedelta(days=90),
    # Shown by the phone, never streamed: expired as it is stored.
    "data_stall": timedelta(0),
    # Likewise: the phone shows what `Measuring.for_phone` says there is now.
    "measure": timedelta(0),
    "device": timedelta(0),
    "summary": timedelta(hours=24),
    "flags": timedelta(hours=24),
    "weekly": timedelta(hours=24),
    "test": timedelta(hours=1),
    # A dose's next reminder replaces it; the last one stays until the dose is missed.
    "medicine": timedelta(minutes=30),
    # For a caregiver whose phone may be off for a while (`coach/alerts.py`).
    "alert": timedelta(hours=12),
    # That the data of an owner who turned off coach is about to be deleted (`coach/turning_off.py`): until it is.
    "deletion": timedelta(days=3),
}
# The modules a kind needs switched on (`circle_module`): with one off it isn't sent. The others go whatever is on.
NEEDS = {
    "meal_prompt": {"meals"},
    "weigh_in": {"weigh_in"},
    "measure": {"blood_pressure"},
    "data_stall": {"glucose"},
    "walk": {"walk"},
    "missed_meal": {"glucose", "meals"},
    "wind_down": {"sleep"},
    "summary": {"sleep"},
    "flags": {"glucose"},
    "weekly": {"meals"},
    "medicine": {"medication"},
}
# Sent whatever the day's cap or the hour: the operator's test, and medicine reminders and alerts, whose times people chose. They
# aren't the engine's (`coach/medication.py`, `coach/alerts.py`).
UNCAPPED = {"test", "medicine", "alert"}
# Kinds that wait while the user sleeps and go out at wake. Every other kind is about the moment it was proposed for:
# suppressed while asleep, it is dropped and never sent late.
DEFERRED = ("summary", "reminder", "weekly")


@dataclass(frozen=True)
class Candidate:
    """A notification a rule would like sent. `key` names it uniquely (e.g. "meal_prompt:2026-12-08:lunch"), so a
    rule can propose it on every tick and it still goes out once. `fallback` is the text to use, as (title, body),
    when model-written text fails the tone check; templated text has none. `facts`: what a model may write the message
    from instead of its templated text (the morning summary's); the server's writer decides.
    `awake`: the rule has checked for itself that the user is up, so `decide` sends it even while `asleep` says not yet."""
    kind: str
    key: str
    title: str
    body: str
    screen: str = "home"
    fallback: tuple[str, str] | None = None
    facts: dict | None = field(default=None, compare=False)
    awake: bool = False


@dataclass(frozen=True)
class MealWindow:
    """One of the user's usual meal times, local to the phone: lunch from 12:00 to 14:00. "Have you eaten?" goes at
    `ask`, or halfway when it is None (the user's own windows). `learned`: worked out from when the user ate
    (`learn_meal_windows`), not set by them; `from_glucose`: rises in glucose had a part in that."""
    name: str
    start: time
    end: time
    learned: bool = False
    ask: time | None = None
    from_glucose: bool = False

    def asks_at(self) -> time:
        """When the prompt for this window goes."""
        if self.ask is not None:
            return self.ask
        return _clock((_minutes(self.start) + _minutes(self.end)) // 2)


# Learned meal times (ticket 13, #14). The parent spec: onboarding windows until "at least 14 days of logged meal times",
# then learned ones. LEARN_DAYS counts days with any meal logged, or seen as a rise in glucose (`unlogged_meals`, #85),
# within LEARN_LOOKBACK: twice that, so patchy logging still gets there, and a habit from a month ago (another job,
# another season) fades out. Each meal is read on the clock where it was eaten.
LEARN_DAYS = 14
LEARN_LOOKBACK = timedelta(days=28)
# The same meal is eaten at different times on different days: up to HABIT_REACH either side of its usual time. A time
# of day is part of a habit when, on at least HABIT_SHARE of the days with meals logged, a meal was eaten within
# HABIT_REACH of it: one day in three is a regular meal even with patchy logging, and an odd snack between meals (rarer
# than that) doesn't join them into one. The habit's window is that stretch of the day, so it starts HABIT_REACH before
# the usual earliest time and a meal eaten a little early still counts.
HABIT_REACH = timedelta(minutes=45)
HABIT_SHARE = 1 / 3
# With rises among the times, a habit takes more of the days: rises come at less regular times than logged meals, and at
# a third of the days one lunch splits into several windows, each with its own prompt.
HABIT_SHARE_WITH_RISES = 0.4
# The prompt goes PROMPT_AFTER the time by which the meal was eaten on three days in four (time enough to log it): with
# nothing logged by then, a meal not logged is likely. It may go for at least ASK_FOR after that (the cap or sleep can
# hold it back).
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
    """On how many days (each meal's own, where it was eaten) the `meals` were."""
    return len({m.date() for m in meals})


def learn_meal_windows(own: tuple[MealWindow, ...], meals, rises=()) -> tuple[MealWindow, ...]:
    """The meal windows prompts use: the user's `own`, or, once the `meals` logged and the `rises` that show meals nobody
    logged (when each was, aware, in the offset it was eaten at) span LEARN_DAYS days, the habits learned from them (see
    HABIT_REACH; HABIT_SHARE_WITH_RISES if there are any). A habit takes the name of the user's window it overlaps most, or else one within MEAL_NEAR, so it is the same meal (and prompt) as before; one with neither is
    named for its time of day. A meal the user rarely logs isn't a habit and keeps the user's own window, unless a
    learned one overlaps it: prompts exist for the meals that go unlogged. No windows of their own means the user wants
    no prompts: nothing is learned."""
    times = [*meals, *rises]
    days = meal_days(times)
    if not own or days < LEARN_DAYS:
        return tuple(own)
    eaten = [(_minutes(m.time()), m.date()) for m in times]
    risen = [_minutes(r.time()) for r in rises]
    share = HABIT_SHARE_WITH_RISES if rises else HABIT_SHARE
    reach = _mins(HABIT_REACH)
    spans = []  # [start, end, ask, whether rises had a part] in minutes past midnight
    for at in range(0, 24 * 60, GRID):
        if len({d for t, d in eaten if abs(t - at) <= reach}) < days * share:
            continue
        if spans and at - spans[-1][1] == GRID:
            spans[-1][1] = at
        else:
            spans.append([at, at, None, False])
    for span in spans:
        usual = sorted(t for t, _ in eaten if span[0] - reach <= t <= span[1] + reach)
        span[2] = -(-(_rank(usual, 0.75) + _mins(PROMPT_AFTER)) // GRID) * GRID
        span[3] = any(span[0] - reach <= t <= span[1] + reach for t in risen)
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
    for i, (start, end, ask, from_glucose) in enumerate(spans):
        name = names.get(i)
        if name is None:
            name = _time_of_day(ask)
            if name in taken:
                name = f"{name} {_clock(start):%H:%M}"
            taken.add(name)
        learned.append(MealWindow(name, _clock(start), _clock(end), learned=True, ask=_clock(ask),
                                  from_glucose=from_glucose))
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


# Sleep detection. How late steps and sleep reach the server depends on the device: see `devices.Timing`.
# Steps in `recent_steps` that mean the user is up: more than a trip to the bathroom.
UP_STEPS = 100

# The weigh-in asks once the user is awake after a night: a sleep session at least NIGHT long ending today, or (sessions
# land late) steps after the set wake time. It asks only within WEIGH_IN_WINDOW of waking: past that it's no longer
# the morning weigh-in. A shorter session is a nap and doesn't count as waking for the day. It asks once a week (issue
# #48): not while a weight measured in the WEIGH_IN_EVERY days up to today is logged, so weighed on a Monday, the next
# Monday. Unanswered, it asks again each morning until one is.
NIGHT = timedelta(hours=3)
WEIGH_IN_WINDOW = timedelta(hours=4)
WEIGH_IN_EVERY = 7
# The walk reminder goes at each time of day the user set, for at most WALK_LATE after it: long enough for a late tick, or
# for the phone's sync to say it is in another time zone.
WALK_LATE = LIFETIME["walk"]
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
# Exercise raises glucose without food: a rise starting from BEFORE_WORKOUT before a workout to AFTER_WORKOUT after it says
# nothing about when the user eats. A first guess, not measured.
BEFORE_WORKOUT = timedelta(minutes=30)
AFTER_WORKOUT = timedelta(minutes=60)
# Rises starting within this of each other are the same rise, seen again with more (or backfilled) readings: one
# prompt, and one "no" answers both.
SAME_RISE = timedelta(minutes=45)
# How far back the state's sleep sessions and steps reach: far enough for sleep detection and for the weigh-in.
LOOKBACK = max(LONGEST_SLEEP_PIECES, WEIGH_IN_WINDOW)


@dataclass(frozen=True)
class SleepWindow:
    """The user's set night, local to the phone: from bedtime to wake time, across midnight when bedtime is later."""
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
class SleepSession:
    """A sleep session, `start` to `end` (aware datetimes). `source`: the app it came from, where it matters how late that is."""
    start: datetime
    end: datetime
    source: str = ""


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
    first = 0  # the first reading within RISE_WITHIN: moved along, as four weeks are searched every tick
    for i, r in enumerate(series):
        while series[first].at < r.at - RISE_WITHIN:
            first += 1
        window = series[first:i]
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
    """The level a rise out of `low` (one of `series`, oldest first) is measured from: the low itself, but never under
    BASELINE_FLOOR; out of a low under it (a compression low, lying on the sensor), the highest reading in the
    RISE_WITHIN before the low."""
    if low.mg_dl >= BASELINE_FLOOR:
        return low.mg_dl
    since, until = (bisect.bisect_left(series, t, key=lambda w: w.at) for t in (low.at - RISE_WITHIN, low.at))
    before = [w.mg_dl for w in series[since:until]]
    return max([BASELINE_FLOOR] + before)


@dataclass(frozen=True)
class Reminder:
    """Something the user has to do, due now: the app lists it on Home until they mark it done."""
    id: str
    title: str
    body: str


@dataclass(frozen=True)
class ToMeasure:
    """Something about blood pressure the owner hasn't done yet (`coach/measuring.py`), or a watch or band that isn't sending
    (`coach/silent_device.py`), shown on the home screen: since `due` it may also be a notification, of that `kind`."""
    id: str
    title: str
    body: str
    due: datetime
    kind: str = "measure"


@dataclass(frozen=True)
class Morning:
    """What the morning summary is written from. `eaten_kcal` and `target_kcal` (None without a profile or burn) are
    yesterday's budget, `steps` yesterday's (busiest source), `meals` when yesterday's meals were eaten; `glucose` the
    readings from FASTING_LOOKBACK ago; `sleep` the sleep sessions ending since NIGHT_FROM yesterday. `has_watch` and
    `has_glucose_sensor`: whether they have a device whose sleep or glucose may still come; without one, nothing is said to be missing."""
    eaten_kcal: int
    target_kcal: int | None
    steps: int
    meals: tuple[datetime, ...] = ()
    glucose: tuple[GlucoseReading, ...] = ()
    sleep: tuple[SleepSession, ...] = ()
    has_watch: bool = False
    has_glucose_sensor: bool = False


@dataclass(frozen=True)
class State:
    """What the rules and the cap look at. `now` is local to the phone's zone. `sent_today` lists the kinds sent so
    far on the phone's day (test messages don't count against the cap: `cap_left`); `sent_keys` the keys sent today and yesterday. `meal_windows` are
    the user's usual meal times; `meals_today` when today's logged meals were eaten, each local to where it was eaten.
    `held` are summaries put off while the user slept, already through the tone check; their keys are in `sent_keys`
    too, as are those of prompts dropped while asleep. `sleep_window` is the user's set night; `sleep_sessions` the
    sleep sessions running or ended within LOOKBACK; `recent_steps` the step records ending within LOOKBACK.
    `weighed_lately`: whether the user has logged a weight measured today or in the WEIGH_IN_EVERY - 1 days before. `first_unlock`: the phone's first
    unlock after today's set wake time, if there has been one. `walk_times`: the times of day the user wants a walk reminder.
    `glucose`: the readings taken within RISE_LOOKBACK + RISE_WITHIN. `meals_lately`: when the meals were eaten, from
    RISE_LOOKBACK + MEAL_BEFORE_RISE ago. `rises_declined`: the starts of rises the user said they didn't eat for.
    `sleep_lately`: sleep sessions ending within RISE_LOOKBACK. `reminders_due`: reminders due and not yet done.
    `wind_down_check`: the device or routine check the user wants named at wind-down, if any. `morning`: the summary's
    inputs, while today's summary is still to go (None once it has gone, so the server doesn't read them every tick).
    `week`: the weekly report's inputs, on the report's day until it has gone; None otherwise.
    `to_measure`: what is to be done about blood pressure or a silent device; `quiet`: whether it is in the owner's quiet hours.
    `ai_photos`: whether the owner lets AI read their photos; without it, no message offers one.
    `about_sleep`: what to tell them about sleep that stopped arriving, until they have been told."""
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
    first_unlock: datetime | None = None
    walk_times: tuple[time, ...] = ()
    glucose: tuple[GlucoseReading, ...] = ()
    meals_lately: tuple[datetime, ...] = ()
    rises_declined: tuple[datetime, ...] = ()
    sleep_lately: tuple[SleepSession, ...] = ()
    reminders_due: tuple[Reminder, ...] = ()
    wind_down_check: str | None = None
    morning: Morning | None = None
    week: weekly.Week | None = None
    to_measure: tuple[ToMeasure, ...] = ()
    quiet: bool = False
    ai_photos: bool = True
    about_sleep: Candidate | None = None
    modules: frozenset[str] = frozenset(MODULES)


def goes(kind: str, modules: frozenset[str]) -> bool:
    """Whether messages of a kind go out with these modules on."""
    return NEEDS.get(kind, set()) <= modules


def steps_since(state: State, since: datetime | None = None) -> float:
    """Steps from `since` to now, by the busiest source (Fitbit and the phone both count, so adding would double).
    A record that straddles `since` counts for the part after it. Without `since`: the recent ones, which reach back further
    for a source that comes later (`Timing.recent_steps`)."""
    by_source = {}
    for r in state.recent_steps:
        after = (min(r.end, state.now) - max(r.start, since or state.now - timing(r.source).recent_steps)).total_seconds()
        if after > 0:
            by_source[r.source] = by_source.get(r.source, 0) + r.count * after / (r.end - r.start).total_seconds()
    return max(by_source.values(), default=0)


def seen_up_since(state: State, end: datetime) -> bool:
    """Whether anything shows the user up since a sleep session's `end`: UP_STEPS, or the phone's first unlock after the
    set wake time (before it, that is checking the phone in the night) coming after it too."""
    return steps_since(state, end) >= UP_STEPS or (state.first_unlock is not None and end <= state.first_unlock)


def asleep(state: State, trust_signs: bool = False) -> bool:
    """Whether the user is asleep now: inside a sleep session, or (because sessions land late) inside their set
    sleep window with no recent steps. A session that has ended still counts while its next piece may be on the way:
    for its device's `sleep_settle`, then until the user is up, for at most its `sleep_pieces`. `trust_signs`: a sign of being
    up since the session ended (`seen_up_since`) is enough at once, without waiting out `sleep_settle`."""
    for session in state.sleep_sessions:
        if session.start <= state.now < session.end:
            return True
        if trust_signs and seen_up_since(state, session.end):
            continue
        if session.end <= state.now < session.end + timing(session.source).sleep_settle:
            return True
        if state.now < session.end + timing(session.source).sleep_pieces and steps_since(state, session.end) < UP_STEPS:
            return True
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return steps_since(state) < UP_STEPS
    return False


def meal_prompt(state: State) -> list[Candidate]:
    """"Have you eaten?" once per meal window, unless a meal eaten in the window is logged, from the window's ask time
    (halfway, for the user's own windows; see MealWindow) until it ends. It goes at the first sign the user is
    up (`trust_signs`); still asleep at the ask time, it is dropped, so waking never brings it. Tapping it opens the
    camera."""
    for w in state.meal_windows:
        if any(w.start <= meal.time() < w.end for meal in state.meals_today):
            continue
        end = datetime.combine(state.now.date(), w.end, state.now.tzinfo)
        ask = datetime.combine(state.now.date(), w.asks_at(), state.now.tzinfo)
        if ask <= state.now < end:
            return [Candidate("meal_prompt", f"meal_prompt:{state.now.date()}:{w.name.casefold()}", "Have you eaten?",
                              f"If {w.name} has happened, tap to {'photograph your plate' if state.ai_photos else 'log it'}"
                              " and see what's left for today.",
                              "camera", awake=not asleep(state, trust_signs=True))]
    return []


def woke(state: State) -> datetime | None:
    """When the user last woke today, if they have: the end of a night of sleep (a session at least NIGHT long, ended
    today), or, as sessions land late (or never come, the Fitbit charging overnight), the set wake time once steps
    since it, or the phone unlocked since it, show them up. The later wins: a first piece of the night that ended at
    01:30 isn't the morning once the user is up after the set wake time."""
    today = state.now.date()
    woken = [s.end for s in state.sleep_sessions
             if s.end - s.start >= NIGHT and s.end <= state.now and s.end.astimezone(state.now.tzinfo).date() == today]
    if state.sleep_window is not None:
        wake = datetime.combine(today, state.sleep_window.wake, state.now.tzinfo)
        if wake <= state.now and (steps_since(state, wake) >= UP_STEPS or state.first_unlock is not None):
            woken.append(wake)
    return max(woken, default=None)


def weigh_in(state: State) -> list[Candidate]:
    """"Weekly weigh-in", at the first sign the user is up after a night (`trust_signs`), within WEIGH_IN_WINDOW of
    waking, unless they have logged a weight this past week (WEIGH_IN_EVERY); at most once a day. Not proposed while
    asleep (proposed then, it would be dropped for the day), nor inside the set sleep window: up in the night between pieces of sleep isn't the morning. Tapping it
    opens weight entry."""
    if state.weighed_lately or asleep(state, trust_signs=True):
        return []
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return []
    at = woke(state)
    if at is None or state.now >= at + WEIGH_IN_WINDOW:
        return []
    return [Candidate("weigh_in", f"weigh_in:{state.now.date()}", "Weekly weigh-in",
                      "Step on the scale and type in the number: once a week keeps your budget true to you.",
                      "weight", awake=True)]


def walk(state: State) -> list[Candidate]:
    """"Time for a walk", at each time of day the user set, until WALK_LATE after it. Its key is the phone's date and the
    time, so each goes once a day, also when a change of time zone brings the same time round again. Of two times that
    close together, only the later: they ask for the same walk. It goes at the first sign the user is up
    (`trust_signs`). Not proposed while asleep: proposed then it would be dropped, and the steps that
    show the user up can land a little after the time."""
    if asleep(state, trust_signs=True):
        return []
    due = [at for day in (state.now.date() - timedelta(days=1), state.now.date()) for t in state.walk_times
           if (at := datetime.combine(day, t, state.now.tzinfo)) <= state.now < at + WALK_LATE]
    if not due:
        return []
    at = max(due)
    return [Candidate("walk", f"walk:{at:%Y-%m-%d:%H:%M}", "Time for a walk",
                      f"{at:%H:%M} is one of your walking times. Even 10 minutes helps.", awake=True)]


# Measuring: a silent notification this long after it is due, as for a medicine; and from the evening on one sound a day for all of it,
# if the silent one has been there for a while.
MEASURE_SHOWN_AFTER = timedelta(minutes=10)
MEASURE_SOUND_FROM = time(19)
MEASURE_SOUND_AFTER = timedelta(minutes=30)
# The keys: this and the id of what it is about; and this, the date, and that id.
MEASURE_SHOWN, MEASURE_SOUND = "measure:", "measure-sound:"


def measure(state: State) -> list[Candidate]:
    """What is to be done about blood pressure or a silent device, once it has been on the home screen for a while. Not proposed while asleep, where it
    would be dropped, nor the sound in quiet hours."""
    if asleep(state, trust_signs=True):
        return []
    today = f"{MEASURE_SOUND}{state.now.date()}:"
    sounded = [k for k in state.sent_keys if k.startswith(today)]
    evening = datetime.combine(state.now.date(), MEASURE_SOUND_FROM, state.now.tzinfo)
    loud = None if sounded or state.quiet else next(
        (m for m in state.to_measure if state.now >= max(evening, m.due + MEASURE_SOUND_AFTER)), None)
    said = lambda key, m: Candidate(m.kind, key, m.title, m.body, awake=True)
    # One that has its sound is there already.
    return ([said(f"{today}{loud.id}", loud)] if loud else []) + [
        said(f"{MEASURE_SHOWN}{m.id}", m) for m in state.to_measure
        if state.now >= m.due + MEASURE_SHOWN_AFTER and m is not loud and f"{today}{m.id}" not in sounded]


def open_rises(state: State) -> list[Rise]:
    """The rises still waiting for an answer, newest first: started within RISE_LOOKBACK, not while asleep (a sleep
    session), with no meal logged near their start, and not declined ("I didn't eat")."""
    out = [rise for rise in find_rises(state.glucose) if rise.start >= state.now - RISE_LOOKBACK
           and _unexplained(rise, state.meals_lately, state.sleep_lately, state.rises_declined)]
    return sorted(out, key=lambda r: r.start, reverse=True)


def _unexplained(rise: Rise, meals, sleep, declined) -> bool:
    """Whether the rise may be a meal nobody logged: not while asleep, with no meal near its start, not declined."""
    return not (any(s.start <= rise.start < s.end for s in sleep)
                or any(rise.start - MEAL_BEFORE_RISE <= m <= rise.start + MEAL_AFTER_RISE for m in meals)
                or any(abs(rise.start - d) < SAME_RISE for d in declined))


def unlogged_meals(readings, meals, sleep, declined, workouts) -> list[datetime]:
    """When the rises in `readings` say the user ate without logging it: the start of each that nothing else explains
    (`_unexplained`, or one of the `workouts`, as (start, end))."""
    return [r.start for r in find_rises(readings) if _unexplained(r, meals, sleep, declined)
            and not any(start - BEFORE_WORKOUT <= r.start <= end + AFTER_WORKOUT for start, end in workouts)]


# A missed-meal prompt's key is this and its rise's start (UTC ISO), so later ticks can tell which rises were asked about.
MISSED_MEAL_KEY = "missed_meal:"


def missed_meal(state: State) -> list[Candidate]:
    """"Did you eat around 12:00?" for the newest open rise that started after every rise already asked about: one
    prompt per batch of glucose, however many rises it shows (the screen it opens lists them all). The time is the
    rise's start in the phone's zone. Not while asleep: proposed then it would be dropped, so it waits for waking.
    Tapping it opens the missed-meal screen."""
    if asleep(state, trust_signs=True):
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
                          + ("a photo, or a few words about what it was." if state.ai_photos else
                             "or a few words and its calories."), "missed_meal", awake=True)]
    return []


def reminders(state: State) -> list[Candidate]:
    """Each reminder that is due, once (it stays on Home until done). Not while asleep: it goes at the first sign that the
    user is up."""
    if asleep(state, trust_signs=True):
        return []
    return [reminder(r.id, r.title, r.body) for r in state.reminders_due]


def reminder(to_do: str, title: str, body: str) -> Candidate:
    """The message about a to-do."""
    return Candidate("reminder", f"reminder:{to_do}", title, body, awake=True)


def missing_sleep(state: State) -> list[Candidate]:
    """That sleep stopped arriving (`coach/missing_sleep.py`), at the first sign that the owner is up."""
    if state.about_sleep is None or asleep(state, trust_signs=True):
        return []
    return [state.about_sleep]


# The wind-down reminder goes WIND_DOWN_BEFORE the set bedtime: time to put screens away and run the user's check.
WIND_DOWN_BEFORE = timedelta(minutes=30)


def wind_down(state: State) -> list[Candidate]:
    """"Time to wind down", once a night, from WIND_DOWN_BEFORE the set bedtime until bedtime, naming the user's
    device or routine check if they set one. Its key is the bedtime's date, so a bedtime after midnight still sends
    one a night."""
    if state.sleep_window is None:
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
# Clinician flags (AGENTS.md's guardrails): a low under LOW_MG_DL that isn't a compression low; at least HIGH_REPEATS
# readings over HIGH_MG_DL; fasting (the 03:00-06:00 mean) with a median of FASTING_MG_DL or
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


def spans(sessions) -> list[tuple[datetime, datetime]]:
    """Sleep sessions as (start, end) with overlapping or touching ones (pieces, two sources) joined, oldest first.
    The app has this rule too (`HomeRules`; tests/fixtures/home.json)."""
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
    the facts a model writes it from. Not while asleep, nor inside the set sleep window, as for the weigh-in."""
    if (ready := _after_the_night(state)) is None:
        return []
    facts = summary_facts(state, *ready)
    return [Candidate("summary", f"summary:{state.now.date()}", SUMMARY_TITLE, summary_text(facts), facts=facts,
                      awake=True)]


def _after_the_night(state: State) -> tuple[list, datetime] | None:
    """Last night's sleep and when the user woke, once it is time for the morning's messages; None until then."""
    if state.morning is None or asleep(state, trust_signs=True):
        return None
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return None
    at = woke(state)
    if at is None:
        return None
    night = [(a, b) for a, b in spans(state.morning.sleep) if b <= state.now]
    if not any(b - a >= NIGHT for a, b in night) and state.now < seen_up(state, at) + SUMMARY_WAIT:
        return None
    return night, at


# With the morning summary off, clinician flags go on their own (#108): a choice about a summary mustn't silence a
# health warning. Its key is this, the date, and the newest reading looked at, where the next morning's look starts.
FLAGS_KEY = "flags:"
FLAGS_TITLE = "About your glucose"
# For someone with no set sleep times and no sleep recorded, nothing tells when they woke: from this hour then.
FLAGS_FROM = time(9)


def flags_told(sent_keys, day) -> bool:
    """Whether this day's flags were looked at, on their own or in the summary."""
    return f"summary:{day}" in sent_keys or any(k.startswith(f"{FLAGS_KEY}{day}:") for k in sent_keys)


def morning_flags(state: State) -> Candidate | None:
    """The morning's look for clinician flags while the summary is off, when the summary would have gone: the message, with
    an empty body when there is nothing to flag; None when it isn't time. The server records an empty one too, so each
    morning looks once and each reading is told once."""
    today = state.now.date()
    if state.morning is None or "sleep" in state.modules or not goes("flags", state.modules) \
            or flags_told(state.sent_keys, today):
        return None
    if _after_the_night(state) is None and not (
            state.sleep_window is None and state.now.time() >= FLAGS_FROM and not asleep(state, trust_signs=True)
            and woke(state) is None):
        return None
    readings = _local_readings(state)
    if not readings:
        return None
    told = [datetime.fromisoformat(k.removeprefix(FLAGS_KEY).split(":", 1)[1]) for k in state.sent_keys
            if k.startswith(FLAGS_KEY)]
    flags = clinician_flags(state, readings, spans(state.morning.sleep), max(told, default=None))
    newest = readings[-1].time.astimezone(timezone.utc).isoformat()
    return Candidate("flags", f"{FLAGS_KEY}{today}:{newest}", FLAGS_TITLE, " ".join(flags), awake=True)


def flags_alone(state: State) -> list[Candidate]:
    """The clinician flags as a message of their own, if there are any (`morning_flags`)."""
    look = morning_flags(state)
    return [look] if look and look.body else []


def _local_readings(state: State) -> list:
    return [metrics.Reading(r.at.astimezone(state.now.tzinfo), r.mg_dl) for r in one_source(state.morning.glucose)]


def seen_up(state: State, since: datetime) -> datetime:
    """When the user was first seen up since `since` (the set wake time): the first unlock or step record after it.
    Steps older than LOOKBACK are gone from the state; then `since`, which is longer ago than that."""
    signs = [u for u in [state.first_unlock] if u and u >= since] + [r.start for r in state.recent_steps if r.end > since]
    return max(since, min(signs, default=since))


def summary_facts(state: State, night, woke_at: datetime) -> dict:
    """The morning summary's numbers, local to the phone: what the template says and the model is given. Those of a
    module that is off, or of a device they don't have, aren't there at all; null means they haven't arrived."""
    m, zone = state.morning, state.now.tzinfo
    hhmm = lambda t: f"{t.astimezone(zone):%H:%M}"
    readings = _local_readings(state)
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
    with_glucose, with_meals = "glucose" in state.modules and bool(readings or m.has_glucose_sensor), "meals" in state.modules
    yesterday = {}
    if with_meals:
        yesterday.update(eaten_kcal=m.eaten_kcal, target_kcal=m.target_kcal)
    yesterday["steps"] = m.steps
    if with_glucose and with_meals:
        yesterday["biggest_meal_rise"] = None if top is None else {
            "meal_at": hhmm(top.time), "rise_mg_dl": round(top.rise), "peak_mg_dl": round(top.peak),
            "peak_clipped": top.peak >= CLIPPED_AT, "back_to_baseline_min": top.minutes_to_baseline}
    return {
        "date": state.now.date().isoformat(),
        **({"sleep": {"asleep_minutes": sum(_mins(b - a) for a, b in night), "from": hhmm(night[0][0]),
                      "to": hhmm(night[-1][1])} if night else None} if night or m.has_watch else {}),
        **({"overnight_glucose": glucose} if with_glucose else {}),
        "yesterday": yesterday,
        "flags": clinician_flags(state, readings, spans(m.sleep)) if with_glucose else [],
    }


def clinician_flags(state: State, readings: list, sleep, told: datetime | None = None) -> list[str]:
    """A sentence for each clinician flag that fires (see LOW_MG_DL), each suggesting contacting a clinician.
    `readings` are one source's, local, oldest first; `sleep` the sleep spans, for telling compression lows.
    `told`: the newest reading an earlier message looked at; lows and highs up to it aren't told again."""
    now = state.now
    recent = [r for r in readings if r.time >= now - FLAG_LOOKBACK]
    flags = []
    real = [min(low, key=lambda r: r.mgdl) for low in lows(recent)
            if (told is None or low[-1].time > told) and not is_compression(readings, sleep, state.sleep_window, low)]
    if real:
        low = min(real, key=lambda r: r.mgdl)
        flags.append(f"Glucose read {low.mgdl:.0f} mg/dL at {low.time:%H:%M} {_day_word(now, low.time)}, under "
                     f"{LOW_MG_DL} and not from lying on the sensor. Worth telling your clinician, and sooner if you "
                     f"felt shaky, sweaty or unwell.")
    over = [r.time for r in recent if r.mgdl > HIGH_MG_DL]
    highs = len(over)
    if highs >= HIGH_REPEATS and (told is None or over[-1] > told):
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


def lows(readings: list) -> list[list]:
    """The runs of readings under LOW_MG_DL that count as a low (see LOW_READINGS), oldest first, also compression lows."""
    runs, run = [], []
    for r in readings:
        if r.mgdl < LOW_MG_DL:
            if run and r.time - run[-1].time > LOW_GAP:
                runs.append(run)
                run = []
            run.append(r)
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    return [low for low in runs if len(low) >= LOW_READINGS]


def is_compression(readings: list, sleep, window: SleepWindow | None, low: list) -> bool:
    """Whether a low (its readings) is a compression low: it started while asleep (a sleep span, or the set sleep window),
    came on fast and was over within COMPRESSION_MAX (see COMPRESSION_FALL)."""
    start = low[0].time
    asleep_then = any(a <= start < b for a, b in sleep) or (window is not None and start.time() in window)
    return asleep_then and is_fast_and_short(readings, low)


def is_fast_and_short(readings: list, low: list) -> bool:
    """Whether a low is a compression low if they were asleep."""
    start, bottom = low[0].time, min(r.mgdl for r in low)
    fast = any(start - COMPRESSION_WITHIN <= r.time < start and r.mgdl >= bottom + COMPRESSION_FALL for r in readings)
    return fast and low[-1].time - start <= COMPRESSION_MAX


def _day_word(now: datetime, t: datetime) -> str:
    days = (now.date() - t.date()).days
    return {0: "today", 1: "yesterday"}.get(days, f"on {t:%a %d %b}")


def summary_text(facts: dict) -> str:
    """The morning summary as a template writes it, flags last: what goes when the model can't write it."""
    parts = []
    sleep = facts.get("sleep")
    if sleep:
        parts.append(f"Slept {sleep['asleep_minutes'] // 60} h {sleep['asleep_minutes'] % 60} min "
                     f"({sleep['from']}-{sleep['to']}).")
    elif "sleep" in facts:
        parts.append("Last night's sleep hasn't arrived yet.")
    g = facts.get("overnight_glucose")
    if g:
        parts.append(f"Overnight glucose averaged {g['mean_mg_dl']} mg/dL, {g['time_in_70_140_pct']}% in 70-140, "
                     f"variability {g['cv_pct']:.0f}% (readings up to {g['to']} so far).")
    elif "overnight_glucose" in facts:
        parts.append("No overnight glucose has arrived yet.")
    y = facts["yesterday"]
    eaten = ""
    if "eaten_kcal" in y:
        eaten = f"{y['eaten_kcal']} kcal eaten" + (f" against a {y['target_kcal']} target" if y["target_kcal"] else "") + ", "
    parts.append(f"Yesterday: {eaten}{y['steps']} steps.")
    rise = y.get("biggest_meal_rise")
    if rise:
        back = (f"back to baseline in {rise['back_to_baseline_min']} min" if rise["back_to_baseline_min"] is not None
                else "not back to baseline within 3 h")
        more = " or more" if rise["peak_clipped"] else ""
        parts.append(f"Biggest rise after a meal: +{rise['rise_mg_dl']} mg/dL{more} after {rise['meal_at']}, {back}.")
    return " ".join(parts + facts["flags"])


def weekly_report(state: State) -> list[Candidate]:
    """"Your weekly report", on the report's day (weekly.WEEKLY_DAY) once the user is up after a night, as for the
    weigh-in: this week against the week before, and any change to the target (see weekly.recalibrate)."""
    if state.week is None or asleep(state, trust_signs=True):
        return []
    if state.sleep_window is not None and state.now.time() in state.sleep_window:
        return []
    if woke(state) is None:
        return []
    facts = weekly.facts(state.week)
    return [Candidate("weekly", f"weekly:{state.week.today}", weekly.TITLE,
                      weekly.text(facts, "glucose" in state.modules),
                      facts=facts, awake=True)]


# The rules the server runs, in no particular order: `decide` sorts by priority.
RULES = (meal_prompt, weigh_in, measure, walk, missed_meal, wind_down, reminders, missing_sleep, morning_summary, flags_alone, weekly_report)


@dataclass(frozen=True)
class Decision:
    """What to do with this tick's proposals: `send` now, `hold` until the user wakes (summaries proposed while
    asleep), `drop` for good (time-bound prompts proposed while asleep)."""
    send: list[Candidate]
    hold: list[Candidate]
    drop: list[Candidate]


def decide(state: State, rules, write=lambda c: c) -> Decision:
    """Every rule's proposals, less any already sent, held or dropped, or of a module that is off
    (`NEEDS`), as `write` puts them (the tone check: None drops a proposal before it can take a place).

    Awake: the held summaries and the proposals, highest priority first, as many as the day's cap still allows, are
    sent. A proposal that misses out is not queued: its rule proposes it again on a later tick if it still applies; a
    held summary that misses out stays held. Asleep: summaries are held and everything else dropped, except a proposal
    whose rule has checked that the user is up (`awake`), which is sent if the cap allows."""
    new, keys = [], set()
    for rule in rules:
        for c in rule(state):
            if c.kind not in KINDS or not goes(c.kind, state.modules) or c.key in state.sent_keys or c.key in keys:
                continue
            keys.add(c.key)
            new.append(c)
    if asleep(state):
        up = sorted((w for c in new if c.awake and (w := write(c)) is not None), key=lambda c: KINDS.index(c.kind))
        return Decision(up[:cap_left(state.sent_today)],
                        [w for c in new if not c.awake and c.kind in DEFERRED and (w := write(c)) is not None],
                        [c for c in new if not c.awake and c.kind not in DEFERRED])
    proposed = [c for c in state.held if goes(c.kind, state.modules)] + [w for c in new if (w := write(c)) is not None]
    proposed.sort(key=lambda c: KINDS.index(c.kind))
    return Decision(proposed[:cap_left(state.sent_today)], [], [])


def cap_left(sent_today) -> int:
    """How many more may go out today, given the kinds sent so far on the phone's day: those in UNCAPPED don't count."""
    return max(0, DAILY_CAP - sum(1 for kind in sent_today if kind not in UNCAPPED))
