"""What running the coach costs in a month, against the ceiling the admin set (#52)."""
from dataclasses import dataclass

# US dollars a month for hosting and every AI service together, and the share of it at which the admin is told.
CEILING = 50
WARN_AT = 0.8


@dataclass(frozen=True)
class Costs:
    """US dollars this month."""
    hosting: float
    ai: float = 0.0

    @property
    def near_ceiling(self) -> bool:
        return self.hosting + self.ai >= CEILING * WARN_AT

    @property
    def title(self) -> str:
        return f"Running costs are at ${self.hosting + self.ai:.0f} of ${CEILING} this month"

    @property
    def breakdown(self) -> str:
        return f"Hosting ${self.hosting:.0f}, AI ${self.ai:.0f}"
