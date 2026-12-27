"""What is usual for the owner, from their own recent weeks (#57, #73). Pure: the server gathers the days."""
import statistics
from datetime import date, timedelta

# How far back "usual" looks, and how many days or nights it takes to say anything.
LOOKBACK = timedelta(weeks=8)
ENOUGH = 4


def steps(today: date, days: dict[date, int]) -> tuple[int | None, bool]:
    """The usual steps of a whole day like `today`, and whether that is of the same weekday: a church or market day isn't
    like the others. With fewer than ENOUGH of that weekday, of all days; None without enough of those either. `days`: the days
    before `today` with any steps recorded."""
    same = [n for day, n in days.items() if day.weekday() == today.weekday()]
    if len(same) >= ENOUGH:
        return round(statistics.median(same)), True
    return (round(statistics.median(days.values())) if len(days) >= ENOUGH else None), False


def sleep(nights: list[timedelta]) -> timedelta | None:
    """The usual length of a night, None without ENOUGH of them."""
    return statistics.median(nights) if len(nights) >= ENOUGH else None
