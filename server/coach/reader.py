"""Who a sentence is written for (ADR 0022). The modules with the words (`coach/lab_words.py`) take one, so that they need no page."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Reader:
    """Someone who reads about an owner. `name`: what they call the owner; `is_owner`: they read about themselves."""
    name: str
    is_owner: bool

    @property
    def whose(self) -> str:
        return "your" if self.is_owner else f"{self.name}’s"
