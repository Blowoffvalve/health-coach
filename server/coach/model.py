"""The model client: the one boundary between the coach and an AI model. Tests swap in a fake."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class MealItem:
    name: str
    kcal: int


class ModelError(Exception):
    """The model couldn't give a usable answer (unreachable, timed out, or replied with nonsense)."""


class ModelClient(Protocol):
    def estimate_meal(self, photo: bytes | None, mime: str | None, caption: str | None) -> list[MealItem]:
        """An itemised, deliberately high calorie estimate for the plate in the photo, or (no photo) for the meal the
        caption describes."""
