"""What caregivers see while notifications are off on the owner's phone (#267): the approved wireframes `nt-*`. What it says is in
`coach/notifications_off_words.py`, the sign beside the name `web._with_sign`."""
from html import escape

from coach import notifications_off_words
from coach.store import CARES
from coach.web import Page, Place, Visit, _back, _button, _card, _go, _p, _page


def card(place: Place) -> str:
    """On the owner's page, until this caregiver taps OK."""
    if place.is_mine or not place.coach.notifications_off.shows_card(place.person):
        return ""
    return _card(f"<strong>{escape(notifications_off_words.cant_show(place.name))}</strong>", _p(notifications_off_words.what_to_do(place.name)),
                 _button(f"{place.path}/notifications", "OK", "o"))


def notifications_page(web, visit: Visit, place: Place) -> Page:
    """What the line under the name opens: the same as the card, also for someone who dismissed that."""
    if not place.coach.notifications_off.shows:
        return _go(place.path)
    return _page(200, notifications_off_words.cant_show(place.name), _back(place.path, place.name),
                 _p(notifications_off_words.what_to_do(place.name)))


def dismiss(web, visit: Visit, place: Place) -> Page:
    place.coach.notifications_off.dismiss(place.person)
    return _go(place.path)


# As `web.PEOPLE_ROUTES`.
NOTIFICATIONS_OFF_ROUTES = (
    ("GET", "/notifications", CARES, notifications_page),
    ("POST", "/notifications", CARES, dismiss),
)
