"""The pages for lab reports (#60): the approved wireframes `lab-*`. The same pages for a primary caregiver in a browser and the owner
inside the app; other caregivers see the pictures without the buttons. They say nothing about what is on a picture: nothing reads it.

As in `coach/medicine_pages.py`, what these pages explain has other statuses than 404 and 5xx, which the app takes for a server it can't use."""
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from coach import pictures
from coach.errors import ApiError
from coach.labs import LabReport
from coach.store import CHANGES, VIEWS
from coach.web import HEADERS, Page, Place, Stop, Visit, _back, _button, _count, _go, _link, _p, _page, _row, _rows, _small, _submit, day_said

NO_PICTURE = "Choose a picture first: JPEG, PNG or WebP."


def _here(place: Place, report: int | None = None) -> str:
    return f"{place.path}/lab-reports" + ("" if report is None else f"/{report}")


def _whose(place: Place) -> str:
    return "My lab reports" if place.is_mine else f"{place.whose} lab reports"


def _gone(place: Place) -> Stop:
    return Stop(_page(410, "This lab report has been removed", _link(_here(place), _whose(place))))


def _find(place: Place, report: int) -> LabReport:
    found = place.coach.labs.find(report)
    if found is None:
        raise _gone(place)
    return found


def _picture_form(action: str, label: str, button: str, *parts: str, kind: str = "") -> str:
    """The script makes the picture small enough to send, which also drops where it was taken (`web.SCRIPT`)."""
    return (f'<form method="post" action="{action}" enctype="multipart/form-data"><label class="f">{escape(label)}'
            '<input type="file" name="photo" id="photo" accept="image/jpeg,image/png,image/webp" required></label>'
            f'{"".join(parts)}{_submit(button, kind)}</form>')


def list_page(web, visit: Visit, place: Place) -> Page:
    rows = [_row(day_said(r.tested_on), _count(r.pages, "page"), _here(place, r.id)) for r in place.coach.labs.all()]
    return _page(200, _whose(place), _back(place.home), _rows(*rows) if rows else _p("None yet."),
                 _small("The app keeps the pictures and doesn’t read them. Ask a doctor what the results mean."),
                 _link(f"{_here(place)}/add", "Add a lab report", "") if place.may_change else "")


def add_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    today = web._coach.clock().astimezone(ZoneInfo(place.coach.data.time_zone)).date()
    day = (f'<label class="f">What day was the test?<input type="date" name="tested_on" max="{today}"'
           f' value="{escape(visit.form.get("tested_on", ""))}" required></label>')
    return _page(422 if problem else 200, "Add a lab report", _back(_here(place), _whose(place)), _p(problem, "bad") if problem else "",
                 _p("Lay the page flat and get all of it in. You can add more pages after this one."),
                 _picture_form(f"{_here(place)}/add", "Take or choose a picture", "Save", '<img id="preview" alt="The picture you chose" hidden>', day))


def add(web, visit: Visit, place: Place) -> Page:
    if visit.photo is None:
        return add_page(web, visit, place, NO_PICTURE)
    try:
        tested_on = datetime.strptime(visit.form.get("tested_on", ""), "%Y-%m-%d").date()
    except ValueError:
        return add_page(web, visit, place, "Pick the day of the test.")
    try:
        return _go(_here(place, place.coach.labs.add(place.person, visit.photo[0], tested_on)))
    except ApiError as e:
        return add_page(web, visit, place, f"{e.message}.")


def one_page(web, visit: Visit, place: Place, report: int, problem: str = "") -> Page:
    r, here = _find(place, report), _here(place, report)
    shown = [f'<a href="{here}/pages/{n}"><img src="{here}/pages/{n}" alt="Page {n}. Opens larger"></a>'
             f'<a class="b o" href="{here}/pages/{n}/download" aria-label="Download page {n}">Download</a>' for n in range(1, r.pages + 1)]
    return _page(422 if problem else 200, f"Test on {day_said(r.tested_on)}", _back(_here(place), _whose(place)),
                 _p(problem, "bad") if problem else "", *shown,
                 *([_picture_form(f"{here}/pages", "Another page", "Add this page", kind="o"),
                    _link(f"{here}/remove", "Remove this lab report", "x")] if place.may_change else []))


def save_page(web, visit: Visit, place: Place, report: int) -> Page:
    if visit.photo is None:
        return one_page(web, visit, place, report, NO_PICTURE)
    try:
        place.coach.labs.add_page(report, visit.photo[0])
    except ApiError as e:
        if e.status == 404:
            raise _gone(place)
        return one_page(web, visit, place, report, f"{e.message}.")
    return _go(_here(place, report))


def picture(web, visit: Visit, place: Place, report: int, page: int) -> Page:
    found = place.coach.labs.picture(report, page)
    if found is None:
        raise _gone(place)
    data, mime = found
    kept = [h for h in HEADERS if h[0] not in ("Content-Type", "Content-Security-Policy")]
    return Page(200, data, (("Content-Type", mime), *kept))


def download(web, visit: Visit, place: Place, report: int, page: int) -> Page:
    """The same picture, as a file to save. The app saves it under this name too."""
    r, shown = _find(place, report), picture(web, visit, place, report, page)
    name = f"Lab report {r.tested_on.isoformat()} page {page}.{pictures.ending(dict(shown.headers)['Content-Type'])}"
    return Page(200, shown.html, (*shown.headers, ("Content-Disposition", f'attachment; filename="{name}"')))


def remove_page(web, visit: Visit, place: Place, report: int) -> Page:
    r, here = _find(place, report), _here(place, report)
    others = "The people you share with" if place.is_mine else f"{place.name} and the others"
    return _page(200, "Remove this lab report?", _back(here),
                 _p(f"{'The picture is' if r.pages == 1 else f'Its {r.pages} pictures are'} deleted. Backup copies are gone about 7 days later."
                    f" {others} won’t see it any more either."),
                 _button(f"{here}/remove", "Yes, remove it", "x"), _link(here, "No, keep it", ""))


def remove(web, visit: Visit, place: Place, report: int) -> Page:
    place.coach.labs.remove(report, place.person)
    return _go(_here(place))


# As `web.PEOPLE_ROUTES`; the first `<id>` in it is a lab report's, the second a page's number.
LAB_ROUTES = (
    ("GET", "/lab-reports", VIEWS, list_page),
    ("GET", "/lab-reports/add", CHANGES, add_page),
    ("POST", "/lab-reports/add", CHANGES, add),
    ("GET", "/lab-reports/<id>", VIEWS, one_page),
    ("POST", "/lab-reports/<id>/pages", CHANGES, save_page),
    ("GET", "/lab-reports/<id>/pages/<id>", VIEWS, picture),
    ("GET", "/lab-reports/<id>/pages/<id>/download", VIEWS, download),
    ("GET", "/lab-reports/<id>/remove", CHANGES, remove_page),
    ("POST", "/lab-reports/<id>/remove", CHANGES, remove),
)
