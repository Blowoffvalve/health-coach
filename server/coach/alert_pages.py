"""The cards for open alerts on "Your people", and a page for each (#56, #137, #155, #179): the approved wireframes `two`, `missed`,
`up`, `bp-alert`, `tz-night` and `tz-high`. An offline phone has its card on the owner's page instead (`of-care`), and so has one that is back (`of-back`).
Everything can be done on the card: say you'll check, or how it went, also without saying first that you'll check. They say what is
known, never that something is wrong, and who is checking, never who was told and didn't act."""
from html import escape

from coach.alerts import CANT, CHECK, FINE, HIGH, MISSED, NOT_TAKEN, NOT_UP, OFFLINE, TAKEN, UP
from coach.errors import ApiError
from coach.store import CARES
from coach.web import Page, Place, Visit, _back, _box, _button, _card, _go, _h2, _link, _missing, _p, _page, _row, _rows, _small, _whole_typed

PATHS = {MISSED: "/missed", NOT_UP: "/not-up", HIGH: "/very-high", OFFLINE: "/phone-offline"}
MORE = "There’s more to check on now."


def cards(web, alerts: list[dict]) -> list[str]:
    """The open alerts, each on its own card."""
    return [_card(_h2(a["title"]), *map(_p, a["about"]), _their_time(a, on_card=True), *_answers(web, a, on_card=True)) for a in alerts]


def _their_time(alert: dict, on_card: bool = False) -> str:
    """What time it is for the owner, and that they are usually asleep, before someone calls (#93). Set off as a card of its own, or as a grey
    box on the alert's card (`on_card`): a card on a card doesn't show."""
    there, asleep = alert["there"], alert["asleep"]
    if alert["kind"] == HIGH:
        return _p(there) if there else ""
    if not there and not asleep:
        return ""
    return (_box if on_card else _card)(f"<strong>{escape(there)}</strong>" if there else "", _p(asleep) if asleep else "")


def phone_card(web, place: Place) -> str:
    """On the owner's page, for a caregiver: that the owner's phone is offline, for as long as it is, with who is reaching out if they are told of
    that; or that it is back, until they say OK."""
    alerts = place.coach.alerts
    if said := alerts.offline_said(place.person):
        alert = next((a for a in alerts.open_for(place.person) if a["kind"] == OFFLINE), None)
        return _card(_h2(said["title"]), *map(_p, said["about"]), *(_answers(web, alert) if alert else ()))
    if back := alerts.back_for(place.person):
        return _card(_h2(back["title"]), *map(_p, back["about"]), _button("/read", "OK", "o", id=back["notice"], circle=place.circle))
    return ""


def _answers(web, alert: dict, on_card: bool = False) -> list[str]:
    """Who is checking, and the buttons one caregiver has. `on_card`: answering goes back to "Your people"."""
    who, checking = alert["who"], alert["checking"]
    whose_times = _small(alert["whose_times"]) if alert["whose_times"] else ""
    say = lambda said, text, kind="": _button(f"/people/{alert['circle']}{PATHS[alert['kind']]}", text, kind, answer=said, alert=alert["id"],
                                              count=alert["count"], **({"card": 1} if on_card else {}))
    if alert["kind"] == OFFLINE:
        if checking and not checking["you"]:
            return [_p(f"{checking['name']} is reaching out to {who}, since {checking['since_said']}. You’ll be told how it went."), whose_times]
        if checking:
            return [_p(f"You’re reaching out to {who}. The others can see that."), whose_times, say(FINE, f"{who} is all right"),
                    say(CANT, "I can’t after all", "o")]
        return [_p("Nobody is reaching out yet."), whose_times, say(CHECK, f"I’ll reach out to {who}")]
    if checking and not checking["you"]:
        return [_p(f"{checking['name']} is checking, since {checking['since_said']}. You’ll be told how it went."), whose_times]
    went = {NOT_UP: ((UP, f"{who} is up now"),), HIGH: ((FINE, f"{who} is all right"),),
            MISSED: ((TAKEN, "They took it"), (NOT_TAKEN, "They didn’t take it"))}[alert["kind"]]
    check = {NOT_UP: f"I’ll check if {who} is up", HIGH: f"I’ll check on {who}", MISSED: "I’ll check on the medicine"}[alert["kind"]]
    if checking:
        return [_p("You’re checking on this. The others can see that."), whose_times, say(*went[0]), *(say(*w, "o") for w in went[1:]),
                say(CANT, "I can’t check after all", "o")]
    return [_p("Nobody is checking yet."), whose_times, say(CHECK, check),
            _p("If you already know:"), *(say(*w, "o") for w in went)]


def missed_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, MISSED, problem)


def not_up_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, NOT_UP, problem)


def high_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, HIGH, problem)


def _alert_page(web, place: Place, kind: str, problem: str) -> Page:
    alert, back = place.coach.alerts.shown_to(place.person, kind), _back("/", "Your people")
    if alert is None:
        return _page(200, f"{place.name} is up, or someone has checked" if kind == NOT_UP else f"No alerts about {place.name}", back)
    checking = alert["checking"]
    heading = f"{checking['name']} is checking on {place.name}" if checking and not checking["you"] else alert["title"]
    return _page(409 if problem else 200, heading, back, _p(problem, "bad") if problem else "", _p(f"{alert['title']}.") if heading != alert["title"] else "",
                 *([_p(alert["about"][0]), _rows(*(_row(*sign) for sign in alert["signs"])), _p(alert["silent"]) if alert["silent"] else "",
                    _p("The phone may just be charging. The best way to find out is to call.")] if kind == NOT_UP else
                   map(_p, alert["about"])),
                 _their_time(alert), *_answers(web, alert), _link(f"{place.path}/first-up/alert", "Change this alert") if kind == NOT_UP else
                 _link(f"{place.path}/blood-pressure/readings", "See the readings") if kind == HIGH else "")


def answer_missed(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, MISSED)


def answer_not_up(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, NOT_UP)


def answer_high(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, HIGH)


def offline_page(web, visit: Visit, place: Place) -> Page:
    """It is on the owner's page."""
    return _go(place.path)


def answer_offline(web, visit: Visit, place: Place) -> Page:
    return _answer(web, visit, place, OFFLINE)


def _answer(web, visit: Visit, place: Place, kind: str) -> Page:
    form = visit.form
    try:
        left = place.coach.alerts.answer(_whole_typed(form.get("alert", "")) or 0, place.person, form.get("answer", ""),
                                         _whole_typed(form.get("count", "")))
    except ApiError as e:
        if e.status == 400:
            raise _missing()
        if kind == OFFLINE:
            return _go(place.path)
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
    ("GET", "/phone-offline", CARES, offline_page),
    ("POST", "/phone-offline", CARES, answer_offline),
)
