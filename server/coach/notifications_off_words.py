"""What caregivers are told while notifications are off on the owner's phone (#267), for the web pages and the apps (ADR 0022): plain text,
never HTML. `name`: what the reader calls the owner, who isn't told any of it."""

TURNED_OFF = "Notifications are turned off."


def are_off(name: str) -> str:
    """The line under the name."""
    return f"Notifications are off on {name}’s phone"


def cant_show(name: str) -> str:
    """What that means: the heading of the card."""
    return f"Reminders can’t show on {name}’s phone"


def what_to_do(name: str) -> str:
    return f"{TURNED_OFF} Ask {name} to open the app. It shows how to turn them on."


def in_summary(name: str) -> str:
    """The last line of a summary about medicines."""
    return f"{cant_show(name)}. {TURNED_OFF}"


def in_alert(name: str, reminders: int) -> str:
    """In the alert about so many reminders that weren't answered. They may, as the server knows how the phone is set now, not how it was then."""
    return (f"Notifications are turned off on {name}’s phone, so {name} may not have seen the"
            f" {'reminder' if reminders == 1 else 'reminders'}.")
