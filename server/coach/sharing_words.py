"""What is said about who can see an owner's data (#74): inviting, letting in, stopping and leaving, and what people call each other. For the
web pages and the apps (ADR 0022): plain text, never HTML. What only belongs to a page, such as its buttons, is in `coach/web.py`. What
someone is told once it has happened is written in `coach/access.py`, and recent changes in `coach/changes.py`.

"You" is the owner, except where it says that it is for someone else."""
from coach.changes import listed
from coach.reader import Reader

# Who can see it, and what each can do.
NOBODY = "Nobody. Right now, nobody is told if you don’t answer a medicine reminder."
WAITS_FOR_YOU = "Waiting for your answer. Can’t see anything yet"
CAN_SEE = "Can see your health data"
# For a caregiver who tries to change something.
ONLY_SEES = "You can see this person’s data, but not change it"
# Why nothing can be done about someone any more.
HAS_CHANGED = "This has changed"
ANSWERED_ALREADY = "They have been answered already, or can’t see your data any more."

# Inviting someone.
WHOM = "Who do you want to add?"
THEIR_NAME = "Their name, as you say it"
YOUR_NAME = "What should they call you?"
WHAT_THEY_CAN_DO = "What they can do"
LINK_WORKS = "The link works once, within 48 hours."
# Goes before the link, in the owner's own message.
PLEASE_JOIN = "Please join me on the family coach. Tap this link within 2 days."

# For whoever opens an invitation.
INVITATION_STOPPED = "This invitation has stopped working"
ASK_FOR_ANOTHER = "Each one works once, for 2 days. Ask for a new one from the person who sent it."
OWN_INVITATION = "This is your own invitation"
SEND_IT = "Send it to the person you want to add."
IN_ALREADY = "You’re in this circle already"
STILL_WORKS = "The invitation still works for someone else."

# For a caregiver, or someone who waits to be one.
CALL_THEM = "If it takes long, give them a call."
NOBODY_SHARES = "Nobody is sharing their health data with you now."
WHAT_DO_YOU_CALL = "What do you call this person?"


# Why a name is refused.

def name_needed(most: int) -> str:
    """Their own, to join with."""
    return f"Your name is needed, at most {most} characters"


def alias_needed(most: int) -> str:
    """What one person calls another."""
    return f"What to call them is needed, at most {most} characters"


# Who can see it, and what each can do

def seen_by(reader: Reader) -> str:
    """The list a caregiver sees."""
    return f"The people who can see {reader.whose} health data"


def called(name: str, is_you: bool) -> str:
    """Someone in the list a caregiver sees."""
    return "You" if is_you else name


def may(can_change: bool) -> str:
    """What someone in a list can do."""
    return "Can see it, and can change reminders and medicines" if can_change else "Can see it"


def may_change(can_change: bool) -> str:
    """The same for one person by themselves, after CAN_SEE."""
    return "Can change your reminders and medicines" if can_change else "Can’t change anything"


def time_for(name: str, time: str) -> str:
    """`time`: theirs, as `local_time.with_day` says it."""
    return f"It’s {time} for {name} now"


def still_see(names: list[str]) -> str:
    """Who is left once someone's access has ended."""
    return (f"{listed(names)} still can." if names else
            "Nobody can see it now. Nobody is told if you don’t answer a medicine reminder.")


# Inviting someone

def can_they_change(name: str) -> str:
    return f"Can {name} change your reminders and medicines?"


def would(name: str, can_change: bool) -> str:
    """What each answer to `can_they_change` means."""
    return f"{name} can also change reminders and medicines" if can_change else f"{name} can only see your health data"


def send_to(name: str) -> str:
    return f"Send the invitation to {name}"


def not_yet(name: str) -> str:
    return f"{name} can’t see anything yet. When {name} joins, your phone will ask you to allow it."


def invited(owner: str) -> str:
    """For whoever opens the invitation, as is `wants_to_share`."""
    return f"{owner} has invited you"


def wants_to_share(owner: str) -> str:
    return f"{owner} wants to share their health data with you. They will be asked to allow it after you join."


# Letting someone in

def waiting_for(owners: list[str]) -> str:
    """For someone who joined and isn't let in yet."""
    return f"Waiting for {listed(owners)}"


def asks_them(owner: str) -> str:
    """For the same."""
    return f"{owner}’s phone is asking them to allow you. You can’t see anything until they do."


def let_in(name: str) -> str:
    return f"Let {name} see your health data?"


def who_it_is(name: str, can_change: bool, used: tuple[str, str] | None, was_stopped: bool) -> list[str]:
    """What the owner should know before they let someone in. `used`: whom the invitation was for and the name typed by whoever used it; None
    for someone the admin added again. `was_stopped`: the owner ended their access before, or didn't allow it."""
    if used:
        meant, typed = used
        why = [f"{name} has joined with the link you sent{'' if meant == name else f' to {meant}'}.", f"They gave their name as “{typed}”."]
        if was_stopped:
            why.append(f"You stopped sharing with {name} before, or didn’t allow it.")
        why.append(f"If you didn’t send a link to {name}, tap “Don’t allow”.")
    else:
        why = [f"You stopped sharing with {name} before. They have been added again, but can’t see anything unless you allow it."]
    return why + ([f"{name} could also change your reminders and medicines."] if can_change else [])


# Stopping and leaving

def stop_sharing(name: str) -> str:
    return f"Stop sharing with {name}"


def stopping(name: str, has_others: bool) -> list[str]:
    """What it does. `has_others`: someone else sees the data too."""
    told = f"{name} and the others are" if has_others else f"{name} is"
    return [f"{name} stops seeing your health data straight away.", f"{told} told it ended, but not that it was you.",
            "Your reminders carry on."]


def stopped(name: str) -> str:
    return f"{name} can’t see your health data any more"


def back_if_allowed(name: str) -> str:
    return f"{name} can only come back if you allow it."


def stop_seeing(reader: Reader) -> str:
    """For a caregiver, as are the two below."""
    return f"Stop seeing {reader.whose} data?"


def leave(reader: Reader) -> str:
    """What opens the page that asks `stop_seeing`."""
    return f"Leave: stop seeing {reader.whose} data"


def leaving(reader: Reader, others: list[str], has_alerts: bool, is_last_to_change: bool) -> list[str]:
    """What it does. `others`: the other caregivers. `has_alerts`: there are alerts about medicines. `is_last_to_change`: no other caregiver
    can change things."""
    return [f"You stop seeing {reader.whose} health data straight away.",
            *([f"You won’t get alerts about {reader.name} any more."] if has_alerts else []),
            f"{listed([reader.name, *others])} {'are' if others else 'is'} told that your access ended.",
            *([f"You’re the only one besides {reader.name} who can change the reminders and medicines. Agree with them who takes over."]
              if is_last_to_change else [])]
