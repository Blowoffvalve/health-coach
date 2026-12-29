"""What an owner is asked before anything about them is stored, and the privacy notice (#71).

Each question is one kind of use, with its own text and version: `consent` in the database keeps which version an owner
answered. Changing a word means a new version (`tests/test_consent.py` holds every version's fingerprint), but doesn't ask
anyone again: only a new kind of use does, by being a new Question, and it is off until the owner says yes.

The questions name no company, place or admin. The notice does: keep `notice` true to where the server runs and which
services it calls."""
from dataclasses import dataclass

CLOUD_AND_CIRCLE, AI_PHOTOS, AI_SPEECH = "cloud_and_circle", "ai_photos", "ai_speech"


@dataclass(frozen=True)
class Screen:
    title: str
    text: tuple[str, ...]
    if_no: str | None = None  # what a "no" means
    lists_people: bool = False  # the app lists who can see the data after the title


@dataclass(frozen=True)
class Question:
    about: str
    version: str
    name: str  # in the owner's list of choices
    screens: tuple[Screen, ...]
    is_required: bool = False


QUESTIONS = (
    Question(CLOUD_AND_CIRCLE, "4", "Your data is kept in the cloud, and the people you share with can see it", (
        Screen("Where your health data is kept", (
            "This app sends your steps, sleep, heart rate, blood glucose, weight, blood pressure, blood oxygen (SpO2), health conditions, meals,"
            " medicines and pictures of lab reports to the cloud, where it’s kept.",
            "It also works out when you’re first up each day, from your phone, your steps and your sleep. The people you share"
            " with can see that, so they can check on you if you’re up much later than usual.")),
        Screen("Who can see your health data", (
            "Nobody else is added without you being told. You can stop sharing with anyone, at any time.",), lists_people=True),
    ), is_required=True),
    Question(AI_PHOTOS, "1", "Reading my photos, writing my messages", (
        Screen("Can the app use AI to read your photos?", (
            "It works out what’s in a meal from a photo or your words, or reads the label on a medicine pack. It also uses AI"
            " to write your messages from your data. The AI doesn’t keep any of it.",),
            if_no="you type in your meals’ calories and your medicines, and messages use fixed wording. Reminders still work."),
    )),
    Question(AI_SPEECH, "1", "Writing down what I say", (
        Screen("Can the app use AI to write down what you say?", (
            "Then you can talk to the app instead of typing. The AI doesn’t keep the recording.",),
            if_no="you tap or type instead. Reminders can still speak to you."),
    )),
)
VERSIONS = {q.about: q.version for q in QUESTIONS}
REQUIRED = frozenset(q.about for q in QUESTIONS if q.is_required)


@dataclass(frozen=True)
class Part:
    heading: str
    text: tuple[str, ...]
    points: tuple[str, ...] = ()


# Where a server can be (COACH_PLACE), as the notice says it. The NAS and the public server run the same code.
HOME = "home"
PLACES = {
    HOME: "On the admin’s own computer.",
    "germany": "On a server in Germany that the admin rents from a company called Hetzner.",
}


def notice(place: str) -> tuple[Part, ...]:
    """The privacy notice of the server at `place`, shown in the app and at /privacy. ValueError for an unknown place: the
    notice would be wrong."""
    if place not in PLACES:
        raise ValueError(f"COACH_PLACE must be one of {', '.join(PLACES)}, not {place!r}")
    return tuple(Part(p.heading, tuple(t.replace("{place}", PLACES[place]) for t in p.text), p.points) for p in _NOTICE)


# What it says is true now: change it when a service does.
_NOTICE = (
    Part("What is kept", (
        "Steps, exercise, calories burned, sleep, heart rate, blood glucose, weight, height, birth year, sex, blood pressure,"
        " blood oxygen (SpO2), health conditions, medicines, meals and your answers to reminders. Also when you’re first up each day, worked out from your phone,"
        " steps and sleep. The server doesn’t keep photos of your meals or medicines. It does keep the pictures of lab"
        " reports that you or someone you share with adds. They aren’t sent to AI.",
        "Also your phone’s make, model and Android version, the app’s version and how its last update went, and whether the phone’s settings"
        " let the app work.")),
    Part("Where", (
        "{place} The admin is the person who set the app up for you. They run it, could open the files, and"
        " can see who stopped sharing with whom. They can also see what is kept about your phone, when it last sent something, and when each"
        " kind of reading last arrived, but the app doesn’t show them the readings.",)),
    Part("Who sees it", ("Only the people you share with.",)),
    Part("What leaves it", (), (
        "If you said yes, photos, recordings, summaries and the names of your medicines go to AI companies that don’t keep them."
        " Today: OpenRouter for photos, for summaries, and to write what the phone says when a medicine is due (it gets the medicine’s"
        " name, how many and the time of day, not who you are). OpenAI for recordings.",
        "Alerts to the people you share with go through Google or Apple. They say only that there is an alert.")),
    Part("When this changes", ("These companies and places can change. This page always shows the current ones.",)),
    Part("If you turn off coach", (
        "Your data is deleted after 30 days. Backup copies are gone about 7 days after that. Stopping sharing with one person"
        " deletes nothing.",)),
)
