"""What is said about lab reports (#60), for the web pages and the apps (ADR 0022): plain text, never HTML. Nothing here says what is on a
picture, because nothing reads it. What only belongs to a page, such as its buttons, is in `coach/lab_pages.py`."""
from datetime import date

from coach.changes import counted, day_said
from coach.reader import Reader

NONE = "None yet."
PICTURES_ONLY = "The app keeps the pictures and doesn’t read them. Ask a doctor what the results mean."
# The same on a copy to print, which is for a doctor.
PICTURES_ONLY_PRINTED = "The app keeps them as pictures."
REMOVED = "This lab report has been removed"

# Adding one.
HOW_TO = "Lay the page flat and get all of it in. You can add more pages after this one."
WHICH_DAY = "What day was the test?"

# Why something is refused.
NO_PICTURE = "Choose a picture first: JPEG, PNG or WebP."
NO_DAY = "Pick the day of the test."
DAY_TO_COME = "That day hasn’t come yet."
TOO_LARGE = "That picture is too large."


def too_many_reports(most: int) -> str:
    return f"There can be at most {most} lab reports."


def too_many_pages(most: int) -> str:
    return f"A lab report can have at most {most} pages."


def whose(reader: Reader) -> str:
    """What the list is called."""
    return "My lab reports" if reader.is_owner else f"{reader.whose} lab reports"


def tested(day: date) -> str:
    """A report in the list, by the day of its test."""
    return day_said(day)


def pages(many: int) -> str:
    return counted(many, "page")


def test_on(day: date) -> str:
    """A report by itself."""
    return f"Test on {day_said(day)}"


def latest(day: date | None) -> str:
    """All of them in one line. `day`: the newest test's; None without any."""
    return f"Latest: {day_said(day)}" if day else "None yet"


def removing(reader: Reader, pages: int) -> str:
    """What removing a report of so many pages does."""
    gone = "The picture is" if pages == 1 else f"Its {pages} pictures are"
    others = "The people you share with" if reader.is_owner else f"{reader.name} and the others"
    return f"{gone} deleted. Backup copies are gone about 7 days later. {others} won’t see it any more either."
