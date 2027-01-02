"""What is said about medicines and their reminders (#56), for the web pages and the apps (ADR 0022): plain text, never HTML. Nothing here suggests
a dose, a time or a change. What only belongs to a page, such as its buttons and the names of its fields, is in `coach/medicine_pages.py`; how a
medicine's own parts read ("2 tablets", "about 7 days", "Every day at 8 pm") is in `coach/medicines.py`."""
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from coach import medicines
from coach.changes import clock, counted, listed
from coach.medicines import LOCK_SCREEN, SOUND, SPOKEN_ALARM
from coach.reader import Reader

if TYPE_CHECKING:  # it takes its reasons from here
    from coach.medication import Medicine, NewTimes

SWITCHED_OFF = "Medicines are switched off"
SWITCH_ON = "Turn them on under Features."
CHANGED = "This has changed"
CHANGED_BY_OTHERS = "Someone else changed this medicine, or took it off the list."
ONLY_REMINDS = "The app only reminds you of what was entered. Ask a doctor or pharmacist about any change."
ASK_ABOUT_CHANGE = "Ask a doctor or pharmacist about any change."


def _capital(text: str) -> str:
    """Only the first letter: names keep theirs."""
    return text[0].upper() + text[1:]


def _at(times: list[str]) -> str:
    return listed([clock(t) for t in times])


# The list ----------------------------------------------------------------------------------

LIST_HAS = "What, when, and how many are left"
NONE = "None yet."
NO_NAME = "A medicine without a name"
NOT_CHECKED = "Not checked yet. Reminders haven’t started"


def whose(reader: Reader) -> str:
    """What the list is called."""
    return "My medicines" if reader.is_owner else f"{reader.whose} medicines"


def left(m: "Medicine") -> str:
    """How long it lasts, or why nobody knows."""
    return ("Count what’s left: coach was off for a while" if m.needs_count else
            "Add how many there are to get refill warnings" if m.days_left is None else
            f"{_capital(medicines.lasts(m.days_left))} left")


def in_list(m: "Medicine") -> str:
    """The line under its name."""
    return " · ".join(said for said in (m.when, m.how_many, "Paused" if m.is_paused else left(m)) if said)


def last_week(taken: int, due: int) -> str:
    return f"The last 7 days: {taken} of {due} taken"


# Adding one, and checking it ---------------------------------------------------------------

PHOTO_HOW = "The name, strength and times need to be readable."
PHOTO_GOES = "Reading it takes a few seconds. The photo isn’t kept."
COPY_IT = "Copy it from the pack."
ONLY_FIXED_TIMES = "For a medicine taken only when it’s needed, or every other day, the app can’t remind yet."
SAME_AS_PACK = "Is each line the same as on the pack?"
TICK_LINES = "Tick a line once you’ve checked it. If the app read it from a photo, it can be wrong."
TICK_LINE = "Tick it once you’ve checked it"
NOT_STARTED = "Reminders haven’t started."
FILL_IN_FIRST = "Fill in what’s missing first. Reminders haven’t started."
# Under the choice to make a sound.
WITHOUT_SOUND = "Leave it empty, and it’s only shown on the screen then"


def line(what: str, value: str) -> str:
    """One of `Medicine.lines`."""
    return f"{what}: {value or 'not filled in'}"


def label_says(directions: str) -> str:
    return f"The label says: “{directions}”"


def lines_to_check(many: int) -> str:
    return f"{counted(many, 'line')} left to check."


def in_quiet_hours(reader: Reader, times: list[str]) -> str:
    return f"{_capital(_at(times))} is in {reader.whose} quiet hours."


def make_sound(times: list[str]) -> str:
    return f"Make a sound at {_at(times)}"


# One medicine ------------------------------------------------------------------------------

NOT_COUNTED = "Nobody has said how many there are."
TO_CHANGE = "To change the name, strength or how many, add it again, check every line, and take this one off the list."


def about(m: "Medicine") -> str:
    return ". ".join(said for said in (m.how_many, m.when) if said) + "."


def starts(m: "Medicine", now: datetime) -> str:
    """That its times haven't started, and what today has until then; "" once one has. `now`: on the owner's clock."""
    begins = dict(m.schedule.starts)
    if min(begins.get(t, "") for t in m.schedule.times) <= f"{now:%Y-%m-%d}":
        return ""
    first = medicines.Schedule(m.schedule.times, m.schedule.weekdays, m.schedule.starts).next(now)
    still = [t for at in m.schedule.between(now, now.replace(hour=23, minute=59)) if (t := f"{at:%H:%M}") in dict(m.schedule.ends)]
    return (f"Today it’s still at {_at(still)}. " if still else "") + f"These times start {medicines.day_said(f'{first:%Y-%m-%d}', now.date())}."


def runs_out(m: "Medicine", now: datetime) -> str:
    """For one with a count. `now`: on the owner's clock."""
    ends = now + timedelta(days=m.days_left)
    return f"{medicines.how_many(m.left, m.unit)} left, if none were missed. " + (
        "The count has stopped while it’s paused." if m.is_paused else f"Runs out around {ends:%A} {ends.day} {ends:%B}.")


def sound_in_quiet_hours(m: "Medicine", times: list[str]) -> str:
    """`times`: those in the quiet hours."""
    return f"Yes, at {_at(times)}" if m.quiet_sound else f"No: at {_at(times)} it’s only shown on the screen"


def dont_skip(reader: Reader, m: "Medicine") -> str:
    told = "the people you share with are" if reader.is_owner else "you’re"
    return f"On: {told} told after 1 isn’t answered" if m.dont_skip else f"Off: {told} told after 2 reminders in a row aren’t answered"


def paused(m: "Medicine") -> str:
    return "Yes: no reminders, and the count has stopped" if m.is_paused else "No"


def first_warning(m: "Medicine") -> str:
    """How long before it runs out."""
    return counted(m.refill_days, "day")


# New times ---------------------------------------------------------------------------------

NOTHING_YET = "Nothing changes yet. Next, you check the new times."
WHICH_FIRST_DAY = "When is the first dose on the new days?"
NONE_BEFORE = "There are no reminders for it before then."
STAYS_PAUSED = "It’s paused, so there are no reminders until it’s started again."


def when_taken(m: "Medicine") -> str:
    return f"When is {m.full_name} taken?"


def each_time(m: "Medicine") -> str:
    return f"{m.how_many} each time."


def as_now(m: "Medicine") -> str:
    """When it is taken now, by itself."""
    return f"{m.when}."


def changing(m: "Medicine") -> str:
    return f"Change the times of {m.full_name}?"


def old_times(m: "Medicine") -> str:
    return f"Now: {m.when}"


def new_times(new: "NewTimes") -> str:
    return f"New: {new.schedule.text}"


def same_amount(m: "Medicine") -> str:
    return f"{m.how_many} each time, as before"


def first_day(day: str, today: date) -> str:
    """One of the days to choose from: "Tomorrow", "Monday 4 January"."""
    return _capital(medicines.day_said(day, today).removeprefix("on "))


def will_last(m: "Medicine", new: "NewTimes") -> str:
    """How much longer or shorter what is left lasts; "" if that stays the same, or nobody knows."""
    if new.days_left is None or m.needs_count or (now := medicines.lasts(new.days_left)) == (was := medicines.lasts(m.days_left)):
        return ""
    return f"What’s left will last {now}, not {was}."


def new_times_start(first: date, times: list[str], today: date, stays: list[str], had: int, all_taken: bool) -> str:
    """When new times start, and what that means for today. `first` and `times`: their first day, and its doses; `stays`: the old times still to
    come today; `had`: how many doses today had, and whether all of them were taken."""
    start = f"he new times start {medicines.day_said(f'{first}', today)}, at {_at(times)}."
    if stays:
        return f"Today’s dose stays at {_at(stays)}. T{start}"
    if had and first > today:
        doses, was, been = ("doses", "were", "have been") if had > 1 else ("dose", "was", "has been")
        return f"Today’s {doses} {f'{was} taken' if all_taken else been}, so t{start}"
    return f"T{start}"


# Counting and buying, and running out ------------------------------------------------------

FIRST_WARNING = "How many days before it runs out should the first warning come?"
OTHER_WARNINGS = "There’s another at 3 days, and at 1 day."
# The owner's to-do when one runs out: with the first warning, and with the later ones.
COUNT_AND_BUY = "Count what’s left, in case the number is off, and buy more in time."
BUY_MORE = "Time to buy more. If you have more left than that, count it."


def _much(m: "Medicine") -> str:
    return "many" if medicines.UNITS[m.unit] else "much"


def how_many_bought(m: "Medicine") -> str:
    return f"How {_much(m)} {medicines.units(m.unit)} did you buy?"


def buying(m: "Medicine") -> str:
    """What saying so does."""
    return ("Only the new ones. They’re added to what was left." if m.left is not None else
            "Nobody has counted what was there before, so count everything afterwards.")


def how_many_left(m: "Medicine") -> str:
    return f"How {_much(m)} {medicines.units(m.unit)} {'are' if medicines.UNITS[m.unit] else 'is'} left?"


def counting(m: "Medicine") -> str:
    """What it does."""
    return ("Count everything there is. This replaces the old count." if m.left is not None else
            f"Count everything there is, and you’ll be warned {first_warning(m)} before it runs out.")


def count_again(reader: Reader) -> str:
    """After coach was off: the question about all of them."""
    return "How many do you have left?" if reader.is_owner else "How many are left?"


def why_count_again(reader: Reader) -> str:
    return (f"Coach doesn’t know what {'you' if reader.is_owner else reader.name} took while it was off. Count what’s there now, so it can"
            " warn before they run out.")


def left_of(m: "Medicine") -> str:
    """What to count of one of them."""
    return f"{m.full_name}, {medicines.units(m.unit) if medicines.UNITS[m.unit] else 'how much is'} left"


def _running_out(m: "Medicine") -> str:
    return "may have run out" if m.left < m.amount else f"runs out in {medicines.lasts(m.days_left)}"


def runs_out_to_do(m: "Medicine") -> str:
    """The title of the owner's to-do."""
    return f"{m.name} {_running_out(m)}"


def runs_out_told(reader: Reader, m: "Medicine") -> str:
    """What a caregiver is told on their page."""
    return f"{'Your' if reader.is_owner else reader.whose} {m.full_name} {_running_out(m)}."


# Taking it off the list --------------------------------------------------------------------

REMINDING_STOPS = "The app stops reminding about it. What was answered is kept."
ONLY_REMINDERS_STOP = "This only changes the reminders. Ask a doctor before stopping a medicine."


def removing(m: "Medicine") -> str:
    return f"Take {m.full_name} off the list?"


# How reminders reach the owner -------------------------------------------------------------

THE_PHONE_CAN = "For medicines, the phone can"
NAMES_SHOWN = "Medicine names on the home and lock screens"
WHEN_IT_SPEAKS = "When it speaks out loud, the phone"
# Each choice, as (value, what it does, more about it).
SHOW_NAME = ((1, "Show the name", "“8 pm: Amlodipine”"), (0, "Hide the name", "“1 thing to do”"))
FULL_SCREEN = ((1, "Lights up and fills the screen", "With a big “Taken” button, also when it’s locked"), (0, "Shows a notification only", ""))
SOUND_AFTER = "How long after it’s due?"
SPEAK_AFTER = "How long after the sound should it speak out loud?"
NEVER = "Never"
NO_SOUND = "Reminders are only shown on the screen for now, without a sound."
OWN_RULE = "A medicine in quiet hours can have its own rule: see its page."
ONLY_MEDICINES_SPEAK = "For now, only medicine reminders speak, if you haven’t answered them."
# In the owner's preferences.
QUIET_HOURS = ("A medicine due in them makes a sound only if whoever added it said it may, or if it was added before anyone was asked. You can change"
               " that on the medicine’s page. Your other reminders don’t follow them: they come as before.")
NOW_QUIET = "These medicines won’t make a sound"
NOW_QUIET_WHY = "They’re due in your quiet hours, so they’re only shown on the screen then. Tap one to let it make a sound."


def whose_reminders(reader: Reader) -> str:
    return "My reminders" if reader.is_owner else f"{reader.whose} reminders"


def how_they_reach(reader: Reader) -> str:
    return f"How they reach {'you' if reader.is_owner else reader.name}"


def how_far(reader: Reader) -> tuple[tuple[str, str, str], ...]:
    """The choices of `medicines.SURFACES`, as SHOW_NAME."""
    return ((LOCK_SCREEN, "Show it quietly", "On the home screen and lock screen"), (SOUND, "Also make a sound", ""),
            (SPOKEN_ALARM, "Also speak out loud", f"If {'you haven’t' if reader.is_owner else 'nobody has'} answered"))


def text_only(reader: Reader) -> str:
    """For an owner who chose that, whatever is chosen about reminders."""
    return ("You chose text only, so nothing speaks. You can change that under “Text or voice”." if reader.is_owner else
            f"{reader.name} chose text only, so nothing speaks.")


def when_sound(reader: Reader) -> str:
    return f"When should {'my' if reader.is_owner else reader.whose} phone make a sound?"


def looks_rarely(reader: Reader) -> str:
    return f"If {'you don’t' if reader.is_owner else f'{reader.name} doesn’t'} look at the phone often, choose “Straight away”."


def wait(minutes: int) -> str:
    """One of `medication.MINUTES`, to choose."""
    return "Straight away" if minutes == 0 else f"{minutes} minutes"


def when_not_answered(highest: str) -> str:
    """The question. `highest`: how far reminders go, which decides what the wait is counted from."""
    since = {LOCK_SCREEN: "it’s due", SOUND: "the sound", SPOKEN_ALARM: "it last speaks"}[highest]
    return f"How long after {since} does it count as not answered?"


def not_answered_after(minutes: int) -> str:
    return f"Now that is {minutes} minutes after it’s due."


def sound_then(m: "Medicine", times: list[str]) -> str:
    """One due in the owner's quiet hours, in their preferences."""
    return f"{m.full_name}, {_at(times)}: {'makes a sound' if m.quiet_sound else 'no sound, only shown'}"


# On a copy to print, which is for a doctor -------------------------------------------------

NONE_PRINTED = "None entered."
NOT_ANSWERED_PRINTED = "Not answered: nobody tapped the reminder. It may still have been taken."


def when_printed(m: "Medicine") -> str:
    return m.when + (" (paused)" if m.is_paused else "")


# Why something is refused ------------------------------------------------------------------

NO_PHOTO = "Choose a photo first."
UNREADABLE = "The photo couldn’t be read. Try again with more light, or type it in."
GONE = "That medicine isn’t on the list any more."
CHECKED_ALREADY = "This one was checked already. Add it again to change it."
CORRECTED = "Someone corrected this. Check every line again."
LINE_MISSING = "Fill in every line first."
TOO_LONG = "That was too much text."
NOT_TEXT = "Use letters and numbers only."
NO_SUCH_UNIT = "Pick what it is counted in from the list."
NO_SUCH_DAY = "Pick days of the week."
AMOUNT_NO_NUMBER = "Type how many as a number, such as 1 or 2.5."
NO_TIMES = "Give at least one time and one day."
SAME_TIMES = "These are the times it has now."
NOT_A_FIRST_DAY = "Choose the first day from the list."
NO_FIRST_DAY = "Choose the first day. Nothing has changed yet."
CHANGED_SINCE = "This has changed since. Check it again."
NO_NUMBER = "Type a number."
NO_NUMBERS = "Type each as a number, such as 30."
CANT_CHOOSE = "That can’t be chosen."


def too_many(most: int) -> str:
    return f"There can be at most {most} medicines."


def wrong_amount(most: int) -> str:
    return f"How many must be more than 0, at most {most}."


def wrong_times(most: int) -> str:
    return f"Give at most {most} times, such as 08:00."


def wrong_days(most: int) -> str:
    """Of the first warning."""
    return f"Give a number of days from 1 to {most}."
