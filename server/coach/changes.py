"""The record of settings changes in words, for whoever reads it (#72). It has no values for conditions and measurements,
because the record has none (`server.UNSAID_SETTINGS`)."""
from datetime import date, datetime

MODULE_NAMES = {"glucose": "Glucose", "meals": "Meals and calorie budget", "weigh_in": "Weigh-in", "walk": "Walk reminder",
                "sleep": "Wind-down and morning summary", "medication": "Medicines", "blood_pressure": "Blood pressure"}


def listed(words) -> str:
    """"a", "a and b", "a, b and c"."""
    *first, last = words
    return f"{', '.join(first)} and {last}" if first else last


def clock(hhmm: str) -> str:
    """"22:00" as "10 pm"."""
    hour, minute = map(int, hhmm.split(":"))
    return f"{hour % 12 or 12}{f':{minute:02}' if minute else ''} {'am' if hour < 12 else 'pm'}"


def clock_at(minutes: int) -> str:
    """Minutes after midnight, as "7:05 am"."""
    return clock(f"{minutes // 60:02}:{minutes % 60:02}")


def about_minute(minutes: int) -> str:
    """A usual time, as `clock_at` to 5 minutes."""
    return clock_at((minutes + 2) // 5 * 5 % (24 * 60))


def when(at: datetime, now: datetime) -> str:
    """Both on the owner's clock."""
    days = (now.date() - at.date()).days
    day = {0: "Today", 1: "Yesterday"}.get(days) or f"{at.day} {at:%B}" + ("" if at.year == now.year else f" {at.year}")
    return f"{day}, {clock(f'{at:%H:%M}')}"


def day_said(day: date) -> str:
    """"1 December 2026"."""
    return f"{day.day} {day:%B %Y}"


def counted(n: int, thing: str) -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"


def span(seconds: float) -> str:
    """"5 minutes", "3 hours", "2 days": the largest unit that fits."""
    minutes = int(seconds // 60)
    return (counted(minutes, "minute") if minutes < 60 else counted(minutes // 60, "hour") if minutes < 48 * 60 else
            counted(minutes // (24 * 60), "day"))


def ago(at: datetime, now: datetime) -> str:
    seconds = (now - at).total_seconds()
    return "just now" if seconds < 60 else f"{span(seconds)} ago"


def times_are(name: str) -> str:
    """Under something with the owner's times, for a caregiver."""
    return f"Times are where {name} is."


def hours(n: int) -> str:
    return f"{n} hour{'' if n == 1 else 's'}" if n else "never"


def minutes(n: int) -> str:
    return "straight away" if n == 0 else f"{n} minutes"


# How far medicine reminders go (`medicines.SURFACES`), in words.
HOW_FAR = {"lock_screen": "shown quietly", "sound": "with a sound", "spoken_alarm": "spoken out loud"}

# setting -> what it is called when all of it changed, and each part: (the part alone, the part in a list, how its value reads)
_plain = lambda value: f"{value:,}"
PARTS = {
    "sleep": ("sleep times", {"bedtime": ("bedtime", "Bedtime", clock), "wake": ("wake time", "Wake time", clock),
                              "wind_down_check": ("bedtime check", "Bedtime check", lambda text: f"“{text}”")}),
    "budget": ("calorie budget", {"deficit": (None, "Calories under the burn", _plain), "floor": (None, "Lowest daily target", _plain),
                                  "activity_factor": (None, "Activity factor", _plain)}),
    "medicine_reminders": ("medicine reminders", {
        "highest": (None, "How far they go", HOW_FAR.get), "sound_after": (None, "The sound after it’s due", minutes),
        "speak_after": (None, "Speaking after the sound", minutes), "wait_spoken": (None, "Not answered, after it last spoke", minutes),
        "wait_sound": (None, "Not answered, after the sound", minutes), "wait_quiet": (None, "Not answered, after it’s due", minutes),
        "show_name": (None, "Medicine names on the home and lock screens", lambda on: "shown" if on else "hidden"),
        "full_screen": (None, "When it speaks out loud", lambda on: "fills the screen" if on else "a notification only")}),
    "not_up": ("“not up yet” alert", {"hours": ("“not up yet” alert", "Later than usual", hours)}),
    "blood_pressure_target": ("blood pressure target", {"target": ("blood pressure target", "Target", str)}),
    "measure_reminders": ("reminders to measure blood pressure", {
        "on": (None, "Reminders", lambda on: "on" if on else "off"), "time": (None, "Time", clock), "second": (None, "Second time", clock),
        "days": (None, "Days", str)}),
    "home": ("Home", {"home": ("Home", "Home", str.capitalize)}),
}
LISTS = {
    "meal_windows": ("meal times", lambda w: f"{w['name']} {clock(w['start'])} to {clock(w['end'])}"),
    "walk_times": ("walk times", clock),
}
UNSAID = {"conditions": "conditions", "profile": "measurements"}


# What someone did to a medicine (`Medication._record`), around its name and the value; what follows, if anything.
MEDICINE = {
    "started": "started reminders for {name}", "removed": "took {name} off the list", "paused": "paused {name}",
    "resumed": "started {name} again after a pause", "dont_skip_on": "marked {name} “don’t skip”",
    "quiet_on": "let {name} make a sound in quiet hours", "quiet_off": "stopped {name} making a sound in quiet hours",
    "dont_skip_off": "took “don’t skip” off {name}", "bought": "added {value} bought of {name}",
    "counted": "counted what’s left of {name}: {value}", "refill_days": "set the first warning for {name} to {value} days before it runs out",
}


# What someone left out, or counted again (`Overview.explain` and `count_again`).
DAYS_OF = {"steps": "days from {whose} steps", "resting_heart_rate": "days from {whose} resting heart rate", "sleep": "days from {whose} sleep",
           "weight": "some of {whose} weights"}


NONE = "Nothing yet."


def line(change: dict, whose: str, now: datetime) -> tuple[str, str]:
    """One change as the list has it: what someone did, and under it the values and when. `now`: on the owner's clock."""
    did, values = described(change, whose, now.date())
    return did, f"{values} {when(datetime.fromisoformat(change['time']).astimezone(now.tzinfo), now)}".strip()


def described(change: dict, whose: str, today: date) -> tuple[str, str]:
    """One change (from `CircleCoach.changes`) as (what someone did, the values before and after). `whose`: the owner's,
    as the reader says it: "Mum’s", "your". `today`: the owner's day."""
    setting, old, new = change["setting"], change["old"], change["new"]
    who = "You" if change["by_you"] else change["by"]
    if change["by_owner"] and not change["by_you"]:
        whose = "their"
    if setting == "modules":
        turned = [f"turned {word} {listed([MODULE_NAMES[m] for m in new if new[m] == on])}"
                  for on, word in ((True, "on"), (False, "off")) if on in new.values()]
        were = "It was" if len(new) == 1 else "They were"
        return f"{who} {listed(turned)}", f"{were} {'off' if True in new.values() else 'on'}." if len(turned) == 1 else ""
    if setting == "medicine" and new["did"] == "times":
        return f"{who} changed the times of {new['name']}", f"{new['value']}, was {new['was'].replace('Every', 'every')}."
    if setting == "medicine":
        return f"{who} {MEDICINE[new['did']].format(name=new['name'], value=new['value'])}", ""
    if setting in ("reason", "counted_again"):
        said = lambda day: {0: "today", 1: "yesterday"}.get((today - day).days) or f"{day.day} {day:%B %Y}"
        first, last = (said(date.fromisoformat(new[end])) for end in ("first", "last"))
        days = f"From {first} to {last}." if first != last else f"For {first}."
        which = DAYS_OF[new["about"]].format(whose=whose)
        return f"{who} left out {which}" if setting == "reason" else f"{who} counted {which} again", days
    if setting in UNSAID:
        return f"{who} changed {whose} {UNSAID[setting]}", ""
    if setting in LISTS:
        name, said = LISTS[setting]
        both = lambda values: "not set" if values is None else listed(map(said, values)) if values else "none"
        return f"{who} changed {whose} {name}", f"{both(new)}, was {both(old)}."
    name, parts = PARTS[setting]
    moved = lambda part: ", was ".join("not set" if v is None else parts[part][2](v) for v in (new[part], old[part])) + "."
    alone = parts[next(iter(new))][0] if len(new) == 1 else None
    if alone:
        return f"{who} changed {whose} {alone}", moved(next(iter(new)))
    return f"{who} changed {whose} {name}", " ".join(f"{parts[p][1]} {moved(p)}" for p in parts if p in new)
