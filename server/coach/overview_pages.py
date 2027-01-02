"""A circle's own page, with an overview of the owner's last days, and the charts behind it (#136): the approved wireframes `chart` and
`ch-*`, `ct-mum` for the small charts (#186), and `cg-c-glu` for glucose (#326). Everyone in the circle sees the same. It says what was measured and what is usual for the owner, never what that means. What is worth mentioning to the doctor is in `coach/nudge_pages.py` (#138)."""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from zoneinfo import ZoneInfo

from coach import blood_pressure_pages, first_up_pages, lab_words, notifications_off_pages, nudge_pages, nudges, preferences_words
from coach.alert_pages import PATHS, phone_card
from coach.alerts import OFFLINE
from coach.changes import clock_at
from coach.engine import CLIPPED_AT
from coach.medicines import day_name, with_days
from coach.nudges import HEART, SLEEP, STEPS, WEIGHT, Nudge
from coach.overview import WEIGHTS_CHARTED, Chart, Day, Range
from coach.store import VIEWS
from coach.tile_pages import Bar, Dot, bars, dots, tile, trend
from coach.web import ANY_DAY, Page, Place, Stop, Visit, _ago, _back, _card, _p, _page, _row, _rows, _small, _with_sign, day_said, from_app, length_said
from coach.weights import Weight

# How far the days shown must be from the usual, on average, before the page says so: a share of the steps, hours of sleep, beats a
# minute, and kg in 2 weeks. All well inside what is worth mentioning to the doctor (`coach/nudges.py`).
STEPS_APART, SLEEP_APART, HEART_APART, WEIGHT_APART = 0.15, 0.5, 5, 1
# How many of the days shown must count for that.
COMPARED = 4
SAME = "about the same as usual"
OXYGEN = "Blood oxygen (SpO2)"
NO_READING = "No reading"
# What is shaded behind glucose, in mg/dL, as on the owner's own chart (`Charts.GLUCOSE_RANGE` in the app).
GLUCOSE_SHADED = 70, 140


def circle_page(web, visit: Visit, place: Place) -> Page:
    if place.may_change and place.coach.sensor_waiting():
        return web._sensor_page(place)
    if not place.is_mine and not web._store.caregiver(place.circle, place.person).alerts_asked:
        return blood_pressure_pages.alerts_page(web, visit, place)
    labs, heard = place.coach.labs.all(), place.coach.data.about("last_upload_at")
    last_heard = f"{'Your' if place.is_mine else f'{place.name}’s'} phone last sent data {_ago(heard, web._coach.clock())}." if heard else "The phone hasn’t sent anything yet."
    tiles, lines, found = _measured(place)
    first = [*(_row(alert["title"], "", f"{place.path}{PATHS[alert['kind']]}") for alert in ([] if place.is_mine else place.coach.alerts.open_for(place.person))
               if alert["kind"] != OFFLINE),
             blood_pressure_pages.cuff_line(place)]
    pressure = place.coach.blood_pressure
    above = nudges.pressure(pressure.week(), pressure.target) if pressure.is_on else None
    return _page(200, "Your own" if place.is_mine else place.name, _back("/", "Your people"), _their_time(place), _small(last_heard), "" if place.is_mine else phone_card(web, place), notifications_off_pages.card(place),
                 _silent_device(place), nudge_pages.card(place, found, above),
                 _rows(*first) if any(first) else "", *tiles, _rows(
        *lines,
        _row("Who can see my data", "", f"{place.path}/who") if place.is_mine else "",
        _row("Medicines", "What, when, and how many are left", f"{place.path}/medicines") if place.coach.medication.is_on else "",
        _row("My reminders" if place.is_mine else "Medicine reminders", "How they reach you" if place.is_mine else f"How they reach {place.name}",
             f"{place.path}/reminders") if place.may_change and place.coach.medication.is_on else "",
        _row("Lab reports", lab_words.latest(labs[0].tested_on if labs else None), f"{place.path}/lab-reports"),
        _row("Features", "Conditions, and what’s switched on", f"{place.path}/features") if place.may_change else "",
        _row("Home", f"{place.coach.data.home.capitalize()}. The app’s first screen", f"{place.path}/home") if place.may_change else "",
        _row("My preferences", preferences_words.OWNER_HAS, f"{place.path}/preferences") if place.is_mine else "",
        _row("Recent changes", "", f"{place.path}/changes"),
        _row("Save a copy", "To print, or as spreadsheet files", f"{place.path}/copy") if place.may_change else "",
        "" if place.is_mine else _row("Choose your alerts", preferences_words.what_we_tell(place.name), f"{place.path}/alerts")),
        *([] if place.is_mine else web._seen_by(place)),
        top="" if place.is_mine or not place.coach.notifications_off.shows else _with_sign("h1", place.name, place.path))


def _their_time(place: Place) -> str:
    """For a caregiver whose time isn't the owner's."""
    apart = place.coach.apart(place.person)
    return "" if apart.is_same else _p(apart.said(place.name)) + place.whose_times


def _silent_device(place: Place) -> str:
    """That the owner's watch or band isn't sending, for a caregiver; the owner has a reminder."""
    line = None if place.is_mine else place.coach.silent_device.line(place.name)
    if line is None:
        return ""
    title, last = line
    return _card(f"<strong>{escape(title)}</strong>", _p(f"{with_days(last, place.coach._day(_zone(place))[0])} {place.name} may not be wearing it, or it may need charging."))


def _measured(place: Place) -> tuple[list[str], list[str], list[Nudge]]:
    """A small chart of each thing that has been measured lately, the lines for what has none, and what is worth mentioning to the doctor."""
    there, zone = place.coach.overview, _zone(place)
    today = place.coach._day(zone)[0]
    tiles, rows, found = [], [], []
    if place.coach.blood_pressure.is_on:
        if drawn := _pressure_tile(place, today):
            tiles.append(drawn)
        else:
            rows.append(blood_pressure_pages.line(place))
    if chart := there.steps(zone):
        found.append(chart.nudge)
        tiles.append(_steps_tile(place, chart))
    if chart := there.heart(zone):
        found.append(chart.nudge)
        tiles.append(_heart_tile(place, chart))
    if chart := there.sleep(zone):
        found.append(chart.nudge)
        tiles.append(_sleep_tile(place, chart))
    if weights := there.weights(zone):
        found.append(there.weight_nudge(zone, weights))
        tiles.append(_weight_tile(place, there.weights(zone, WEIGHTS_CHARTED), today))
    if up := first_up_pages.line(place):
        rows.append(up)
    if glucose := there.glucose(zone):
        rows.append(_row("Glucose", f"{_mg_dl(glucose.newest)} mg/dL, {_at(glucose.at, today)}", f"{place.path}/glucose"))
    if days := there.oxygen(zone):
        last = next(d for d in reversed(days) if d.low is not None)
        rows.append(_row(OXYGEN, f"{_range(last)} {day_name(last.day, today, on=True)}", f"{place.path}/blood-oxygen"))
    return tiles, rows, [n for n in found if n]


# The small charts --------------------------------------------------------------------

def _pressure_tile(place: Place, today: date) -> str | None:
    """The newest reading, and each day's average. None without a reading in the days shown."""
    pressure = place.coach.blood_pressure
    days, target = pressure.week(), pressure.target
    numbers = [n for d in days if d.systolic is not None for n in (d.systolic, d.diastolic)]
    if not numbers:
        return None
    [newest] = pressure.readings(most=1)
    goal = [target.systolic] if target else []
    said = _in_words((d.day, d.systolic and f"{d.systolic:.0f} over {d.diastolic:.0f}") for d in days)
    return tile("Blood pressure", newest.said, _about_day(newest.at.astimezone(_zone(place)).date(), today) + (f". Dashed line: the target, {target.said}" if target else ""),
                dots([Dot(d.day, d.systolic, d.diastolic) for d in days], min(numbers + goal) - 8, max(numbers + goal) + 8, 100,
                     (f"The target is {target.said}. " if target else "") + said, goal=target and target.systolic), f"{place.path}/blood-pressure")


def _steps_tile(place: Place, chart: Chart) -> str:
    last = chart.days[-1]
    has_usual = any(d.usual is not None for d in chart.days)
    said = _in_words((d.day, _and_uncounted(d, f"{d.value:,.0f}") if d.value is not None else None, _usual_steps(d, short=True)) for d in chart.days)
    return tile("Steps", NO_READING if last.value is None else f"{last.value:,.0f}", _caption(last, "Yesterday", "Line across: the usual" if has_usual else ""),
                bars([Bar(d.day, () if d.value is None else ((0, d.value),), d.usual, d.is_left_out) for d in chart.days],
                     0, 1.1 * max([n for d in chart.days for n in (d.value, d.usual) if n] + [1]), 110, said), f"{place.path}/steps")


def _heart_tile(place: Place, chart: Chart) -> str:
    last = chart.days[-1]
    band = (chart.usual - HEART_APART, chart.usual + HEART_APART) if chart.usual else None
    # Nothing in the days shown, and too little before them for a usual: the days are all grey.
    numbers = [d.value for d in chart.days if d.value is not None] + list(band or ()) or [0]
    said = _in_words((d.day, _and_uncounted(d, f"{d.value:.0f}") if d.value is not None else None) for d in chart.days)
    return tile("Resting heart rate", NO_READING if last.value is None else f"{last.value:.0f}", _caption(last, "Yesterday", "Shaded: the usual" if band else ""),
                dots([Dot(d.day, d.value, is_left_out=d.is_left_out) for d in chart.days], min(numbers) - 4, max(numbers) + 4, 100,
                     (f"The usual is about {band[0]:.0f} to {band[1]:.0f}. " if band else "") + said, band=band), f"{place.path}/heart-rate")


def _sleep_tile(place: Place, chart: Chart) -> str:
    """Each bar runs from falling asleep, at the top, to waking up, past dashed lines at midnight and 6 am."""
    last = chart.days[-1]
    times = [t for d in chart.days for piece in d.asleep for t in piece]
    at = lambda hour: clock_at(round(hour * 60) % (24 * 60))
    said = _in_words((d.day, _and_uncounted(d, f"{length_said(d.value)}, from {at(d.asleep[0][0])} to {at(d.asleep[-1][1])}") if d.asleep else None) for d in chart.days)
    return tile("Sleep", NO_READING if last.value is None else length_said(last.value), _caption(last, "Last night"),
                bars([Bar(d.day, d.asleep, is_left_out=d.is_left_out) for d in chart.days], max([7, *times]), min([-3, *times]), 120, said, lines=(0, 6)),
                f"{place.path}/sleep")


def _weight_tile(place: Place, weights: list[tuple[date, Weight]], today: date) -> str:
    """`weights`: newest first. Those left out are drawn too, as they are listed on its page."""
    (day, newest), (first, oldest) = weights[0], weights[-1]
    numbers = [w.kg for _, w in weights]
    start, is_left_out = today - WEIGHTS_CHARTED, day in place.coach.overview.explained(WEIGHT)
    said = f"{newest.kg:.1f} kg {day_name(day, today, on=True)}" + (", left out" if is_left_out else "")
    if len(weights) > 1:
        said = (f"The last 3 months, from {oldest.kg:.1f} kg {day_name(first, today, on=True)} to {said}."
                f" All between {min(numbers):.1f} and {max(numbers):.1f} kg")
    return tile("Weight", f"{newest.kg:.1f} kg", _about_day(day, today) + (". Left out" if is_left_out else ""),
                trend([((d - start) / WEIGHTS_CHARTED, w.kg) for d, w in reversed(weights)], min(numbers) - 0.8, max(numbers) + 0.8, 90, said, is_left_out), f"{place.path}/weight")


def _about_day(day: date, today: date) -> str:
    """"Yesterday", "On Monday"."""
    said = day_name(day, today, on=True)
    return said[0].upper() + said[1:]


def _caption(last: Day, when: str, drawn: str = "") -> str:
    """What stands under the number. `drawn`: how the usual is drawn, if it is; what is odd about the day itself comes first."""
    about = drawn if last.value is None or last.counts else _uncounted(last)
    return f"{when}. {about}" if about else when


def _and_uncounted(d: Day, said: str) -> str:
    return said if d.counts else f"{said}, {_uncounted(d).lower()}"


def _in_words(days: Iterable[tuple]) -> str:
    """A chart for a screen reader: each day, its value, or None without one, and what else there is to say."""
    return "; ".join(f"{day:%A} {', '.join([value or NO_READING.lower(), *(m[0].lower() + m[1:] for m in more if m)])}" for day, value, *more in days)


# The charts --------------------------------------------------------------------------

def steps_page(web, visit: Visit, place: Place) -> Page:
    chart = _there(place, place.coach.overview.steps(_zone(place)))
    nudge = chart.nudge
    compared = [d for d in chart.days if d.counts and d.usual]
    apart = (sum(d.value for d in compared) / sum(d.usual for d in compared) - 1) if len(compared) >= COMPARED else None
    heading = (nudge_pages.heading(nudge, nudge_pages.today_there(place)) if nudge else _whose(place, "steps") if apart is None else f"Steps are {SAME}" if abs(apart) < STEPS_APART else
               f"{'More' if apart > 0 else 'Fewer'} steps than usual")
    most = max([d.value or 0 for d in chart.days] + [1])
    weekdays = any(d.same_weekday for d in chart.days)
    others = any(d.usual is not None and not d.same_weekday for d in chart.days)
    return _page(200, heading, _up(place), _compared_with_usual(place, nudge), _small("The last 7 days, not counting today."), _bars(
        Line(d.day, "" if d.value is None else f"{d.value:,.0f}", (d.value or 0) / most,
         "Nothing recorded" if d.value is None else _uncounted(d) if not d.counts else
         _usual_steps(d, short=d.same_weekday) or "", d.counts, is_striped=_is_behind(nudge, d), is_left_out=d.is_left_out) for d in chart.days),
        _small(f"Usual means the same weekday over {place.whose} last 8 weeks.{_without(chart)}") if weekdays else "",
        _small(ANY_DAY + ("" if weekdays else _without(chart))) if others else "",
        _small("We need a few more days to show what’s usual.") if not weekdays and not others else "",
        _small("Days with missing data are left out of the comparison."), _small("Striped: well below usual.") if nudge else "", *nudge_pages.under_chart(place, nudge),
        *nudge_pages.left_out(web, place, STEPS))


def sleep_page(web, visit: Visit, place: Place) -> Page:
    chart = _there(place, place.coach.overview.sleep(_zone(place)))
    nudge = chart.nudge
    return _page(200, _compared(place, chart, "Sleep", "sleep", SLEEP_APART, "longer", "shorter"), _up(place), _compared_with_usual(place, nudge),
                 _small("The last 7 nights. Each is shown by the morning it ended."), _bars(
        Line(d.day, "" if d.value is None else length_said(d.value, short=True), (d.value or 0) / max([n.value or 0 for n in chart.days] + [1]),
         "Nothing recorded" if d.value is None else "" if d.counts else _uncounted(d), d.counts, is_striped=_is_behind(nudge, d), is_left_out=d.is_left_out) for d in chart.days),
        _small(f"Usual means {place.whose} own last 4 weeks: about {_about(chart.usual)} a night.{_without(chart)}" if chart.usual else
               "We need a few more nights to show what’s usual."), _small("Striped: the nights this is about.") if nudge else "", *nudge_pages.under_chart(place, nudge),
        *nudge_pages.left_out(web, place, SLEEP))


def heart_page(web, visit: Visit, place: Place) -> Page:
    chart = _there(place, place.coach.overview.heart(_zone(place)))
    nudge = chart.nudge
    return _page(200, _compared(place, chart, "Resting heart rate", "resting heart rate", HEART_APART, "higher", "lower"), _up(place), _compared_with_usual(place, nudge),
                 _small("The last 7 days, not counting today."), _bars(
        Line(d.day, "" if d.value is None else f"{d.value:.0f}", (d.value or 0) / max([n.value or 0 for n in chart.days] + [1]),
         "Nothing recorded" if d.value is None else "" if d.counts else _uncounted(d), d.counts, is_striped=_is_behind(nudge, d), is_left_out=d.is_left_out) for d in chart.days),
        _small("Beats a minute. " + (f"Usual means {place.whose} own last 4 weeks: about {chart.usual:.0f}.{_without(chart)}" if chart.usual else
                                     "We need a few more days to show what’s usual.")),
                 _small("Striped: well above usual.") if nudge else "", *nudge_pages.under_chart(place, nudge), *nudge_pages.left_out(web, place, HEART))


def weight_page(web, visit: Visit, place: Place) -> Page:
    weights = _there(place, place.coach.overview.weights(_zone(place)))
    there = place.coach.overview
    change, nudge, out = there.weight_change(weights), there.weight_nudge(_zone(place), weights), there.explained(WEIGHT)
    return _page(200, nudge_pages.heading(nudge, nudge_pages.today_there(place)) if nudge else _whose(place, "weight") if change is None else "Weight is steady" if abs(change) < WEIGHT_APART else _changed(change), _up(place), _compared_with_usual(place, nudge),
                 _rows(*(_row(f"{w.kg:.1f} kg", f"{day:%A} {day_said(day)}. {from_app(w.source) if w.source else 'Typed in'}", below="Left out" if day in out else "") for day, w in weights)),
                 *nudge_pages.left_out(web, place, WEIGHT),
                 _small("From the last 8 weeks." + (" Weights left out aren’t compared with the others." if any(day in out for day, _ in weights) else "")), *nudge_pages.under_chart(place, nudge))


def oxygen_page(web, visit: Visit, place: Place) -> Page:
    """The range of each day, and nothing about what it means: no threshold has been chosen (ADR 0000)."""
    days = _there(place, place.coach.overview.oxygen(_zone(place)))
    least = min([d.low for d in days if d.low is not None], default=100)
    # Drawn from a little under the lowest: from 0, every day would look the same.
    start = max(0, least - 5)
    share = lambda percent: (percent - start) / (100 - start)
    bars = [Line(d.day, "", 0, "Nothing recorded") if d.low is None else Line(d.day, _range(d), share(d.high), start=share(d.low)) for d in days]
    return _page(200, _whose(place, "blood oxygen"), _up(place), _small("SpO2, the last 7 days. Each day’s lowest and highest reading."),
                 _bars(bars, kind="times"))


def glucose_page(web, visit: Visit, place: Place) -> Page:
    """The approved wireframe `cg-c-glu` (#326). The range of each day, and nothing about what it means (ADR 0000)."""
    if "glucose" not in place.coach._modules_on():
        raise Stop(_page(410, "Glucose is turned off", _up(place)))
    glucose = _there(place, place.coach.overview.glucose(_zone(place)))
    days, today = glucose.days, place.coach._day(_zone(place))[0]
    numbers = [n for d in days if d.low is not None for n in (d.low, d.high)]
    # Room for the number under the lowest bar, and the same scale for everyone whose readings fit it.
    bottom, top = max(0, min(50, min(numbers) - 12)), max(210, *numbers)
    share = lambda mg_dl: (mg_dl - bottom) / (top - bottom)
    upright = bars([Bar(d.day) if d.low is None else Bar(d.day, ((d.low, d.high),), above=_mg_dl(d.high, short=True),
                                                         below="" if _mg_dl(d.low) == _mg_dl(d.high) else _mg_dl(d.low)) for d in days],
                   bottom, top, 190, "Lowest and highest glucose a day, in mg/dL, with 70 to 140 shaded: " + _in_words((d.day, _glucose_range(d)) for d in days),
                   band=GLUCOSE_SHADED)
    # With large text there is no room for 7 days side by side, so they are under each other, newest first. `.week` in the page's style shows one of the two.
    across = _bars([Line(d.day, NO_READING, 0) if d.low is None else Line(d.day, _glucose_range(d), share(d.high), start=share(d.low)) for d in reversed(days)],
                   kind="ranges", band=tuple(map(share, GLUCOSE_SHADED)))
    return _page(200, _whose(place, "glucose"), _up(place), place.whose_times, _small("The last 7 days."), f'<div class="week">{across}<div class="tile">{upright}</div></div>',
                 _small("Each day’s lowest and highest reading, in mg/dL."), _small("Shaded: {} to {}.".format(*GLUCOSE_SHADED)),
                 _small(f"Newest reading: {_mg_dl(glucose.newest)}, {_at(glucose.at, today)}."), _small("Lying on the sensor can make a reading too low."))


def _there(place: Place, found):
    if not found:
        raise Stop(_page(410, "Nothing has been recorded lately", _up(place)))
    return found


def _up(place: Place) -> str:
    return _back(place.path, "Back" if place.is_mine else place.name)


def _zone(place: Place) -> ZoneInfo:
    return ZoneInfo(place.coach.data.time_zone)


# Words -------------------------------------------------------------------------------

def _whose(place: Place, what: str) -> str:
    whose = place.whose
    return f"{whose[0].upper()}{whose[1:]} {what}"


def _compared(place: Place, chart: Chart, what: str, plain: str, apart: float, more: str, less: str) -> str:
    """The heading: what is worth mentioning to the doctor, or else how the days shown compare with the one usual there is."""
    if chart.nudge:
        return nudge_pages.heading(chart.nudge, nudge_pages.today_there(place))
    values = [d.value for d in chart.days if d.counts and d.value is not None]
    if not chart.usual or len(values) < COMPARED:
        return _whose(place, plain)
    by = sum(values) / len(values) - chart.usual
    return f"{what} is {SAME}" if abs(by) < apart else f"{what} is {more if by > 0 else less} than usual"


def _compared_with_usual(place: Place, nudge: Nudge | None) -> str:
    return _p(nudge_pages.compared(place.whose, nudge, nudge_pages.today_there(place))) if nudge else ""


def _uncounted(d: Day) -> str:
    """Why this day (or night) isn't compared with the usual, nor part of it."""
    return "Left out" if d.is_left_out else "Some may be missing"


def _without(chart: Chart) -> str:
    """What follows the line on what usual means, when the chart has a day that was left out."""
    return " Days left out don’t count towards it." if any(d.is_left_out for d in chart.days) else ""


def _is_behind(nudge: Nudge | None, d: Day) -> bool:
    return nudge is not None and any(r.day == d.day for r in nudge.days)


def _usual_steps(d: Day, short: bool = False) -> str | None:
    if d.usual is None:
        return None
    # As Home rounds and says them (`SimpleHome.kt`, `DayActivity`).
    count = f"Usually about {d.usual // 10 * 10 if d.usual < 100 else (d.usual + 50) // 100 * 100:,}"
    return count if short else f"{count} on {d.day:%A}s" if d.same_weekday else f"{count} a day"


def _range(d: Range) -> str:
    low, high = f"{d.low:.0f}", f"{d.high:.0f}"
    return f"{low}%" if low == high else f"{low}–{high}%"


def _is_clipped(mg_dl: float) -> bool:
    """Exactly where a Lingo stops. Another sensor's reading above it is shown as it is."""
    return round(mg_dl) == CLIPPED_AT


def _mg_dl(mg_dl: float, short: bool = False) -> str:
    return f"{mg_dl:.0f}" + (("+" if short else " or more") if _is_clipped(mg_dl) else "")


def _glucose_range(d: Range) -> str | None:
    if d.low is None:
        return None
    low, high = _mg_dl(d.low), _mg_dl(d.high)
    return low if low == high else f"{low} to {high}"


def _at(at: datetime, today: date) -> str:
    """"today at 7:40 am"."""
    return f"{day_name(at.date(), today)} at {clock_at(at.hour * 60 + at.minute)}"


def _about(hours: float) -> str:
    return length_said((round(hours * 60) + 5) // 10 / 6)


def _changed(kg: float) -> str:
    kg = round(kg, 1)
    return f"{abs(kg):.1f} kg {'more' if kg > 0 else 'less'} than 2 weeks ago" if kg else "The same as 2 weeks ago"


@dataclass(frozen=True)
class Line:
    """A day's line in a chart. `said`: its value in words. The bar goes from `start` to `end`, of 1. `under`: what stands under it.
    `is_striped`: a nudge rests on it. `is_left_out`: someone left it out."""
    day: date
    said: str
    end: float
    under: str = ""
    counts: bool = True
    start: float = 0
    is_striped: bool = False
    is_left_out: bool = False


def _bars(bars: Iterable[Line], kind: str = "", band: tuple[float, float] | None = None) -> str:
    """The bars are drawn, not styled: the page allows no inline styles. The words say all of it, so they are hidden from screen readers.
    `kind`: "times" has more room for the values, and "ranges" has them above the bars. `band`: a shaded range, of 1; a day
    without readings is then grey instead."""
    shaded = f'<rect class="band" x="{100 * band[0]:.1f}" width="{100 * (band[1] - band[0]):.1f}" height="10"/>' if band else ""
    empty = '<rect class="gap" width="100" height="10"/>' if band else ""
    lines = []
    for b in bars:
        # A range of a single reading still shows.
        width = max(b.end - b.start, 0.02) if b.start else b.end
        lines.append(f'<div><span>{b.day:%a}</span><svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true">{shaded if b.end else empty}'
                     f'<rect class="{"part lo" if b.is_striped or b.is_left_out else "mark" if b.counts else "part"}" x="{100 * min(b.start, 1 - width):.1f}" width="{100 * width:.1f}" height="10"/>'
                     f'{_stripes(100 * width) if b.is_striped else ""}</svg>'
                     f'<b>{b.said or "–"}</b>{_small(b.under) if b.under else ""}</div>')
    return f'<div class="bars{f" {kind}" if kind else ""}">{"".join(lines)}</div>'


def _stripes(width: float) -> str:
    """Slanted, as in the wireframe, so that they are told apart without colour, on paper too."""
    at = [x * 2.5 for x in range(int(width / 2.5) + 1) if x * 2.5 + 2.2 <= width]
    return f'<path class="mark" d="{"".join(f"M{x:g} 10h1.2l1-10h-1.2z" for x in at)}"/>'


# As `web.PEOPLE_ROUTES`.
OVERVIEW_ROUTES = (
    ("GET", "", VIEWS, circle_page),
    ("GET", "/steps", VIEWS, steps_page),
    ("GET", "/sleep", VIEWS, sleep_page),
    ("GET", "/heart-rate", VIEWS, heart_page),
    ("GET", "/weight", VIEWS, weight_page),
    ("GET", "/glucose", VIEWS, glucose_page),
    ("GET", "/blood-oxygen", VIEWS, oxygen_page),
)
