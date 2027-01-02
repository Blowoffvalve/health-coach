"""The pages for saving a copy of a circle's data (#76): the approved wireframe `ch-export`, for the owner and primary caregivers. The
owner's app has its own screen, and gets the page to print and the files from here.

Making a copy is a form, not a link: the owner is told when a caregiver does it, so nothing may do it by only looking."""
from html import escape

from coach import feature_words, lab_words
from coach.export import Series
from coach.store import CHANGES
from coach.web import HEADERS, Page, Place, Visit, _back, _button, _count, _h2, _p, _page, _points, _small, day_said

WIDTH, HEIGHT, LEFT, BOTTOM = 640, 136, 44, 24


def copy_page(web, visit: Visit, place: Place) -> Page:
    here = f"{place.path}/copy"
    return _page(200, f"Save a copy of {'my' if place.is_mine else place.whose} data", _back(place.home, "Back" if place.is_mine else place.name),
                 "" if place.is_mine else f"<p><strong>{escape(place.name)} will be told that you saved a copy.</strong></p>",
                 _h2("To print or give to the doctor"),
                 _p("The last 3 months: conditions, medicines, readings, weight, sleep and steps, with small charts."),
                 _button(f"{here}/print", "Print or save as PDF"),
                 _h2("Spreadsheet files"), _p("Everything from the start, with the pictures of lab reports."),
                 _button(f"{here}/files", "Save the spreadsheet files", "o"))


def _told(web, place: Place) -> None:
    if not place.is_mine:
        web._coach.access.copied(place.circle, place.person)


def files(web, visit: Visit, place: Place) -> Page:
    made = place.coach.export.files()
    _told(web, place)
    kept = [h for h in HEADERS if h[0] not in ("Content-Type", "Content-Security-Policy")]
    return Page(200, made, (("Content-Type", "application/zip"), ("Content-Disposition", 'attachment; filename="health data.zip"'), *kept))


def print_page(web, visit: Visit, place: Place) -> Page:
    s = place.coach.export.summary()
    _told(web, place)
    chart = lambda title, series, said: [_h2(title), _p(said(series)), _chart(series, s.since, s.until)] if series.days else []
    average = lambda unit, digits=0: lambda series: f"Average {series.average:,.{digits}f} {unit}, from {_count(len(series.days), 'day')}."
    low, high = s.glucose_range or (0, 0)
    glucose = lambda series: f"Average of the days {series.average:.0f} mg/dL. Lowest reading {low:.0f}, highest {high:.0f}."
    oxygen = lambda series: (f"From {min(v for _, v in series.days):.0f}% to {max(v for _, v in series.days):.0f}%,"
                             f" over {_count(len({day for day, _ in series.days}), 'day')}.")
    weighed = lambda day, kg: f"{kg:.1f} kg on {day_said(day)}"
    weight = lambda series: f"{', '.join(weighed(*day) for day in dict.fromkeys((series.days[-1], series.days[0])))}."
    days = lambda a, b: day_said(a) if a == b else f"{day_said(a)} to {day_said(b)}"
    parts = [
        _h2("Conditions"), _points(s.conditions) if s.conditions else _p(feature_words.NO_CONDITIONS),
        _h2("Medicines"), _table(("Medicine", "How many", "When"), [
            (m.full_name, m.how_many, m.when + (" (paused)" if m.is_paused else "")) for m in s.medicines]) if s.medicines else _p("None entered."),
        *([_h2("Doses"), _table(("Medicine", "Taken", "Not taken", "Not answered"), s.doses),
           _small("Not answered: nobody tapped the reminder. It may still have been taken.")] if s.doses else []),
        *chart("Blood glucose, average by day", s.glucose, glucose),
        _small("Some sensors’ apps don’t pass on readings under 55 or over 200, so the real lowest and highest may be further out.")
        if s.glucose.days and (low <= 55 or high >= 200) else "",
        *chart("Blood pressure: systolic (the upper number), average by day", s.systolic, average("mmHg")),
        *chart("Blood pressure: diastolic (the lower number), average by day", s.diastolic, average("mmHg")),
        *chart("Resting heart rate", s.resting_heart_rate, average("beats a minute")),
        *chart("Blood oxygen (SpO2): lowest and highest by day", s.oxygen, oxygen),
        *chart("Weight", s.weight, weight), *chart("Sleep, hours a night", s.sleep, average("hours a night", 1)),
        *chart("Steps a day", s.steps, average("steps a day")),
        *([_h2("Lab reports"), _points([lab_words.test_on(day) for day in s.lab_reports]), _small(lab_words.PICTURES_ONLY_PRINTED)]
          if s.lab_reports else []),
        *([_h2("Days without data"), _points([f"{days(a, b)}: the app was turned off" for a, b in s.off])] if s.off else [])]
    name = web._store.owner_name(place.circle, -1)
    return _page(200, f"Health data of {name}", _back(f"{place.path}/copy"), _p(f"{day_said(s.since)} to {day_said(s.until)}."),
                 "" if place.coach.apart(place.person).is_same else _small(f"Times on this page are where {name} is."),
                 '<button class="b" id="print" hidden>Print or save as PDF</button>', *parts,
                 _small("From the family coach app: what the person’s devices sent and what was typed in. It isn’t a medical record."))


def _table(heads: tuple[str, ...], rows: list[tuple]) -> str:
    line = lambda cells, tag: f"<tr>{''.join(f'<{tag}>{escape(str(c))}</{tag}>' for c in cells)}</tr>"
    return f"<table><thead>{line(heads, 'th')}</thead><tbody>{''.join(line(row, 'td') for row in rows)}</tbody></table>"


def _chart(series: Series, since, until) -> str:
    """A dot for each day, between the lowest and the highest, which stand beside it."""
    values = [v for _, v in series.days]
    low, high = min(values), max(values)
    said = (lambda v: f"{v:,.0f}") if high >= 100 or all(v == int(v) for v in values) else (lambda v: f"{v:.1f}")
    x = lambda day: LEFT + 4 + (WIDTH - LEFT - 8) * (day - since).days / max(1, (until - since).days)
    y = lambda v: 8 + (HEIGHT - BOTTOM - 16) * (0.5 if high == low else (high - v) / (high - low))
    dots = "".join(f'<circle class="mark" cx="{x(day):.1f}" cy="{y(v):.1f}" r="2.5"/>' for day, v in series.days)
    beside = "".join(f'<text x="{LEFT - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{said(v)}</text>' for v in {low, high})
    floor = HEIGHT - BOTTOM
    return (f'<svg class="wide" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="From {said(low)} to {said(high)}">'
            f'<path class="axis" fill="none" d="M{LEFT} 4V{floor}H{WIDTH}"/>{beside}{dots}'
            f'<text x="{LEFT}" y="{HEIGHT - 4}">{day_said(since)}</text><text x="{WIDTH}" y="{HEIGHT - 4}" text-anchor="end">{day_said(until)}</text></svg>')


# As `web.PEOPLE_ROUTES`. They answer the owner while coach is turned off too (`web.WHILE_OFF`).
COPY_ROUTES = (
    ("GET", "/copy", CHANGES, copy_page),
    ("POST", "/copy/print", CHANGES, print_page),
    ("POST", "/copy/files", CHANGES, files),
)
