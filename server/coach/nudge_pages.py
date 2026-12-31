"""Changes worth mentioning to the doctor, on the owner's page and its charts (#138): the card, the words, "Leave these days out" and "Count
these days again" (#199). The approved wireframes `chart`, `ch-steps` and `rs-*`. Everyone in the circle sees them, and nobody is sent a
message. It says what changed and that there can be ordinary reasons, never what it means (ADR 0000)."""
from datetime import date, timedelta
from functools import partial

from coach import nudges
from coach.blood_pressure import SHOWN as PRESSURE_SHOWN, AboveTarget
from coach.changes import listed
from coach.medicines import day_name
from coach.nudges import HEART, SLEEP, STEPS, WEIGHT, Nudge
from coach.overview import SHOWN, Tap
from coach.store import CHANGES
from coach.web import Page, Place, Stop, Visit, _back, _button, _card, _go, _link, _p, _page, _refused, length_said

# What each is about: its chart's path, and the word on the button that opens it.
PATHS = {STEPS: "/steps", HEART: "/heart-rate", SLEEP: "/sleep", WEIGHT: "/weight"}
CALLED = {STEPS: "steps", HEART: "resting heart rate", SLEEP: "sleep", WEIGHT: "weight"}
# Ordinary reasons there can be. None of them an illness: this page doesn't guess at one.
REASONS = {STEPS: "like bad weather or a trip", HEART: "like hot weather, stress or poor sleep", SLEEP: "like a noisy night, visitors or a trip",
           WEIGHT: "like another scale, heavier clothes or another time of day"}
# How old the days may be that are left out: those of a page left open for a while too.
EXPLAINED_WITHIN = nudges.LONGEST + timedelta(days=SHOWN)


def card(place: Place, found: list[Nudge], pressure: AboveTarget | None) -> str:
    """What stands on top of the overview; nothing without a nudge. `pressure`: the one about blood pressure, if there is one. Its chart is in
    `coach/blood_pressure_pages.py`."""
    if not found and not pressure:
        return ""
    return _card("<strong>Worth mentioning to the doctor</strong>", _p(_above_target(pressure)) if pressure else "",
                 *(_p(f"{_sentence(n, today_there(place))}.") for n in found),
                 _link(f"{place.path}/blood-pressure", "See blood pressure") if pressure else "",
                 *(_link(place.path + PATHS[n.about], f"See {CALLED[n.about]}") for n in found))


def today_there(place: Place) -> date:
    """The owner's day: a page says "today" and "yesterday" by it."""
    return place.coach._day(place.coach.zone)[0]


def _above_target(pressure: AboveTarget) -> str:
    if pressure.measured == PRESSURE_SHOWN:
        return f"Blood pressure was above the target on {pressure.days} of the last {PRESSURE_SHOWN} days."
    return f"In the last {PRESSURE_SHOWN} days, blood pressure was above the target on {pressure.days} of the {pressure.measured} days it was measured."


def _sentence(n: Nudge, today: date) -> str:
    """The heading as the card says it."""
    how_long = f"for {len(n.days)} days in a row" if n.is_running else f"on {len(n.days)} days"
    return {STEPS: f"Steps were lower than usual {how_long}", HEART: f"Resting heart rate was higher than usual {how_long}",
            SLEEP: "Sleep was shorter than usual over the last 7 days"}.get(n.about) or heading(n, today)


def heading(n: Nudge, today: date) -> str:
    """`today`: the owner's day, for "yesterday"."""
    many = len(n.days)
    if n.about == STEPS:
        return f"Fewer steps than usual for {many} days in a row" if n.is_running else f"Fewer steps than usual on {many} days"
    if n.about == HEART:
        return f"Resting heart rate higher than usual for {many} days in a row" if n.is_running else f"Resting heart rate higher than usual on {many} days"
    if n.about == SLEEP:
        return "Shorter sleep than usual over the last 7 days"
    return f"Weight is {abs(n.change):.1f} kg {'more' if n.change > 0 else 'less'} than {day_name(n.earlier, today, on=True)}"


def compared(whose: str, n: Nudge, today: date) -> str:
    """How far from the usual it is. `whose`: "Mum's", "your". `today`: as in `heading`."""
    if n.about == STEPS:
        # In the order they come; more than a few are too many to name.
        weekdays = list(dict.fromkeys(f"{d.day:%A}" for d in n.days))
        return f"About {-100 * n.change:.0f}% fewer than {whose} usual {listed(weekdays) if len(weekdays) <= 4 else 'for those weekdays'}."
    if n.about == HEART:
        return f"About {n.change:.0f} beats a minute more than {whose} usual {n.usual:.0f}."
    if n.about == SLEEP:
        return f"About {length_said(-n.change)} a night less than {whose} usual {length_said(n.usual)}, on average over {len(n.days)} nights."
    return f"{n.days[-1].value:.1f} kg {day_name(n.days[-1].day, today, on=True)}. {n.usual:.1f} kg {day_name(n.earlier, today, on=True)}."


def ordinary(n: Nudge) -> str:
    return f"There can be many ordinary reasons, {REASONS[n.about]}. If it goes on, it’s worth mentioning to the doctor."


def under_chart(place: Place, n: Nudge | None) -> list[str]:
    """What follows the chart: the ordinary reasons there can be, and what someone can do."""
    if n is None:
        return []
    return [_p(ordinary(n)),
            _button(f"{place.path}{PATHS[n.about]}/reason", f"Leave these {_noun(n.about)}s out", "o", days=",".join(d.day.isoformat() for d in n.days)) if place.may_change else ""]


def left_out(web, place: Place, about: str) -> list[str]:
    """A box for each time someone left days out, while any of them is on the chart: who, which days, and the way to count them again."""
    return [_card(_p(_said(web, place, about, tap)),
                  _link(_undo_path(place, about, tap), f"Count {_these(about, len(tap.days))} again") if place.may_change else "")
            for tap in place.coach.overview.taps(about) if _is_shown(place, about, tap)]


def _noun(about: str) -> str:
    return "weight" if about == WEIGHT else "day"


def _these(about: str, many: int) -> str:
    return f"this {_noun(about)}" if many == 1 else f"these {_noun(about)}s"


def _undo_path(place: Place, about: str, tap: Tap) -> str:
    return f"{place.path}{PATHS[about]}/left-out/{tap.id}"


def _said(web, place: Place, about: str, tap: Tap) -> str:
    """Such as "You left out the days from 11 January to yesterday, when Mum walked less than usual."."""
    today = today_there(place)
    said = lambda day: {0: "today", 1: "yesterday"}.get((today - day).days) or f"{day.day} {day:%B}"
    who = "You" if tap.person == place.person else web._store.name_then(place.circle, tap.person, tap.at, place.person)
    first, last = said(tap.days[0]), said(tap.days[-1])
    if about == WEIGHT:
        return f"{who} left out the weights from {first} to {last}." if first != last else f"{who} left out the weight from {first}."
    is_owner = tap.person == place.coach.data.owner_id
    they, whose = ("you", "your") if place.is_mine else ("they", "their") if is_owner else (place.name, place.whose)
    what = {STEPS: f"{they} walked less", HEART: f"{whose} resting heart rate was higher", SLEEP: f"{they} slept less"}[about]
    return f"{who} left out {f'the days from {first} to {last}' if first != last else first}, when {what} than usual."


def _leave_out(about: str, web, visit: Visit, place: Place) -> Page:
    """For the days the page showed, whatever has come in since."""
    today = today_there(place)
    try:
        days = [date.fromisoformat(day) for day in visit.form.get("days", "").split(",")]
    except ValueError:
        raise _refused("Those days didn’t arrive")
    if not all(today - EXPLAINED_WITHIN <= day <= today for day in days):
        raise _refused("Those days are too long ago")
    tap = place.coach.overview.explain(about, days, place.person)
    many = len(tap.days if tap else set(days))
    these = _these(about, many)
    return _page(200, f"{these.capitalize()} {'is' if many == 1 else 'are'} left out", _p(f"{'It' if many == 1 else 'They'} won’t be brought up again."),
                 _link(place.path + PATHS[about], "OK", ""), _button(_undo_path(place, about, tap), "Undo", "o") if tap and _is_shown(place, about, tap) else "")


def _is_shown(place: Place, about: str, tap: Tap) -> bool:
    return not set(tap.days).isdisjoint(place.coach.overview.shown(about, place.coach.zone))


def _tap(place: Place, about: str, entry: int) -> Tap:
    """The one a page or form is about, if it can still be undone."""
    tap = next((t for t in place.coach.overview.taps(about) if t.id == entry), None)
    if tap is None:
        raise _undone(place, about)
    if not _is_shown(place, about, tap):
        raise _refused(f"Those {_noun(about)}s are too long ago")
    return tap


def _undone(place: Place, about: str) -> Stop:
    return Stop(_page(410, "This has already been undone", _link(place.path + PATHS[about], "OK", "")))


def _ask(about: str, web, visit: Visit, place: Place, entry: int) -> Page:
    tap, chart = _tap(place, about, entry), place.path + PATHS[about]
    them = "it" if len(tap.days) == 1 else "them"
    return _page(200, f"Count {_these(about, len(tap.days))} again?", _back(chart), _p(_said(web, place, about, tap)),
                 _p(f"If you count {them}, we may suggest mentioning {'the change' if about == WEIGHT else 'this'} to the doctor."),
                 _button(_undo_path(place, about, tap), f"Yes, count {them} again"), _link(chart, f"No, leave {them} out"))


def _count_again(about: str, web, visit: Visit, place: Place, entry: int) -> Page:
    """For "Undo" and "Yes, count them again"."""
    if not place.coach.overview.count_again(about, _tap(place, about, entry), place.person):
        raise _undone(place, about)
    return _go(place.path + PATHS[about])


# As `web.PEOPLE_ROUTES`; the `<id>` is that of the tap that left the days out. Both ways change what is usual for everyone who looks, so
# they take someone who may change things.
NUDGE_ROUTES = tuple(route for about, path in PATHS.items() for route in (
    ("POST", f"{path}/reason", CHANGES, partial(_leave_out, about)),
    ("GET", f"{path}/left-out/<id>", CHANGES, partial(_ask, about)),
    ("POST", f"{path}/left-out/<id>", CHANGES, partial(_count_again, about))))
