"""What is said about the features, conditions, measurements and Home (#379), for the web pages and the apps (ADR 0022): plain text, never HTML.
What only belongs to a page, such as its buttons, is in `coach/web.py`. What the features are called is in `coach/changes.py`, as the record
of settings changes says it too; what suggests one is decided in `coach/suggest.py`."""
from dataclasses import dataclass

from coach.changes import listed
from coach.reader import Reader
from coach.schema import FULL, SIMPLE
from coach.suggest import GLUCOSE_SENSOR, Feature

# The features, as a list. Below it: what turning one off does.
TURNING_OFF = "Turning one off stops its reminders. What it has saved is kept."
# What leads to it, and from it to the conditions and measurements: what it is called, and what is there.
FEATURES = "Features", "Conditions, and what’s switched on"
SETUP = "Conditions, height and weight", "Used to suggest features"
NO_SUCH_FEATURE = "There’s no such feature"

# The same for the admin, who reads about everyone.
ALWAYS_ON_ADMIN = "Always on: sync, steps, sleep, heart rate and reminders."
TURNING_OFF_ADMIN = "Turning one off stops its reminders and hides its screens. What it has saved is kept."

# Choosing them for the first time, or again after the conditions.
CHOOSE = "Choose your features"
CHOOSE_WHY = "A few questions about your health, then you pick what the coach helps with. Nothing is on until then."
WHICH_ON = "Which features should be on?"
TICKED = "We’ve ticked the ones that fit. Change any of them."

# A new glucose sensor.
TURN_ON_GLUCOSE = "Do you want to turn on Glucose? It shows the readings, and asks about a meal when glucose rises and none was logged."
NO_ANSWER = "Pick one of the buttons"

# Conditions.
CONDITIONS_USE = "They’re only used to suggest features. Tick any that apply, or none."
NO_SUCH_CONDITION = "There’s no such condition"
# On a copy to print, for someone without any.
NO_CONDITIONS = "None entered."

# Measurements. What each is called, by its name in the body profile, and in a reason.
MEASUREMENTS_USE = "Used to estimate calories burned."
SEX = "Sex"
SEXES = {"female": "Female", "male": "Male"}
MEASUREMENTS = {"birth_year": "Year of birth", "height_cm": "Height in cm", "weight_kg": "Weight in kg"}
NO_SEX = "Choose a sex."
CAN_SKIP = "You can also skip this for now."

# Home.
HOMES = {SIMPLE: "Reminders and big buttons", FULL: "Everything on one screen"}
SHOWING = "Showing now"
NO_SUCH_HOME = "Pick Simple or Full"


@dataclass(frozen=True)
class Condition:
    text: str  # as asked about someone
    reason: str  # "Suggested: ..."
    own_text: str | None = None  # as asked of the owner, if that differs


# By the ids in `suggest.CONDITIONS`.
CONDITIONS = {
    "stroke": Condition("Has had a stroke", "stroke", "You’ve had a stroke"),
    "high_blood_pressure": Condition("High blood pressure", "high blood pressure"),
    "afib": Condition("AFib (irregular heartbeat)", "AFib"),
    "diabetes": Condition("Diabetes", "diabetes"),
    "prediabetes": Condition("Pre-diabetes", "pre-diabetes"),
    "sleep_apnea": Condition("Sleep apnea", "sleep apnea"),
    "weight_goal": Condition("Losing weight is a goal", "losing weight"),
}
# What suggests a feature, in "Suggested: ...".
REASONS = {**{c: condition.reason for c, condition in CONDITIONS.items()}, GLUCOSE_SENSOR: "a glucose sensor is sending data"}


def whose_features(reader: Reader) -> str:
    """What the list is called."""
    return "Your features" if reader.is_owner else features_for(reader.name)


def features_for(name: str) -> str:
    return f"Features for {name}"


def always_on(has_watch: bool) -> str:
    return "Always on: steps, sleep, heart rate and reminders." if has_watch else "Always on: steps and reminders."


def on_or_off(is_on: bool) -> str:
    return "On" if is_on else "Off"


def suggested(feature: Feature) -> str:
    """Why one is ticked; empty if nothing suggests it, or it was turned down."""
    return f"Suggested: {listed(REASONS[r] for r in feature.reasons)}" if feature.reasons and (feature.is_on or feature.is_suggested) else ""


def sensor_is_sending(reader: Reader) -> str:
    return f"{'Your' if reader.is_owner else reader.whose} glucose sensor is sending data"


def ask_conditions(reader: Reader) -> str:
    return f"Do any of these apply to {'you' if reader.is_owner else reader.name}?"


def condition(which: str, reader: Reader) -> str:
    """One to tick."""
    there = CONDITIONS[which]
    return reader.is_owner and there.own_text or there.text


def who_sees_conditions(reader: Reader) -> str:
    return f"Only people who can see {reader.whose} data can see these."


def whose_measurements(reader: Reader) -> str:
    return "Your measurements" if reader.is_owner else f"{reader.whose} measurements"


def measured(value: float | None) -> str:
    """A height or weight to one decimal; empty without one."""
    return "" if value is None else f"{round(value, 1):g}"


def wrong_measurement(field: str | None, message: str) -> str:
    """Why measurements are refused, from what the API answers (`ApiError`): it says "height_cm must be ...". Anything but a number is the sex."""
    return f"{MEASUREMENTS[field]}{message.removeprefix(field)}." if field in MEASUREMENTS else NO_SEX


def whose_home(reader: Reader) -> str:
    return "Your Home" if reader.is_owner else f"{reader.whose} Home"


def what_home_is(reader: Reader) -> str:
    return f"The first screen of the app on {reader.whose} phone."


def home_name(home: str) -> str:
    return home.capitalize()


def home_now(home: str) -> str:
    """Which one shows, in a list of other things."""
    return f"{home_name(home)}. The app’s first screen"
