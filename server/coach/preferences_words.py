"""What is said about a person's own preferences (#77), for the web pages and the apps (ADR 0022): text or voice, quiet hours, "wake me",
summaries, their own time, and which alerts they get about someone. Plain text, never HTML. What only belongs to a page, such as its title
and "Save", is in the pages' code.

They are only ever read by the person they belong to, so they say "you". A `name` is what they call the owner a line is about. A sentence
about an owner's preferences that a caregiver reads too takes a `Reader`. Times of day are "HH:MM", as they are stored."""
from collections.abc import Iterable
from datetime import datetime

from coach import engine, local_time
from coach.changes import clock, listed
from coach.reader import Reader

# The page in one line, for an owner and for a caregiver.
OWNER_HAS = "Text or voice, and quiet hours"
CAREGIVER_HAS = "Your time, quiet hours and summaries"

# Why something is refused.
CANT_BE_RIGHT = "That can’t be right."
BOTH_TIMES = "Give both times, or neither. They must differ."
NO_CITY = "Pick a city."
# What someone typed finds no time zone.
CITY_NOT_FOUND = "We can’t find that one. Try a bigger city near you."


# Text or voice: each choice, and what it does ---------------------------------------------

TEXT_AND_VOICE = "Text and voice", "Messages can speak"
TEXT_ONLY = "Text only", "Nothing speaks"
# For an owner.
WHAT_SPEAKS = "For now, only medicine reminders speak, if you haven’t answered them."


def chose_text_only(reader: Reader) -> str:
    """Beside how an owner's reminders reach them: nothing speaks, whatever is chosen there."""
    return ("You chose text only, so nothing speaks. You can change that under “Text or voice”." if reader.is_owner else
            f"{reader.name} chose text only, so nothing speaks.")


# Quiet hours ------------------------------------------------------------------------------

QUIET_FROM, QUIET_UNTIL = "Quiet from", "Quiet until"
# Once alerts are on.
ANY_HOUR = "They come at any hour, unless you set quiet hours."


def quiet_hours(is_caregiver: bool, is_owner: bool) -> str:
    """What they do, for someone who can be both."""
    said = ("In your time, not theirs. Alerts wait until they end, unless you marked one “wake me”." if is_caregiver else
            "The times are where you are now.") + " Leave both empty for no quiet hours."
    return said + (" A medicine due in them makes a sound only if whoever added it said it may, or if it was added before anyone was"
                   " asked. You can change that on the medicine’s page. Your other reminders don’t follow them: they come as before."
                   if is_owner else "")


# Medicines due in the owner's quiet hours. `times`: those of its times that are in them, at least one.

# After saving quiet hours that silence some: the heading above them, and why.
NOW_SILENT = "These medicines won’t make a sound"
WHY_SILENT = "They’re due in your quiet hours, so they’re only shown on the screen then. Tap one to let it make a sound."
# Under `make_a_sound`.
LEFT_EMPTY = "Leave it empty, and it’s only shown on the screen then"
# Where the times of every medicine's reminders are chosen.
OWN_RULE = "A medicine in quiet hours can have its own rule: see its page."


def _at(times: Iterable[str]) -> str:
    return listed([clock(t) for t in times])


def due_in_them(medicine: str, times: Iterable[str], makes_sound: bool) -> str:
    """A medicine in the list of those due in them."""
    return f"{medicine}, {_at(times)}: {'makes a sound' if makes_sound else 'no sound, only shown'}"


def is_in_them(reader: Reader, times: Iterable[str]) -> str:
    return f"{_at(times)} is in {reader.whose} quiet hours."


def make_a_sound(times: Iterable[str]) -> str:
    """The choice for one medicine."""
    return f"Make a sound at {_at(times)}"


def makes_a_sound(times: Iterable[str], makes_sound: bool) -> str:
    """What was chosen for one medicine."""
    return f"Yes, at {_at(times)}" if makes_sound else f"No: at {_at(times)} it’s only shown on the screen"


# Summaries --------------------------------------------------------------------------------

# One of `schema.CADENCES` -> how often, in the order they are shown.
SUMMARY = {"daily": "Every day", "few_days": "Every few days", "weekly": "Every week"}


# Their own time ---------------------------------------------------------------------------

SHOW_TIME = "Show my time"
WHO_SEES_TIME = "The people whose data you see can see what time it is for you. They don’t see where you are."
TIME_NOT_SET = "Not set yet."
FIND_CITY = "Find a big city in your time zone"


def who_will_see_time(names: list[str]) -> str:
    """`WHO_SEES_TIME`, when they are first asked. `names`: the owners'."""
    return (f"{listed(names)} {'sees' if len(names) == 1 else 'see'} what time it is for you, so they can pick a good moment to call."
            " They don’t see where you are.")


def time_of(zone: str) -> str:
    """"Lagos time"."""
    return f"{local_time.city(zone)} time"


def time_now(zone: str, now: datetime) -> str:
    return f"It’s {local_time.time_in(zone, now)} now."


def is_it(zone: str, now: datetime) -> str:
    """Asks whether the zone their browser is in is right."""
    return f"Is it {local_time.time_in(zone, now)} where you are?"


def device_is_on(zone: str, is_phone: bool) -> str:
    """Under `is_it`. `is_phone`: they are asked on a phone, so far as is known."""
    return f"{'Your phone' if is_phone else 'This browser'} is on {time_of(zone)}. Your quiet hours go by it."


def have_moved(new: str) -> str:
    """Asks whether they are where their browser is now."""
    return f"Are you on {time_of(new)} now?"


def both_times(new: str, old: str, now: datetime) -> str:
    """Under `have_moved`: what time it is in both zones."""
    there = local_time.time_in(old, now)
    if local_time.is_same_now(new, old, now):
        return f"It’s {there} in both now, but not all year."
    return f"It’s {local_time.with_day(new, old, now, ' there')}, and {there} in {local_time.city(old)}."


def quiet_hours_go_by(zone: str) -> str:
    return f"Your quiet hours go by {time_of(zone)}."


def use_time(new: str) -> str:
    """The answers to `have_moved`: this, and `keep_time`."""
    return f"Yes, use {time_of(new)}"


def keep_time(old: str) -> str:
    return f"No, keep {time_of(old)}"


def zone_said(zone: str, here: str, now: datetime) -> str:
    """Under a city to choose: what time it is there, and which other cities go by it. `here`: where they are, so far as is known."""
    also = local_time.ALSO.get(zone)
    return f"It’s {local_time.with_day(zone, here, now, ' there')}" + (f". Also {listed(also)}" if also else "")


def time_for(name: str, zone: str, here: str, now: datetime) -> str:
    """What an owner reads of a caregiver's time. `name`: the caregiver's; `here`: the owner's zone."""
    return f"It’s {local_time.with_day(zone, here, now)} for {name} now"


# Which alerts they get about someone ------------------------------------------------------

# Behind `alerts_about`.
WHICH_ALERTS = "Which ones you get"
# About glucose, which needs a warning.
NOT_TO_CATCH_A_LOW = "Readings can come hours late. Don’t rely on this to catch a low."
WAKES_FOR_GLUCOSE = "With “wake me”, glucose comes straight away only if the reading is less than an hour old."
# What can go through their quiet hours without "wake me", and what it does.
DONT_WAIT = "Don’t wait with very high blood pressure", "Tell me straight away, also in my quiet hours"


def wake_me(name: str) -> str:
    return f"Wake me for alerts about {name}"


def alerts_about(name: str) -> str:
    return f"Alerts about {name}"


def what_we_tell(name: str) -> str:
    """The choice of alerts in one line, on the owner's page."""
    return f"What we tell you about {name}"


def chosen_for(name: str) -> str:
    return f"For {name}. You can change this later in “My preferences”."


def alert_choices(name: str) -> dict[str, tuple[str, str]]:
    """Each alert someone can choose, by its field of `store.Caregiver`: what it is about, and when it comes."""
    return {"high_pressure": ("A very high blood pressure reading", "Above 180, or above 120 for the lower number"),
            "not_up": (f"{name} isn’t up yet", "When it’s much later than usual"),
            "phone_offline": (f"{name}’s phone is offline", "After 24 hours"),
            "phone_back": (f"{name}’s phone is back online", "After 24 hours or more offline"),
            "glucose": ("Low or very high glucose", f"Under {engine.LOW_MG_DL}, or over {engine.HIGH_MG_DL} more than once in a day")}


def missed_medicines(name: str) -> str:
    """The alerts nobody can turn off."""
    return f"Alerts about missed medicines are always on, but can’t reach you while {name}’s phone is offline."


def alerts_wait(name: str) -> str:
    return f"Alerts wait until your quiet hours end, unless you chose “wake me” for {name}."
