"""The conditions someone can tick, and which modules they and connected devices suggest (#72).

A suggestion only ticks a box for a person to confirm; nothing here switches anything. Medication (#56) and blood pressure
(#58) join `REASONS` once they are built: high blood pressure and AFib suggest nothing until then."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Condition:
    text: str  # as asked about someone
    reason: str  # "Suggested: ..."
    own_text: str | None = None  # as asked of the owner, if that differs


CONDITIONS = {
    "stroke": Condition("Has had a stroke", "stroke", "You’ve had a stroke"),
    "high_blood_pressure": Condition("High blood pressure", "high blood pressure"),
    "afib": Condition("AFib (irregular heartbeat)", "AFib"),
    "diabetes": Condition("Diabetes", "diabetes"),
    "prediabetes": Condition("Pre-diabetes", "pre-diabetes"),
    "sleep_apnea": Condition("Sleep apnea", "sleep apnea"),
    "weight_goal": Condition("Losing weight is a goal", "losing weight"),
}
# A connected device that suggests a module, as `Condition`s do.
GLUCOSE_SENSOR = "glucose_sensor"
SAID = {**{c: condition.reason for c, condition in CONDITIONS.items()}, GLUCOSE_SENSOR: "a glucose sensor is sending data"}

# Module -> what suggests it, in the order it is said.
REASONS = {
    "glucose": (GLUCOSE_SENSOR,),
    "meals": ("diabetes", "prediabetes", "weight_goal"),
    "weigh_in": ("stroke", "diabetes", "prediabetes", "weight_goal"),
    "walk": (),
    "sleep": ("sleep_apnea",),
}


@dataclass(frozen=True)
class Feature:
    """A module as the setup pages list it. `reasons`: what suggests it now, in words. `is_suggested`: it is off, and
    something suggests it that nobody has turned down."""
    module: str
    is_on: bool
    reasons: tuple[str, ...]
    is_suggested: bool


def feature(module: str, is_on: bool, suggesting: frozenset[str], answered: frozenset[str]) -> Feature:
    """`suggesting`: the ids of everything true of the circle; `answered`: those that suggested the module when someone last decided
    on it."""
    reasons = [r for r in REASONS[module] if r in suggesting]
    return Feature(module, is_on, tuple(SAID[r] for r in reasons), not is_on and bool(set(reasons) - answered))
