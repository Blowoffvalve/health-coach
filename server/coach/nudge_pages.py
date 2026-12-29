"""Changes worth mentioning to the doctor, on the owner's page and its charts (#138): the card, the words, "There's a reason for this", and
the page to print. The approved wireframes `chart` and `ch-steps`. Everyone in the circle sees them, and nobody is sent a message. It says what
changed and that there can be ordinary reasons, never what it means (ADR 0000)."""
from datetime import date, timedelta
from functools import partial

from coach import nudges
from coach.changes import listed
from coach.copy_pages import _chart, _table
from coach.export import Series
from coach.medicines import day_name
from coach.nudges import HEART, SLEEP, STEPS, WEIGHT, Nudge
from coach.overview import SHOWN
from coach.store import CHANGES, VIEWS
from coach.web import Page, Place, Stop, Visit, _back, _button, _card, _h2, _link, _p, _page, _refused, _small, day_said, length_said

# What each is about: its chart's path, and the word on the button that opens it.
PATHS = {STEPS: "/steps", HEART: "/heart-rate", SLEEP: "/sleep", WEIGHT: "/weight"}
CALLED = {STEPS: "steps", HEART: "resting heart rate", SLEEP: "sleep", WEIGHT: "weight"}
# Ordinary reasons there can be. None of them an illness: this page doesn't guess at one.
REASONS = {STEPS: "like bad weather or a trip", HEART: "like hot weather, stress or poor sleep", SLEEP: "like a noisy night, visitors or a trip",
           WEIGHT: "like another scale, heavier clothes or another time of day"}
# How old the days may be that a reason is given for: those of a page left open for a while too.
EXPLAINED_WITHIN = nudges.LONGEST + timedelta(days=SHOWN)


def card(place: Place, found: list[Nudge]) -> str:
    """What stands on top of the overview; nothing without a nudge."""
    if not found:
        return ""
    return _card("<strong>Worth mentioning to the doctor</strong>", *(_p(f"{_sentence(n, today_there(place))}.") for n in found),
                 *(_link(place.path + PATHS[n.about], f"See {CALLED[n.about]}") for n in found))


def today_there(place: Place) -> date:
    """The owner's day: a page says "today" and "yesterday" by it."""
    return place.coach._day(place.coach.zone)[0]


def _sentence(n: Nudge, today: date) -> str:
    """The heading as the card says it."""
    how_long = f"for {len(n.days)} days in a row" if n.is_running else f"on {len(n.days)} days"
    return {STEPS: f"Steps were lower than usual {how_long}", HEART: f"Resting heart rate was higher than usual {how_long}",
            SLEEP: "Sleep was shorter than usual over the last 7 days"}.get(n.about) or heading(n, today)


def heading(n: Nudge, today: date | None = None) -> str:
    """`today`: as in `_on`."""
    many = len(n.days)
    if n.about == STEPS:
        return f"Fewer steps than usual for {many} days in a row" if n.is_running else f"Fewer steps than usual on {many} days"
    if n.about == HEART:
        return f"Resting heart rate higher than usual for {many} days in a row" if n.is_running else f"Resting heart rate higher than usual on {many} days"
    if n.about == SLEEP:
        return "Shorter sleep than usual over the last 7 days"
    return f"Weight is {abs(n.change):.1f} kg {'more' if n.change > 0 else 'less'} than {_on(n.basis[0][0], today)}"


def compared(whose: str, n: Nudge, today: date | None = None) -> str:
    """How far from the usual it is. `whose`: "Mum's", "your". `today`: as in `_on`."""
    if n.about == STEPS:
        # In the order they come; more than a few are too many to name.
        weekdays = list(dict.fromkeys(f"{d.day:%A}" for d in n.days))
        return f"About {-100 * n.change:.0f}% fewer than {whose} usual {listed(weekdays) if len(weekdays) <= 4 else 'for those weekdays'}."
    if n.about == HEART:
        return f"About {n.change:.0f} beats a minute more than {whose} usual {n.usual:.0f}."
    if n.about == SLEEP:
        return f"About {length_said(-n.change)} a night less than {whose} usual {length_said(n.usual)}, on average over {len(n.days)} nights."
    return f"{n.days[-1].value:.1f} kg {_on(n.days[-1].day, today)}. {n.usual:.1f} kg {_on(n.basis[0][0], today)}."


def ordinary(n: Nudge) -> str:
    return f"There can be many ordinary reasons, {REASONS[n.about]}. If it goes on, it’s worth mentioning to the doctor."


def under_chart(place: Place, n: Nudge | None) -> list[str]:
    """What follows the chart: the ordinary reasons there can be, and what someone can do."""
    if n is None:
        return []
    here = place.path + PATHS[n.about]
    return [_p(ordinary(n)), _link(f"{here}/print", "Print this for the doctor"),
            _button(f"{here}/reason", "There’s a reason for this", "o", days=",".join(d.day.isoformat() for d in n.days)) if place.may_change else ""]


def _give_reason(about: str, web, visit: Visit, place: Place) -> Page:
    """For the days the page showed, whatever has come in since."""
    today = today_there(place)
    try:
        days = [date.fromisoformat(day) for day in visit.form.get("days", "").split(",")]
    except ValueError:
        raise _refused("Those days didn’t arrive")
    if not all(today - EXPLAINED_WITHIN <= day <= today for day in days):
        raise _refused("Those days are too long ago")
    place.coach.overview.explain(about, days, place.person)
    return _page(200, "Thank you", _p("These days won’t be brought up again."), _link(place.path, "OK", ""))


# To print --------------------------------------------------------------------------------

def _print_page(about: str, web, visit: Visit, place: Place) -> Page:
    """Every reading the nudge rests on: its own days, and those the usual is worked out from. Like the page of `coach/copy_pages.py`, but it
    holds only what explains the nudge that everyone in the circle sees, so it is a link and the owner isn't told."""
    up = _back(place.path + PATHS[about], "Back")
    n = place.coach.overview.nudge(about, place.coach.zone)
    if n is None:
        raise Stop(_page(410, "There’s nothing to print any more", up))
    said, unit = {STEPS: (lambda v: f"{v:,.0f}", "Steps"), HEART: (lambda v: f"{round(v, 1):g}", "Beats a minute"),
                  SLEEP: (length_said, "Sleep"), WEIGHT: (lambda v: f"{v:.1f}", "kg")}[about]
    day = lambda d: f"{d:%A} {day_said(d)}"
    readings = sorted((dict(n.basis) | {d.day: d.value for d in n.days}).items())
    if about == WEIGHT:
        tables = [_table(("Day", unit), [(day(d.day), said(d.value)) for d in n.days])]
    else:
        usual = {STEPS: "Usual means the same weekday over the 8 weeks before: the middle one of them. These are those days:",
                 HEART: "Usual means the last 4 weeks: the middle one of these days:",
                 SLEEP: "Usual means the last 4 weeks: the middle one of these nights. Each is shown by the morning it ended."}[about]
        tables = [_table(("Day", unit, "Usually"), [(day(d.day), said(d.value), said(d.usual)) for d in n.days]),
                  _h2("What’s usual"), _p(usual), _table(("Day", unit), [(day(d), said(v)) for d, v in n.basis]),
                  _small("Days with missing data, or with a reason someone gave, are left out.")]
    return _page(200, heading(n), up, _p(f"{web._store.owner_name(place.circle, -1)}. {compared('the', n)}"),
                 '<button class="b" id="print" hidden>Print or save as PDF</button>',
                 _chart(Series(tuple(readings)), readings[0][0], readings[-1][0]), *tables, _p(ordinary(n)),
                 _small("From the family coach app: what the person’s devices sent and what was typed in. It isn’t a medical record."))


def _on(day: date, today: date | None) -> str:
    """As pages name a day: "on 28 November", "yesterday". `today`: None for the page to print, which is read later and keeps the dates."""
    return day_name(day, today, on=True) if today else f"on {day.day} {day:%B}"


# As `web.PEOPLE_ROUTES`. A reason changes what is usual for everyone who looks, so it takes someone who may change things.
NUDGE_ROUTES = tuple(route for about, path in PATHS.items() for route in (
    ("POST", f"{path}/reason", CHANGES, partial(_give_reason, about)),
    ("GET", f"{path}/print", VIEWS, partial(_print_page, about))))
