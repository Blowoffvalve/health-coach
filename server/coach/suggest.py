"""The conditions someone can tick, and which modules they and connected devices suggest (#72).

A suggestion only ticks a box for a person to confirm; nothing here switches anything."""
from dataclasses import dataclass

# In the order they are asked.
CONDITIONS = ("stroke", "high_blood_pressure", "afib", "diabetes", "prediabetes", "sleep_apnea", "weight_goal")
# A connected device that suggests a module, as conditions do.
GLUCOSE_SENSOR = "glucose_sensor"

# Module -> what suggests it, in the order it is said (`coach/feature_words.py`).
REASONS = {
    "glucose": (GLUCOSE_SENSOR,),
    "meals": ("diabetes", "prediabetes", "weight_goal"),
    "weigh_in": ("stroke", "diabetes", "prediabetes", "weight_goal"),
    "walk": (),
    "sleep": ("sleep_apnea",),
    "medication": ("stroke", "high_blood_pressure", "afib", "diabetes"),
    "blood_pressure": ("stroke", "high_blood_pressure"),
}


@dataclass(frozen=True)
class Feature:
    """A module as the setup pages list it. `reasons`: the ids of what suggests it now. `is_suggested`: it is off, and
    something suggests it that nobody has turned down."""
    module: str
    is_on: bool
    reasons: tuple[str, ...]
    is_suggested: bool


def feature(module: str, is_on: bool, suggesting: frozenset[str], answered: frozenset[str]) -> Feature:
    """`suggesting`: the ids of everything true of the circle; `answered`: those that suggested the module when someone last decided
    on it."""
    reasons = [r for r in REASONS[module] if r in suggesting]
    return Feature(module, is_on, tuple(reasons), not is_on and bool(set(reasons) - answered))
