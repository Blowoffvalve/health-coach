"""The cards for open alerts on "Your people", and a page for each (#56, #137, #155): the approved wireframes `two`, `missed`, `up` and
`bp-alert`.
Everything can be done on the card: say you'll check, or how it went, also without saying first that you'll check. They say what is
known, never that something is wrong, and who is checking, never who was told and didn't act."""
from zoneinfo import ZoneInfo

from coach.alerts import CANT, CHECK, FINE, HIGH, MISSED, NOT_TAKEN, NOT_UP, TAKEN, UP, since
from coach.errors import ApiError
from coach.store import CARES
from coach.web import Page, Place, Visit, _back, _button, _card, _go, _h2, _link, _missing, _p, _page, _row, _rows, _small, _whole_typed

PATHS = {MISSED: "/missed", NOT_UP: "/not-up", HIGH: "/very-high"}
MORE = "There’s more to check on now."


def cards(web, person: int) -> list[str]:
    """The open alerts, each on its own card."""
    return [_card(_h2(a["title"]), *map(_p, a["about"]), *_answers(web, a, on_card=True)) for a in web._coach.alerts_for(person)]


def _answers(web, alert: dict, on_card: bool = False) -> list[str]:
    """Who is checking, and the buttons one caregiver has. `on_card`: answering goes back to "Your people"."""
    who, checking = alert["who"], alert["checking"]
    zone = ZoneInfo(web._coach.circle(alert["circle"]).data.time_zone)
    say = lambda said, text, kind="": _button(f"/people/{alert['circle']}{PATHS[alert['kind']]}", text, kind, answer=said, alert=alert["id"],
                                              count=alert["count"], **({"card": 1} if on_card else {}))
    if checking and not checking["you"]:
        return [_p(f"{checking['name']} is checking, since {since(checking['since'], zone)}. You’ll be told how it went.")]
    went = {NOT_UP: ((UP, f"{who} is up now"),), HIGH: ((FINE, f"{who} is all right"),),
            MISSED: ((TAKEN, "They took it"), (NOT_TAKEN, "They didn’t take it"))}[alert["kind"]]
    check = {NOT_UP: f"I’ll check if {who} is up", HIGH: f"I’ll check on {who}", MISSED: "I’ll check on the medicine"}[alert["kind"]]
    if checking:
        return [_p("You’re checking on this. The others can see that."), say(*went[0]), *(say(*w, "o") for w in went[1:]),
                say(CANT, "I can’t check after all", "o")]
    return [_p("Nobody is checking yet."), say(CHECK, check),
            _p("Already know?"), *(say(*w, "o") for w in went)]


def missed_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, MISSED, problem)


def not_up_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, NOT_UP, problem)


def high_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, HIGH, problem)


def _alert_page(web, place: Place, kind: str, problem: str) -> Page:
    alert, back = place.coach.alerts.shown_to(place.person, kind), _back("/", "Your people")
    if alert is None:
        return _page(200, f"{place.name} is up, or someone has checked" if kind == NOT_UP else f"Nothing needs you about {place.name}", back)
    checking = alert["checking"]
    heading = f"{checking['name']} is checking on {place.name}" if checking and not checking["you"] else alert["title"]
    return _page(409 if problem else 200, heading, back, _p(problem, "bad") if problem else "", _p(f"{alert['title']}.") if heading != alert["title"] else "",
                 *([_p(alert["about"][0]), _rows(*(_row(*sign) for sign in alert["signs"])), _p(alert["silent"]) if alert["silent"] else "",
                    _p("The phone may just be on its charger. A call will tell you more than this page can.")] if kind == NOT_UP else
                   map(_p, alert["about"])),
                 *_answers(web, alert), _link(f"{place.path}/first-up/alert", "Change this alert") if kind == NOT_UP else
                 _link(f"{place.path}/blood-pressure/readings", "See the readings") if kind == HIGH else "",
                 _small(f"Times are where {place.name} is."))


def answer_missed(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, MISSED)


def answer_not_up(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, NOT_UP)


def answer_high(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, HIGH)


def _answer(web, visit: Visit, place: Place, kind: str) -> Page:
    form = visit.form
    try:
        left = place.coach.alerts.answer(_whole_typed(form.get("alert", "")) or 0, place.person, form.get("answer", ""),
                                         _whole_typed(form.get("count", "")))
    except ApiError as e:
        if e.status == 400:
            raise _missing()
        # It ended, someone else is checking, or there is more: the page says which.
        return _alert_page(web, place, kind, MORE if e.status == 409 else "")
    return _go(f"{place.path}{PATHS[kind]}" if left and "card" not in form else "/")


# As `web.PEOPLE_ROUTES`.
ALERT_ROUTES = (
    ("GET", "/missed", CARES, missed_page),
    ("POST", "/missed", CARES, answer_missed),
    ("GET", "/not-up", CARES, not_up_page),
    ("POST", "/not-up", CARES, answer_not_up),
    ("GET", "/very-high", CARES, high_page),
    ("POST", "/very-high", CARES, answer_high),
)
