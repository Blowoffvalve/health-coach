"""The model client: the one boundary between the coach and an AI model. Tests swap in a fake."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class MealItem:
    name: str
    kcal: int


@dataclass(frozen=True)
class Revision:
    """What a meal's re-estimate starts from: its items as they stand, what the user said was wrong, oldest first, and
    the items they took off because they didn't eat them."""
    items: tuple[MealItem, ...]
    notes: tuple[str, ...]
    not_eaten: tuple[MealItem, ...] = ()


class ModelError(Exception):
    """The model couldn't give a usable answer (unreachable, timed out, or replied with nonsense)."""


class ModelClient(Protocol):
    def estimate_meal(self, photo: bytes | None, mime: str | None, caption: str | None,
                      revision: Revision | None = None, marked: bool = False) -> list[MealItem]:
        """An itemised, deliberately high calorie estimate for the plate in the photo, or (no photo) for the meal the
        caption describes. With a `revision`, the estimate again, corrected by the user's notes; it may then have
        neither photo nor caption. `marked`: the photo has the user's marks drawn on it, and only the food they mark
        was eaten, unless their words say otherwise."""

    def spent_this_month(self) -> float:
        """What the calls cost since the start of the month (UTC), in US dollars."""

    def write_summary(self, facts: dict) -> str:
        """The morning summary's text, a few plain sentences, from `facts` (see engine.summary_facts). The server adds
        the clinician flags after it."""
