"""What caregivers see while notifications are off on the owner's phone (#267): the approved wireframes `nt-*`. The sign beside the name is
`web._with_sign`, the sentence in the alert about missed medicines in `coach/alerts.py`."""
from html import escape

from coach.store import CARES
from coach.web import Page, Place, Visit, _back, _button, _go, _p, _page, _quiet, cant_show

WHAT_TO_DO = "Notifications are turned off. Ask {name} to open the app. It shows how to turn them on."


def card(place: Place) -> str:
    """On the owner's page, until this caregiver taps OK."""
    if place.is_mine or not place.coach.notifications_off.shows_card(place.person):
        return ""
    return _quiet(f"<strong>{escape(cant_show(place.name))}</strong>", _p(WHAT_TO_DO.format(name=place.name)),
                  _button(f"{place.path}/notifications", "OK", "o"))


def notifications_page(web, visit: Visit, place: Place) -> Page:
    """What the line under the name opens: the same as the card, also for someone who dismissed that."""
    if not place.coach.notifications_off.shows:
        return _go(place.path)
    return _page(200, cant_show(place.name), _back(place.path, place.name), _p(WHAT_TO_DO.format(name=place.name)))


def dismiss(web, visit: Visit, place: Place) -> Page:
    place.coach.notifications_off.dismiss(place.person)
    return _go(place.path)


# As `web.PEOPLE_ROUTES`.
NOTIFICATIONS_OFF_ROUTES = (
    ("GET", "/notifications", CARES, notifications_page),
    ("POST", "/notifications", CARES, dismiss),
)
