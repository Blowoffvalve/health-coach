"""What is said about blood pressure (#155, #157), for the web pages and the apps (ADR 0022): plain text, never HTML. Nothing here says what a
reading means but what is said of a very high one, which says what to do. What only belongs to a page, such as its buttons, is in
`coach/blood_pressure_pages.py`; what caregivers are told in an alert is in `coach/alerts.py`, with the other alerts."""
from collections.abc import Iterable
from datetime import date, datetime
from typing import TYPE_CHECKING

from coach.changes import clock, listed
from coach.medicines import DAYS, day_name
from coach.reader import Reader

if TYPE_CHECKING:  # they take their reasons from here
    from coach.blood_pressure import AboveTarget, Day, Reading, Target
    from coach.measuring import Watch

UPPER, LOWER = "Systolic (the upper number)", "Diastolic (the lower number)"
WHICH_IS_WHICH = "Systolic is the upper number, diastolic the lower number."
TURNED_OFF = "Blood pressure is turned off"


def _capital(text: str) -> str:
    """Only the first letter: names keep theirs."""
    return text[0].upper() + text[1:]


def _you(reader: Reader) -> str:
    return "you" if reader.is_owner else reader.name


def _day_month(day: date) -> str:
    return f"{day.day} {day:%B}"


def whose(reader: Reader) -> str:
    """What the chart and the list are called."""
    return "My blood pressure" if reader.is_owner else f"{reader.whose} blood pressure"


# The chart ---------------------------------------------------------------------------------

GUIDELINE_FROM = "American Heart Association and American College of Cardiology, 2025"


def number(value: float) -> str:
    """One of a day's two averages, as the chart has it."""
    return f"{value:.0f}"


def _over(day: "Day") -> str:
    return f"{number(day.systolic)} over {number(day.diastolic)}"


def days_above(above: "AboveTarget") -> str:
    """The heading over a chart with a target."""
    return f"{'Above' if above.days else 'Not above'} the target on {above.days or 'any'} of {above.measured} day{'' if above.measured == 1 else 's'}"


def none_lately(days: int) -> str:
    return f"No readings in the last {days} days."


def chart_shows(days: int, target: "Target | None") -> str:
    """What is drawn, under the chart."""
    return (f"The last {days} days, each day’s average. Circles: systolic, the upper number. Squares: diastolic, the lower number. "
            + (f"Dashed lines: the target, {target.said}." if target else "Nobody has set a target yet."))


def chart_said(days: Iterable["Day"]) -> str:
    """The chart for a screen reader: the days with a reading."""
    return ", ".join(f"{d.day:%A} {_over(d)}" for d in days if d.systolic is not None)


def guideline(reader: Reader, numbers: tuple[int, int]) -> str:
    return (f"Below {numbers[0]}/{numbers[1]} for most adults with high blood pressure. Ask {reader.whose} doctor what’s right for"
            f" {'you' if reader.is_owner else 'them'}.")


def readings_has(may_change: bool) -> str:
    """What is behind the line that opens the list."""
    return "See them all" + (", type one in, or set reminders" if may_change else "")


# On the overview ---------------------------------------------------------------------------

NONE_YET = "No readings yet"


def latest(newest: "Reading", when: str, target: "Target | None") -> str:
    """The newest one, while there is none lately to draw a chart of. `when`: as `changes.when`."""
    compared = "" if target is None else f" {'Above' if target.is_passed_by(newest.systolic, newest.diastolic) else 'Not above'} the target"
    return f"{newest.said}. {when}." + compared


def small_chart_shows(newest: date, today: date, target: "Target | None") -> str:
    """Under the newest reading, over the small chart. `newest`: its day."""
    return _capital(day_name(newest, today, on=True)) + (f". Dashed line: the target, {target.said}" if target else "")


def small_chart_said(days: Iterable["Day"], target: "Target | None") -> str:
    """The small chart for a screen reader: every day."""
    return (f"The target is {target.said}. " if target else "") + "; ".join(
        f"{d.day:%A} {'no reading' if d.systolic is None else _over(d)}" for d in days)


def worth_mentioning(above: "AboveTarget", days: int) -> str:
    """Why it is worth mentioning to the doctor. `days`: how many the chart has."""
    if above.measured == days:
        return f"Blood pressure was above the target on {above.days} of the last {days} days."
    return f"In the last {days} days, blood pressure was above the target on {above.days} of the {above.measured} days it was measured."


# The target --------------------------------------------------------------------------------

FROM_GUIDELINE = "Filled in from the guideline."


def which_target(reader: Reader) -> str:
    return f"What should {reader.whose} target be?"


def what_target_does(days: int) -> str:
    """`days`: on how many it has to be measured."""
    return (f"If blood pressure is measured on at least {days} days in a week, and is above the target on most of them, we’ll say it’s worth"
            " mentioning to the doctor. In 139/85, 139 is systolic and 85 is diastolic.")


def doctors_target(reader: Reader) -> str:
    return f"If {reader.whose} doctor gave a different target, use that one."


# The readings ------------------------------------------------------------------------------

NONE = "No readings yet."
COPY_BOTH = "Copy both numbers from the cuff’s screen."
REMOVED = "This reading has been removed"
REMOVING = "It’s taken out of the chart too."


def typed_in_by(name: str | None) -> str:
    """How a reading came, as `said_by` and `changes.from_app`. `name`: what the reader calls whoever typed it in; None if they did."""
    return f"Typed in by {name or 'you'}"


def said_by(reader: Reader) -> str:
    """Only the owner can say one."""
    return "You said it" if reader.is_owner else f"{reader.name} said it"


def in_list(when: str, how: str) -> str:
    """The line under its numbers. `when`: as `changes.when`."""
    return f"{when}. {how}"


def one(reading: "Reading", when: str, how: str) -> str:
    """A reading by itself."""
    return f"{reading.said}. {when}. {how}."


def upper(systolic: int) -> str:
    return f"{UPPER}: {systolic}"


def lower(diastolic: int) -> str:
    return f"{LOWER}: {diastolic}"


def whose_time(reader: Reader) -> str:
    """For a caregiver with another time than the owner."""
    return f"This is the time where {reader.name} is"


def heard(systolic: int, diastolic: int) -> str:
    """What the phone says out loud after the owner said a reading."""
    return f"I heard {systolic} over {diastolic}. Is that right?"


# A very high reading -----------------------------------------------------------------------

SYMPTOMS = ("Chest pain or back pain", "Short of breath", "Numbness or weakness", "A change in vision", "Trouble speaking")
CALL_AMBULANCE = "If yes, call an ambulance now."
IF_NONE = "If none of these"
# All of it in one message, for the owner.
WHAT_TO_DO = ("If you have chest or back pain, are short of breath, feel numb or weak, or have trouble seeing or speaking, call an ambulance"
              " now. If not, sit still for at least a minute and measure again. If it’s still this high, call your doctor as soon as you can.")
# The choice to be alerted about one, for a caregiver.
ALERT, ALERT_WAKES = "A very high blood pressure reading", "Don’t wait with very high blood pressure"
ALERT_WAKES_MORE = "Tell me straight away, also in my quiet hours"


def very_high(reading: "Reading") -> str:
    return f"{reading.said} is a very high reading"


def very_high_is(above: tuple[int, int]) -> str:
    """From where on a caregiver is alerted."""
    return f"Above {above[0]}, or above {above[1]} for the lower number"


def any_of_this(reader: Reader) -> str:
    """The question over SYMPTOMS."""
    return f"Is any of this happening to {_you(reader)} now?"


def measure_again(reader: Reader) -> str:
    return f"Sit still for at least a minute, then measure again. If it’s still this high, call {reader.whose} doctor as soon as you can."


def alerted(reader: Reader, told: list[str]) -> str:
    """Who else knows. `told`: the names of those who have been alerted, without whoever reads this."""
    if not told:
        return "Nobody else has been alerted."
    if reader.is_owner:
        return f"{listed(told)} {'has' if len(told) == 1 else 'have'} been alerted."
    return f"The others who see {reader.whose} data and chose this alert have been told."


# Reminders to measure ----------------------------------------------------------------------

OFF = "Off"
HOW_REMINDED = ("It shows on the home screen, then on the lock screen without a sound. If it’s still not done by evening, it makes one sound."
                " It never speaks.")
HOW_OFTEN = "Ask a doctor how often to measure."
# The reminder itself.
MEASURE, MEASURED = "Measure your blood pressure", "Blood pressure measured"
UNLESS_MEASURED = "If a reading arrives before then, we won't."


def remind(reader: Reader) -> str:
    """What the setting does."""
    return f"Remind {'me' if reader.is_owner else reader.name} to measure blood pressure"


def how_to_measure(has_watch: bool) -> str:
    return ("Sit still for 5 minutes, then use your watch. This goes away when the reading arrives." if has_watch else
            "Sit still for 5 minutes, then use your cuff.")


def next_time(at: datetime, now: datetime) -> str:
    """"Next: tomorrow, 9 am". Both on the owner's clock."""
    days = (at.date() - now.date()).days
    return f"Next: { {0: 'today', 1: 'tomorrow'}.get(days) or DAYS[at.weekday()]}, {clock(f'{at:%H:%M}')}"


def put_off_to(back: date, today: date) -> str:
    """Once it was put off to another day."""
    return f"We'll remind you {'tomorrow' if (back - today).days == 1 else f'on {DAYS[back.weekday()]}'}"


def comes_at(back: datetime) -> str:
    return f"At {clock(f'{back:%H:%M}')}"


# The watch and the cuff --------------------------------------------------------------------

NOTHING_TO_DO = "There’s nothing to do here"
# The owner's reminder, and after it is done.
NEEDS_CUFF, SET_UP_AGAIN = "Your watch needs the cuff again", "Your watch is set up again"


def next_by(watch: "Watch") -> str:
    """When it has to be set up again."""
    return f"Next by {_day_month(watch.due)}"


def needs_cuff(reader: Reader, watch: "Watch", today: date) -> str:
    return f"{_capital(reader.whose)} watch needs the cuff" + (f" by {_day_month(watch.due)}" if today <= watch.due else " again")


def set_up_until(reader: Reader, watch: "Watch") -> str:
    return f"{_capital(reader.whose)} watch is set up until {_day_month(watch.due)}"


def reminded_before(days: int) -> str:
    return f"We’ll remind you {days} days before."


def why_cuff(watch: "Watch", today: date) -> str:
    """What happens without it, and when it was last done."""
    stops = "After that the watch stops measuring blood pressure." if today <= watch.due else "The watch may have stopped measuring blood pressure."
    last = (f"It was last done on {_day_month(watch.set_up)}." if watch.said else
            "Nobody has said when it was last done, so it may be needed sooner.")
    return f"{stops} {last}"


def why_cuff_reminder(watch: "Watch", today: date) -> str:
    """The same in the owner's reminder, which has less room."""
    return ("It may have stopped measuring blood pressure." if today > watch.due else
            f"By {_day_month(watch.due)}, or it stops measuring blood pressure." if watch.said else
            f"It stops measuring blood pressure by {_day_month(watch.due)} at the latest.")


def cuff_steps(reader: Reader) -> tuple[str, ...]:
    return (f"Put the cuff on the upper arm, and the watch on {reader.whose} wrist.",
            "Open Samsung Health Monitor on the phone, then Blood pressure, then Recalibrate.", "Measure 3 times, as it tells you.")


def bring_cuff(reader: Reader) -> str:
    """For a caregiver."""
    return f"If {reader.name} doesn’t have a cuff, someone needs to bring one."


# On a copy to print, which is for a doctor -------------------------------------------------

UPPER_PRINTED = "Blood pressure: systolic (the upper number), average by day"
LOWER_PRINTED = "Blood pressure: diastolic (the lower number), average by day"


# Why something is refused ------------------------------------------------------------------

NOT_BOTH = "Type both numbers, in digits only."
UPPER_NOT_LARGER = "The upper number has to be larger than the lower one."
NOT_A_READING = "One of these can’t be a blood pressure. Check them on the cuff’s screen."
NO_DAY_OR_TIME = "Pick the day and the time."
TIME_TO_COME = "That time hasn’t come yet."
NO_TIME = "Pick a time."
NO_DAYS = "Pick at least one day."


def wrong_upper_target(low: int, high: int) -> str:
    return f"The upper number must be from {low} to {high}."


def wrong_lower_target(low: int, high: int) -> str:
    return f"The lower number must be from {low} to {high}."


def too_close(hours: int) -> str:
    """Two times to measure on one day."""
    return f"Leave at least {hours} hours between the two times."
