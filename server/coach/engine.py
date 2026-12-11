"""The coach engine: a pure decision function. Given the state and the time, it returns the notifications to send now.

Rules (meal prompts; later tickets: weigh-in, walks, wind-down, summaries) each look at the state and propose
candidates; `decide` keeps at most DAILY_CAP a day, the higher priority first, and never sends the same key twice.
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


@dataclass(frozen=True)
class State:
    """What the rules and the cap look at. `now` is local to the phone's zone. `sent_today` lists the kinds sent so
    far on the phone's day (test messages aside); `sent_keys` the keys sent today and yesterday. `meal_windows` are
    the user's usual meal times; `meals_today` when today's logged meals were eaten, each local to where it was eaten."""
    now: datetime
    sent_today: tuple[str, ...]
    sent_keys: frozenset[str]
    meal_windows: tuple[MealWindow, ...] = ()
    meals_today: tuple[datetime, ...] = ()


def meal_prompt(state: State) -> list[Candidate]:
    """"Have you eaten?" once per meal window: from halfway through it until it ends, unless a meal eaten in the
    window is logged. Tapping it opens the camera."""
    now = state.now.time()
    for w in state.meal_windows:
        if any(w.start <= meal.time() < w.end for meal in state.meals_today):
            continue
        start = datetime.combine(state.now.date(), w.start)
        halfway = (start + (datetime.combine(state.now.date(), w.end) - start) / 2).time()
        if halfway <= now < w.end:
            return [Candidate("meal_prompt", f"meal_prompt:{state.now.date()}:{w.name.casefold()}", "Have you eaten?",
                              f"If {w.name} has happened, tap to photograph your plate and see what's left for today.",
                              "camera")]
    return []


# The rules the server runs, in no particular order: `decide` sorts by priority.
RULES = (meal_prompt,)


def decide(state: State, rules, write=lambda c: c) -> list[Candidate]:
    """The notifications to send now: every rule's proposals, less any already sent, as `write` puts them (the tone
    check: None drops a proposal before it can take a place), highest priority first, as many as the day's cap still
    allows. A proposal that misses out is dropped, not queued: its rule proposes it again on a
    later tick if it still applies."""
    proposed, keys = [], set()
    for rule in rules:
        for c in rule(state):
            if c.kind not in KINDS or c.key in state.sent_keys or c.key in keys:
                continue
            keys.add(c.key)
            if (written := write(c)) is not None:
                proposed.append(written)
    proposed.sort(key=lambda c: KINDS.index(c.kind))
    return proposed[:max(0, DAILY_CAP - len(state.sent_today))]
