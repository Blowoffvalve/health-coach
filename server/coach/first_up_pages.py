"""When the owner is first up, and the settings for the alert that they aren't up yet (#137): the approved wireframes `ch-up` and
`up-set`. Everyone in the circle sees the same chart. It never says what a change means."""
from coach.changes import about_minute, clock_at, hours
from coach.first_up import ALL_DAYS, SET, WEEKDAY, Day
from coach.store import VIEWS
from coach.web import (Page, Place, Stop, Visit, _back, _choice, _form_to, _go, _group, _h2, _link, _p, _page, _refused, _row, _rows, _select, _small,
                       _submit, _whole_typed)

# How far the days shown must be from their usual, on average, before the page says so, in minutes, and how many of them it takes.
APART, COMPARED = 30, 4
# The chart runs over at least this many hours.
CHART_HOURS = 5


def line(place: Place) -> str | None:
    """The overview's line, also the way to the alert's settings; None with neither a sign nor a time they are expected up."""
    today = place.coach.first_up.today()
    if today.up is None and today.expected is None:
        return None
    return _row("First up today", _today(today), f"{place.path}/first-up")


def _today(today: Day) -> str:
    up = clock_at(today.minutes) if today.up else "No sign of it yet"
    if today.expected is None:
        return up
    at = f"at about {about_minute(today.expected.minutes)}" if today.up is None else f"about {about_minute(today.expected.minutes)}"
    return f"{up}. " + {WEEKDAY: f"Usually {at} on a {today.day:%A}", ALL_DAYS: f"Usually {at}, counting all weekdays",
                        SET: f"The set wake time is {clock_at(today.expected.minutes)}"}[today.expected.basis]


def chart_page(web, visit: Visit, place: Place) -> Page:
    first_up, back = place.coach.first_up, _back(place.path, "Back" if place.is_mine else place.name)
    days, months = first_up.week(), first_up.months()
    change = _link(f"{place.path}/first-up/alert", "Change the “not up yet” alert")
    if not days:
        raise Stop(_page(410, "Nothing has been recorded lately", back, change))
    who, are = ("you", "You’re") if place.is_mine else (place.name, f"{place.name} is")
    bases = {d.expected.basis for d in days if d.expected}
    first, last = _hours(days)
    compared = [d.minutes - d.expected.minutes for d in days if d.up and d.expected and d.expected.basis != SET]
    apart = sum(compared) / len(compared) if len(compared) >= COMPARED else None
    heading = (f"When {who} {'are' if place.is_mine else 'is'} first up" if apart is None else f"{are} getting up at about the usual time" if abs(apart) < APART
               else f"{are} getting up {'later' if apart > 0 else 'earlier'} than usual")
    return _page(200, heading, back, _p(f"Today: {_today(first_up.today())}."), _h2("Last 7 days, to yesterday"),
                 _marks(days, first, last),
                 _small(f"Block: when {who} {'were' if place.is_mine else 'was'} first up. Upright line: the usual for that day."
                        f" Each row runs from {clock_at(first * 60)} to {clock_at(last * 60 % (24 * 60))}."),
                 _small(f"Usual means the same weekday over {place.whose} last 8 weeks.") if WEEKDAY in bases else "",
                 _small(f"“Counting all weekdays” means every day of {place.whose} last 8 weeks, because there aren’t enough of that weekday"
                        " yet.") if ALL_DAYS in bases else "",
                 _small("Where there aren’t enough days yet, the set wake time stands in for the usual.") if SET in bases else "",
                 *([_h2("Month by month"), _rows(*(_row(f"{month:%B %Y}", f"Usually about {about_minute(minutes)}") for month, minutes in months))] if months else []),
                 _small("First up is the day’s first sign: using the phone, steps, or the end of a night’s sleep."), change)


def _hours(days: list[Day]) -> tuple[int, int]:
    """From which hour to which the chart runs."""
    shown = [m for d in days for m in (d.minutes, d.expected and d.expected.minutes) if m is not None]
    if not shown:
        return 5, 10
    first, last = min(shown) // 60, max(shown) // 60 + 1
    last = min(24, max(last, first + CHART_HOURS))
    return min(first, last - CHART_HOURS), last


def _marks(days: list[Day], first: int, last: int) -> str:
    """A line for each day. The words say all of it, so the drawing is hidden from screen readers."""
    at, lines = lambda minutes: 100 * (minutes - first * 60) / ((last - first) * 60), []
    for d in days:
        usually = d.expected and at(d.expected.minutes)
        under = d.expected and {WEEKDAY: f"Usually {about_minute(d.expected.minutes)}", ALL_DAYS: f"Usually {about_minute(d.expected.minutes)}, counting all weekdays",
                             SET: f"Set wake time {clock_at(d.expected.minutes)}"}[d.expected.basis]
        drawn = (f'<path class="axis" d="M0 5H100"/>' + (f'<path class="usual" d="M{usually:.1f} 0V10"/>' if d.expected else "")
                 + (f'<rect class="mark" x="{min(97, max(0, at(d.minutes) - 1.5)):.1f}" y="2" width="3" height="6"/>' if d.up else ""))
        lines.append(f'<div><span>{d.day:%a}</span><svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true">{drawn}</svg>'
                     f'<b>{clock_at(d.minutes) if d.up else "–"}</b>{_small("Nothing recorded" if not d.up else under or "") if under or not d.up else ""}</div>')
    return f'<div class="bars times">{"".join(lines)}</div>'


# The alert's settings ------------------------------------------------------------------

def settings_page(web, visit: Visit, place: Place) -> Page:
    """How much later than usual, for whoever may change it, and whether they are told themselves, for a caregiver."""
    after, me = place.coach.data.about("not_up_after"), None if place.is_mine else web._store.caregiver(place.circle, place.person)
    ask = "How much later than usual before we tell people?"
    parts = [_select("hours", ask, {str(n): hours(n) if n else "Never tell" for n in range(13)}, str(after)) if place.may_change else
             _p(f"The people {place.name} shares with are told {hours(after)} after the usual time." if after else "Nobody is told: it is off for everyone.")]
    if me:
        parts.append(_group("Just for you", _choice("me", 1, "Tell me", checked=me.not_up), _choice("me", 0, "Don’t tell me", checked=not me.not_up)))
    return _page(200, "If you aren’t up as usual" if place.is_mine else f"If {place.name} isn’t up as usual", _back(f"{place.path}/first-up", "First up"),
                 _form_to(f"{place.path}/first-up/alert", *parts, _submit("Save")))


def save_settings(web, visit: Visit, place: Place) -> Page:
    form = visit.form
    if place.may_change:
        after = _whole_typed(form.get("hours", ""))
        if after is None or after > 12:
            raise _refused("Pick never, or 1 to 12 hours")
        place.change("not_up", {"hours": after})
    if not place.is_mine and form.get("me") in ("0", "1"):
        web._store.set_not_up(place.circle, place.person, form["me"] == "1")
    return _go(f"{place.path}/first-up/alert" if not place.coach.first_up.week() else f"{place.path}/first-up")


# As `web.PEOPLE_ROUTES`.
FIRST_UP_ROUTES = (
    ("GET", "/first-up", VIEWS, chart_page),
    ("GET", "/first-up/alert", VIEWS, settings_page),
    ("POST", "/first-up/alert", VIEWS, save_settings),
)
