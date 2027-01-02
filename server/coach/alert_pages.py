"""The cards for open alerts on "Your people", and a page for each (#56, #137, #155, #179): the approved wireframes `two`, `missed`,
`up`, `bp-alert`, `tz-night` and `tz-high`. An offline phone has its card on the owner's page instead (`of-care`), and so has one that is back (`of-back`).
Everything can be done on the card: say you'll check, or how it went, also without saying first that you'll check. They say what is
known, never that something is wrong, and who is checking, never who was told and didn't act. The sentences are in `coach/alert_words.py` and
`coach/alerts.py`."""
from html import escape

from coach import alert_words
from coach.alert_kinds import ANSWERS, CANT, CHECK, HIGH, MISSED, NOT_UP, OFFLINE
from coach.errors import ApiError
from coach.store import CARES
from coach.web import Page, Place, Visit, _back, _box, _button, _card, _go, _h2, _link, _missing, _p, _page, _row, _rows, _small, _whole_typed

PATHS = {MISSED: "/missed", NOT_UP: "/not-up", HIGH: "/very-high", OFFLINE: "/phone-offline"}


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
    kind, who, checking = alert["kind"], alert["who"], alert["checking"]
    say = lambda said, look="": _button(f"/people/{alert['circle']}{PATHS[kind]}", alert_words.button(kind, said, who), look, answer=said,
                                        alert=alert["id"], count=alert["count"], **({"card": 1} if on_card else {}))
    parts = [_p(alert_words.checking(kind, who, checking)), _small(alert["whose_times"]) if alert["whose_times"] else ""]
    if checking and not checking["you"]:
        return parts
    went = [said for said in ANSWERS[kind] if said not in (CHECK, CANT)]
    if checking:
        return [*parts, say(went[0]), *(say(said, "o") for said in went[1:]), say(CANT, "o")]
    # While the phone is offline, nobody knows how the owner is before reaching out.
    known = [] if kind == OFFLINE else [_p(alert_words.IF_KNOWN), *(say(said, "o") for said in went)]
    return [*parts, say(CHECK), *known]


def missed_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, MISSED, problem)


def not_up_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, NOT_UP, problem)


def high_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    return _alert_page(web, place, HIGH, problem)


def _alert_page(web, place: Place, kind: str, problem: str) -> Page:
    alert, back = place.coach.alerts.shown_to(place.person, kind), _back("/", "Your people")
    if alert is None:
        return _page(200, alert_words.none_open(kind, place.name), back)
    checking = alert["checking"]
    heading = alert_words.someone_checking(checking["name"], place.name) if checking and not checking["you"] else alert["title"]
    return _page(409 if problem else 200, heading, back, _p(problem, "bad") if problem else "", _p(f"{alert['title']}.") if heading != alert["title"] else "",
                 *([_p(alert["about"][0]), _rows(*(_row(*sign) for sign in alert["signs"])), _p(alert["silent"]) if alert["silent"] else "",
                    _p(alert_words.JUST_CALL)] if kind == NOT_UP else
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
        return _alert_page(web, place, kind, alert_words.MORE if e.status == 409 else "")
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
