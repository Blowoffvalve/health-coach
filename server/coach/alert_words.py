"""What is said about answering an alert, for the web pages and the apps (ADR 0022): the words on its buttons, who is checking, what is said
after an answer, and the time where the owner is. Plain text, never HTML. What an alert is about is in `coach/alerts.py`; what only belongs to
a page, such as its links, in `coach/alert_pages.py`.

Only caregivers read these, never the owner, so they take `who`: what the reader calls the owner. They say who is checking, never who was told
and didn't act."""
from datetime import datetime

from coach.alert_kinds import CANT, CHECK, FINE, HIGH, MISSED, NOT_TAKEN, NOT_UP, OFFLINE, TAKEN, UP
from coach.changes import about_minute, clock

# Above the answers of someone who hasn't said that they'll check.
IF_KNOWN = "If you already know:"
# Why an answer isn't taken: more doses joined the alert since they read it.
MORE = "There’s more to check on now."
# For an owner who isn't up yet.
JUST_CALL = "The phone may just be charging. The best way to find out is to call."


# The buttons ------------------------------------------------------------------------------

def button(kind: str, answer: str, who: str) -> str:
    """The words on the button that gives this answer to an alert of this kind."""
    if answer == CHECK:
        return {NOT_UP: f"I’ll check if {who} is up", HIGH: f"I’ll check on {who}", MISSED: "I’ll check on the medicine",
                OFFLINE: f"I’ll reach out to {who}"}[kind]
    if answer == CANT:
        return "I can’t after all" if kind == OFFLINE else "I can’t check after all"
    return {UP: f"{who} is up now", FINE: f"{who} is all right", TAKEN: "They took it", NOT_TAKEN: "They didn’t take it"}[answer]


# Who is checking --------------------------------------------------------------------------

def checking(kind: str, who: str, by: dict | None) -> str:
    """Who is, in a sentence or two. `by`: an alert's `checking` (`Alerts.shown_to`); None if nobody is."""
    is_offline = kind == OFFLINE
    if by is None:
        return "Nobody is reaching out yet." if is_offline else "Nobody is checking yet."
    if by["you"]:
        return f"You’re {f'reaching out to {who}' if is_offline else 'checking on this'}. The others can see that."
    return f"{by['name']} is {f'reaching out to {who}' if is_offline else 'checking'}, since {by['since_said']}. You’ll be told how it went."


def someone_checking(name: str, who: str) -> str:
    """The same as a heading, for the others."""
    return f"{name} is checking on {who}"


# After an answer --------------------------------------------------------------------------

def none_open(kind: str, who: str) -> str:
    """In the place of an alert that has ended, or that there never was."""
    return f"{who} is up, or someone has checked" if kind == NOT_UP else f"No alerts about {who}"


def outcome(kind: str, answer: str, name: str, who: str, today: str) -> str:
    """How it went, for the others who were told. `name`: who answered. `today`: the day, as in a text that is stored (`medicines.stored_day`)."""
    if answer == UP:
        return f"{name} said {today} that {who} was up."
    if answer == FINE:
        return (f"{name} reached out to {who}, and says they’re all right." if kind == OFFLINE else
                f"{name} checked on {who} about the very high blood pressure, and says they’re all right.")
    return f"{name} checked on {who}: the medicine {'was' if answer == TAKEN else 'wasn’t'} taken."


def owner_answered(who: str) -> str:
    """It ended because the owner answered the reminders after all."""
    return f"{who} has answered: the medicine was taken."


def owner_was_up(who: str, at: datetime, day: str) -> str:
    """It ended because of a sign that they are up. `at`: on their clock; `day`: as `today` in `outcome`."""
    return f"{who} was up at {clock(f'{at:%H:%M}')} {day}."


# The time where the owner is ----------------------------------------------------------------

def since(at: datetime, who: str, is_same: bool) -> str:
    """When someone started checking, on the owner's clock (`at`). `is_same`: the reader's shows the same."""
    return clock(f"{at:%H:%M}") + ("" if is_same else f" where {who} is")


def asleep(who: str, wake: int) -> str:
    """Before someone calls in the owner's night. `wake`: when they usually get up, in minutes after midnight."""
    return f"{who} is usually asleep until about {about_minute(wake)}."
