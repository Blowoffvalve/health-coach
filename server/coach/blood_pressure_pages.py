"""The pages for blood pressure (#155): the approved wireframes `ch-bp`, `ch-target`, `bp-list`, `bp-add`, `bp-check`, `bp-remove`,
`bp-high` and `bp-ask`. The same pages for caregivers in a browser and the owner inside the app. Nothing here says what a reading means but
the page about a very high one, which says what to do."""
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from coach.alerts import HIGH
from coach.blood_pressure import GUIDELINE, SHOWN, Day, Reading, Target, problem_with
from coach.changes import listed, when
from coach.errors import ApiError
from coach.store import CARES, CHANGES, VIEWS
from coach.web import (Page, Place, Stop, Visit, _back, _button, _card, _form_to, _go, _h2, _input, _link, _p, _page, _points, _row, _rows, _small,
                       _submit, _tick, _ticks, _whole_typed)

UPPER, LOWER = "Systolic (the upper number)", "Diastolic (the lower number)"
# Apps whose readings can be named.
APPS = {"com.sec.android.app.shealth": "Samsung Health"}
SYMPTOMS = ("Chest pain or back pain", "Short of breath", "Numbness or weakness", "A change in vision", "Trouble speaking")
# The chart, in its own units.
WIDTH, HEIGHT, TOP, BOTTOM = 320, 185, 24, 26
# How many readings the list has, the newest.
LISTED = 100


def line(place: Place) -> str:
    """The overview's line, also the way to type a reading in."""
    newest, target = next(iter(place.coach.blood_pressure.readings(most=1)), None), place.coach.blood_pressure.target
    if newest is None:
        return _row("Blood pressure", "No readings yet", _here(place))
    compared = "" if target is None else f" {'Above' if target.is_passed_by(newest.systolic, newest.diastolic) else 'Not above'} the target"
    return _row("Blood pressure", f"{newest.said}. {_when(place, newest)}." + compared, _here(place))


def _here(place: Place, page: str = "") -> str:
    return f"{place.path}/blood-pressure{page}"


def _on(place: Place) -> None:
    if not place.coach.blood_pressure.is_on:
        raise Stop(_page(410, "Blood pressure is turned off", _back(place.home if place.is_mine else place.path)))


def _zone(place: Place) -> ZoneInfo:
    return ZoneInfo(place.coach.data.time_zone)


def _when(place: Place, reading: Reading) -> str:
    zone = _zone(place)
    return when(reading.at.astimezone(zone), place.coach.clock().astimezone(zone))


def _whose(place: Place) -> str:
    return "My blood pressure" if place.is_mine else f"{place.whose} blood pressure"


# The chart ---------------------------------------------------------------------------

def chart_page(web, visit: Visit, place: Place) -> Page:
    _on(place)
    pressure = place.coach.blood_pressure
    days, target = pressure.week(), pressure.target
    measured = [d for d in days if d.systolic is not None]
    heading = _whose(place)
    if target and measured:
        above = sum(target.is_passed_by(d.systolic, d.diastolic) for d in measured)
        heading = f"{'Above' if above else 'Not above'} the target on {above or 'any'} of {len(measured)} day{'' if len(measured) == 1 else 's'}"
    about = f"Below {GUIDELINE[0]}/{GUIDELINE[1]} for most adults with high blood pressure. Ask {'your' if place.is_mine else place.whose} doctor what’s right for "
    return _page(200, heading, _back(place.path, "Back" if place.is_mine else place.name), *_chart_parts(days, target),
                 _card(_h2("What the guideline says"), _p(f"{about}{'you' if place.is_mine else 'them'}."),
                       _small("American Heart Association and American College of Cardiology, 2025")),
                 _rows(_row("Readings", "See them all" + (", or type one in" if place.may_change else ""), _here(place, "/readings"))),
                 _link(_here(place, "/target"), "Change the target" if target else "Set a target") if place.may_change else "")


def _chart_parts(days: list[Day], target: Target | None) -> list[str]:
    """The chart and what it shows, in words."""
    if all(d.systolic is None for d in days):
        return [_p(f"No readings in the last {SHOWN} days.")]
    return [_chart(days, target), _small(f"The last {SHOWN} days, each day’s average. Circles: systolic, the upper number. Squares: diastolic, the lower"
                                         " number. " + (f"Dashed lines: the target, {target.said}." if target else "Nobody has set a target yet."))]


def _chart(days: list[Day], target: Target | None) -> str:
    measured = [d for d in days if d.systolic is not None]
    numbers = [n for d in measured for n in (d.systolic, d.diastolic)] + ([target.systolic, target.diastolic] if target else [])
    low, high = min(numbers), max(numbers)
    step = (WIDTH - 50) / (len(days) - 1)
    x, y = lambda i: 25 + i * step, lambda v: TOP + (HEIGHT - TOP - BOTTOM - 8) * (high - v) / (high - low)
    drawn = [f'<path class="goal" d="M8 {y(v):.1f}H{WIDTH - 8}"/>' for v in ((target.systolic, target.diastolic) if target else ())]
    for of in ("systolic", "diastolic"):
        path, was = "", False
        for i, d in enumerate(days):
            value = getattr(d, of)
            if value is not None:
                path += f"{'L' if was else 'M'}{x(i):.1f} {y(value):.1f}"
            was = value is not None
        drawn.append(f'<path class="trend" d="{path}"/>')
    for i, d in enumerate(days):
        drawn.append(f'<text x="{x(i):.1f}" y="{HEIGHT - 4}" text-anchor="middle">{d.day:%a}</text>')
        if d.systolic is not None:
            upper, lower = y(d.systolic), y(d.diastolic)
            drawn.append(f'<circle class="mark" cx="{x(i):.1f}" cy="{upper:.1f}" r="4.5"/><rect class="mark" x="{x(i) - 4:.1f}" y="{lower - 4:.1f}" width="8" height="8"/>'
                         f'<text x="{x(i):.1f}" y="{upper - 9:.1f}" text-anchor="middle">{d.systolic:.0f}</text>'
                         f'<text x="{x(i):.1f}" y="{lower - 8:.1f}" text-anchor="middle">{d.diastolic:.0f}</text>')
    said = ", ".join(f"{d.day:%A} {d.systolic:.0f} over {d.diastolic:.0f}" for d in measured)
    return f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{escape(said)}">{"".join(drawn)}</svg>'


def target_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    _on(place)
    there = place.coach.blood_pressure.target
    upper, lower = (there.systolic, there.diastolic) if there else GUIDELINE
    field = lambda name, label, value: _input(name, label, visit.form.get(name, str(value)), inputmode="numeric")
    whose = "your" if place.is_mine else place.whose
    return _page(400 if problem else 200, f"What should {whose} target be?", _back(_here(place), "Blood pressure"), _p(problem, "bad") if problem else "",
                 _p("The chart shows it. In 139/85, 139 is systolic and 85 is diastolic."),
                 _form_to(_here(place, "/target"), field("systolic", UPPER, upper), field("diastolic", LOWER, lower),
                          _p(("" if there else "Filled in from the guideline. ") + f"If {whose} doctor gave a different target, use that one."),
                          _submit("Use this target")))


def save_target(web, visit: Visit, place: Place) -> Page:
    _on(place)
    try:
        place.change("blood_pressure_target", {k: _whole_typed(visit.form.get(k, "")) for k in ("systolic", "diastolic")})
    except ApiError as e:
        return target_page(web, visit, place, e.message)
    return _go(_here(place))


# Readings ----------------------------------------------------------------------------

def list_page(web, visit: Visit, place: Place) -> Page:
    _on(place)
    pressure = place.coach.blood_pressure
    rows = [_row(r.said, f"{_when(place, r)}. {_how(web, place, r)}",
                 _here(place, f"/readings/{r.id}/remove") if r.id is not None and place.may_change else "") for r in pressure.readings(most=LISTED)]
    return _page(200, _whose(place), _back(place.home if place.is_mine else _here(place)),
                 *([*_chart_parts(pressure.week(), pressure.target), _h2("Every reading")] if place.is_mine and rows else []),
                 _rows(*rows) if rows else _p("No readings yet."), _small("Systolic is the upper number, diastolic the lower number."),
                 *([_link(_here(place, "/readings/add"), "Type in a reading", ""),
                    _link(_here(place, "/target"), "Change the target" if pressure.target else "Set a target") if place.is_mine else ""]
                   if place.may_change else []))


def _how(web, place: Place, r: Reading) -> str:
    """How a reading came. Not from what device: the record doesn't say."""
    if r.id is None:
        return f"From {APPS.get(r.source, 'another app')}"
    name = "you" if r.by == place.person else place.name if r.by == place.coach.data.owner_id else web._store.alias(place.circle, r.by)
    return f"Typed in by {name}"


def _typed(visit: Visit, place: Place) -> tuple[int | None, int | None, datetime | None]:
    """What the form has: both numbers, and when, on the owner's clock."""
    form = visit.form
    try:
        at = datetime.strptime(f"{form.get('day', '')} {form.get('time', '')[:5]}", "%Y-%m-%d %H:%M").replace(tzinfo=_zone(place))
    except ValueError:
        at = None
    return _whole_typed(form.get("systolic", "")), _whole_typed(form.get("diastolic", "")), at


def add_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    _on(place)
    now, form = place.coach.clock().astimezone(_zone(place)), visit.form
    elsewhere = not place.is_mine and web._store.preferences(place.person).time_zone != place.coach.data.time_zone
    number = lambda name, label, example: _input(name, label, form.get(name, ""), inputmode="numeric", placeholder=f"For example, {example}")
    pick = lambda name, label, kind, value: (f'<label class="f">{label}<input type="{kind}" name="{name}" value="{escape(form.get(name) or value)}"'
                                             ' required></label>')
    return _page(400 if problem else 200, "Type in a reading", _back(_here(place, "/readings"), "Readings"), _p(problem, "bad") if problem else "",
                 _p("Copy both numbers from the cuff’s screen."),
                 _form_to(_here(place, "/readings/add"), number("systolic", UPPER, 138), number("diastolic", LOWER, 84), _h2("When was it?"),
                          pick("day", "Day", "date", f"{now:%Y-%m-%d}"), pick("time", "Time", "time", f"{now:%H:%M}"),
                          _small(f"This is the time where {place.name} is.") if elsewhere else "", _submit("Next")))


def check_page(web, visit: Visit, place: Place) -> Page:
    """What was typed, to check before it is saved; the form again if it can't be right, or to correct it."""
    _on(place)
    if "correct" in visit.form:
        return add_page(web, visit, place)
    upper, lower, at = _typed(visit, place)
    problem = problem_with(upper, lower) or ("Pick the day and the time." if at is None else "That time hasn’t come yet." if at > place.coach.clock() else None)
    if problem:
        return add_page(web, visit, place, problem)
    sent = {"systolic": upper, "diastolic": lower, "day": f"{at:%Y-%m-%d}", "time": f"{at:%H:%M}"}
    return _page(200, "Is this right?", f'<p class="num">{upper}/{lower}</p>', _rows(_row(f"{UPPER}: {upper}"), _row(f"{LOWER}: {lower}"),
                                                                                     _row(_when(place, Reading(at, upper, lower)))),
                 _button(_here(place, "/readings/save"), "Yes, save it", **sent), _button(_here(place, "/readings/add"), "Correct it", "o", correct=1, **sent))


def save(web, visit: Visit, place: Place) -> Page:
    _on(place)
    upper, lower, at = _typed(visit, place)
    if at is None:
        return add_page(web, visit, place, "Pick the day and the time.")
    try:
        reading = place.coach.blood_pressure.add(place.person, upper, lower, at)
    except ApiError as e:
        if e.status != 400:
            raise
        return add_page(web, visit, place, e.message)
    newest = place.coach.blood_pressure.very_high()
    return _go(_here(place, "/very-high" if newest and newest.at == reading.at else "/readings"))


def _find(place: Place, reading: int) -> Reading:
    _on(place)
    found = place.coach.blood_pressure.find(reading)
    if found is None:
        raise Stop(_page(410, "This reading has been removed", _link(_here(place, "/readings"), "Readings")))
    return found


def remove_page(web, visit: Visit, place: Place, reading: int) -> Page:
    r = _find(place, reading)
    return _page(200, "Remove this reading?", _back(_here(place, "/readings"), "Readings"), _p(f"{r.said}. {_when(place, r)}. {_how(web, place, r)}."),
                 _p("It’s taken out of the chart too."), _button(_here(place, f"/readings/{reading}/remove"), "Yes, remove it", "x"),
                 _link(_here(place, "/readings"), "No, keep it", ""))


def remove(web, visit: Visit, place: Place, reading: int) -> Page:
    _find(place, reading)
    place.coach.blood_pressure.remove(reading)
    return _go(_here(place, "/readings"))


def very_high_page(web, visit: Visit, place: Place) -> Page:
    """What to do about a very high reading, after someone typed it in. The app never dials: emergency numbers differ by country."""
    _on(place)
    reading = place.coach.blood_pressure.very_high()
    if reading is None:
        return _go(_here(place, "/readings"))
    told = [c.alias for c in place.coach.alerts.told_now(HIGH) if c.person_id != place.person]
    alerted = "Nobody else has been alerted." if not told else (f"{listed(told)} {'has' if len(told) == 1 else 'have'} been alerted." if place.is_mine else
                                                               f"The others who see {place.whose} data and chose this alert have been told.")
    return _page(200, f"{reading.said} is a very high reading", _card(
        _h2(f"Is any of this happening to {'you' if place.is_mine else place.name} now?"), _points(list(SYMPTOMS)), _h2("If yes, call an ambulance now.")),
        _h2("If none of these"), _p("Sit still for at least a minute, then measure again. If it’s still this high, call"
                                    f" {'your' if place.is_mine else place.whose} doctor as soon as you can."), _p(alerted),
        _link(_here(place, "/readings/add"), "Type in the second reading", "") if place.may_change else "", _link(_here(place, "/readings"), "Close"))


# Which alerts a caregiver wants ----------------------------------------------------------

def alerts_page(web, visit: Visit, place: Place) -> Page:
    """On their first visit after the owner let them in, not before: the list hints at the owner's health. Later from their preferences."""
    me = web._store.caregiver(place.circle, place.person)
    pressure = place.coach.blood_pressure.is_on
    return _page(200, "What should we alert you about?", _back("/preferences", "My preferences") if me.alerts_asked else "",
                 _p(f"For {place.name}. You can change this later in “My preferences”."),
                 _form_to(f"{place.path}/alerts", _ticks("Alerts", *([
                     _tick("high_pressure", "A very high blood pressure reading", "Above 180, or above 120 for the lower number", me.high_pressure),
                     _tick("high_pressure_wakes", "Also in my quiet hours", "For very high blood pressure only", me.high_pressure_wakes)] if pressure else []),
                     _tick("not_up", f"{place.name} isn’t up yet", "When it’s much later than usual", me.not_up)),
                     _p("Alerts about missed medicines are always on.") if place.coach.medication.is_on else "", _submit("Save"),
                     asked="pressure" if pressure else ""))


def save_alerts(web, visit: Visit, place: Place) -> Page:
    """Only what the page asked about: blood pressure may have been turned on since."""
    asked = ("not_up", "high_pressure", "high_pressure_wakes") if visit.form.get("asked") == "pressure" else ("not_up",)
    first = not web._store.caregiver(place.circle, place.person).alerts_asked
    web._store.set_alerts(place.circle, place.person, **{name: name in visit.form for name in asked})
    return _go(place.path if first else "/preferences")


# As `web.PEOPLE_ROUTES`; the `<id>` is a typed reading's.
BLOOD_PRESSURE_ROUTES = (
    ("GET", "/blood-pressure", VIEWS, chart_page),
    ("GET", "/blood-pressure/target", CHANGES, target_page),
    ("POST", "/blood-pressure/target", CHANGES, save_target),
    ("GET", "/blood-pressure/readings", VIEWS, list_page),
    ("GET", "/blood-pressure/readings/add", CHANGES, add_page),
    ("POST", "/blood-pressure/readings/add", CHANGES, check_page),
    ("POST", "/blood-pressure/readings/save", CHANGES, save),
    ("GET", "/blood-pressure/readings/<id>/remove", CHANGES, remove_page),
    ("POST", "/blood-pressure/readings/<id>/remove", CHANGES, remove),
    ("GET", "/blood-pressure/very-high", VIEWS, very_high_page),
    ("GET", "/alerts", CARES, alerts_page),
    ("POST", "/alerts", CARES, save_alerts),
)
