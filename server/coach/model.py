"""The model client: the one boundary between the coach and an AI model. Tests swap in a fake."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class MealItem:
    name: str
    kcal: int


@dataclass(frozen=True)
class Revision:
    """What a meal's re-estimate starts from: its items as they stand, and what the user said was wrong, oldest first."""
    items: tuple[MealItem, ...]
    notes: tuple[str, ...]


class ModelError(Exception):
    """The model couldn't give a usable answer (unreachable, timed out, or replied with nonsense)."""


class ModelClient(Protocol):
    def estimate_meal(self, photo: bytes | None, mime: str | None, caption: str | None,
                      revision: Revision | None = None) -> list[MealItem]:
        """An itemised, deliberately high calorie estimate for the plate in the photo, or (no photo) for the meal the
        caption describes. With a `revision`, the estimate again, corrected by the user's notes; it may then have
        neither photo nor caption."""

    def write_summary(self, facts: dict) -> str:
        """The morning summary's text, a few plain sentences, from `facts` (see engine.summary_facts). The server adds
        the clinician flags after it."""
