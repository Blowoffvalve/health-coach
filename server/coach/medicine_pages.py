"""The pages for medicines, and for the alert about missed doses (#56): the approved wireframes `med-*` and `missed`. The same pages
for a primary caregiver in a browser and the owner inside the app; other caregivers see the list without the buttons.

The app takes a 404 or 5xx for a server it can't use (`FeaturesScreen.kt`), so what these pages explain has other statuses."""
import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from coach import medicines
from coach.changes import clock, listed
from coach.alerts import ANSWERS, CANT, CHECK, NOT_TAKEN, TAKEN, since
from coach.consent import AI_PHOTOS
from coach.errors import ApiError
from coach.medication import MINUTES, TIMES_MOST, Medicine, NewTimes
from coach.medicines import LOCK_SCREEN, SOUND, SPOKEN_ALARM
from coach.store import CARES, CHANGES, VIEWS
from coach.web import (Page, Place, Stop, Visit, _back, _button, _card, _choice, _count, _group, _decimal_typed, _form_to, _go, _h2, _input, _link, _p,
                       _page, _row, _rows, _small, _submit, _tap_row, _tick, _ticks, _whole_typed, _missing, _select)

# Each line someone checks, and how many times a day the form has room for.
LINES, TIMES = ("Name", "Strength", "How many", "When"), 4
UNIT_NAMES = {**medicines.UNITS, "": "Something else"}


def _on(place: Place) -> None:
    if not place.coach.medication.is_on:
        raise Stop(_page(409, "Medicines are switched off", _back(_up(place)), _p("Turn them on under Features."),
                         _link(f"{place.path}/features", "Features") if place.may_change else ""))


def _up(place: Place) -> str:
    return "/" if place.in_app else place.path


def _here(place: Place, medicine: int | None = None) -> str:
    return f"{place.path}/medicines" + ("" if medicine is None else f"/{medicine}")


def _find(place: Place, medicine: int, confirmed: bool) -> Medicine:
    _on(place)
    found = place.coach.medication.find(medicine)
    if found is None or found.is_confirmed != confirmed:
        raise Stop(_page(410, "This has changed", _p("Someone else changed this medicine, or took it off the list."),
                         _link(_here(place), "Medicines")))
    return found


def _whose(place: Place) -> str:
    return "My medicines" if place.is_mine else f"{place.whose} medicines"


def _lasts(m: Medicine) -> str:
    return ("Count what’s left: coach was off for a while" if m.needs_count else
            "Add how many there are to get refill warnings" if m.days_left is None else
            f"{medicines.lasts(m.days_left).capitalize()} left")


def list_page(web, visit: Visit, place: Place) -> Page:
    _on(place)
    there = place.coach.medication.all()
    rows = []
    for m in there:
        if m.is_confirmed:
            said = [m.when, m.how_many, "Paused" if m.is_paused else _lasts(m)]
            rows.append(_row(m.full_name, " · ".join(s for s in said if s), _here(place, m.id)))
        elif place.may_change:
            rows.append(_row(m.full_name or "A medicine without a name", "Not checked yet. Reminders haven’t started",
                             f"{_here(place, m.id)}/check"))
    now = web._coach.clock()
    total, not_taken = place.coach.medication.settled(now - timedelta(days=7), now)
    return _page(200, _whose(place), _back(_up(place)), _rows(*rows) if rows else _p("None yet."),
                 *([_h2(f"Last 7 days: {total - len(not_taken)} of {total} taken"),
                    *(_p(line) for line in medicines.not_taken_said(not_taken, place.coach.medication.names()))] if total else []),
                 _small("The app only reminds you of what was entered. Ask a doctor or pharmacist about any change."),
                 *([_link(f"{_here(place)}/photo", "Add from a photo", "") if place.coach.data.consent(AI_PHOTOS) else "",
                    _link(f"{_here(place)}/add", "Type one in")] if place.may_change else []))


# Adding one --------------------------------------------------------------------------------

def photo_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    _on(place)
    if not place.coach.data.consent(AI_PHOTOS):
        return _go(f"{_here(place)}/add")
    return _page(422 if problem else 200, "Photograph the prescription or the pack", _back(_here(place)),
                 _p(problem, "bad") if problem else "", _p("The name, strength and times need to be readable."),
                 f'<form method="post" action="{_here(place)}/photo" enctype="multipart/form-data"><label class="f">Photo'
                 '<input type="file" name="photo" id="photo" accept="image/jpeg,image/png,image/webp" required></label>'
                 f'{_submit("Read the photo")}</form>', _small("Reading it takes a few seconds. The photo isn’t kept."),
                 _link(f"{_here(place)}/add", "Type it in instead"))


def read_photo(web, visit: Visit, place: Place) -> Page:
    _on(place)
    if visit.photo is None:
        return photo_page(web, visit, place, "Choose a photo first.")
    try:
        found = place.coach.read_medicines(*visit.photo, place.person)
    except ApiError as e:
        return photo_page(web, visit, place, f"{e.message}. Try again with more light, or type it in." if e.status == 502 else f"{e.message}.")
    # Several on one prescription: each is checked by itself, from the list.
    return _go(f"{_here(place, found[0])}/check" if len(found) == 1 else _here(place))


def _shown(place: Place, m: Medicine) -> str:
    """Which values a check page showed, so ticks can't confirm others."""
    return hashlib.sha256(repr((m.lines, place.coach.medication.quiet_times(m))).encode()).hexdigest()[:16]


def _quiet_line(place: Place, m: Medicine, checked: bool) -> list[str]:
    """Whether it may make a sound at the times in the owner's quiet hours. Not one of LINES: it can be turned down."""
    times = place.coach.medication.quiet_times(m)
    if not times:
        return []
    at = listed([clock(t) for t in times])
    return [_p(f"{at[0].upper()}{at[1:]} is in {place.whose} quiet hours."),
            _ticks("Quiet hours", _tick("quiet_sound", f"Make a sound at {at}", "Leave it empty, and it’s only shown on the screen then", checked))]


def check_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m = _find(place, medicine, confirmed=False)
    here = _here(place, medicine)
    ticks = _ticks("Lines to check", *(_tick(f"line{i}", f"{what}: {value or 'not filled in'}", "Tick it once you’ve checked it",
                                             visit.form.get("shown") == _shown(place, m) and f"line{i}" in visit.form)
                                       for i, (what, value) in enumerate(m.lines)))
    return _page(400 if problem else 200, "Is each line the same as on the pack?", _back(_here(place)), _p(problem, "bad") if problem else "",
                 _p("Tick a line once you’ve checked it. If the app read it from a photo, it can be wrong."),
                 _p(f"The label says: “{m.directions}”") if m.directions else "",
                 _form_to(f"{here}/check", ticks, *_quiet_line(place, m, "quiet_sound" in visit.form), _submit("Start reminders"),
                          shown=_shown(place, m)) if not m.missing else
                 _rows(*(_row(f"{what}: {value or 'not filled in'}") for what, value in m.lines)),
                 _p("Reminders haven’t started." if not m.missing else "Fill in what’s missing first. Reminders haven’t started."),
                 _link(f"{here}/edit", "Correct something" if not m.missing else "Fill in what’s missing", "o" if not m.missing else ""),
                 _button(f"{here}/remove", "Don’t add it", "x"))


def check(web, visit: Visit, place: Place, medicine: int) -> Page:
    m = _find(place, medicine, confirmed=False)
    left = sum(f"line{i}" not in visit.form for i in range(len(LINES)))
    if visit.form.get("shown") != _shown(place, m):
        return check_page(web, visit, place, medicine, "Someone corrected this. Check every line again.")
    if left:
        return check_page(web, visit, place, medicine, f"{_count(left, 'line')} left to check.")
    quiet_sound = "quiet_sound" in visit.form if place.coach.medication.quiet_times(m) else None
    _try(lambda: place.coach.medication.confirm(medicine, place.person, m.lines, quiet_sound))
    # Next, what makes refill warnings work.
    return _go(f"{_here(place, medicine)}/count")


def edit_page(web, visit: Visit, place: Place, medicine: int | None = None, problem: str = "") -> Page:
    """Typing one in, or correcting a draft. `problem`: what was wrong with the form just sent, shown again as it was typed."""
    _on(place)
    m = _find(place, medicine, confirmed=False) if medicine is not None else None
    typed = visit.form if problem else _as_typed(m)
    here = _here(place, medicine) if m else _here(place)
    return _page(400 if problem else 200, "Correct the medicine" if m else "Type in the medicine", _back(f"{here}/check" if m else here),
                 _p(problem, "bad") if problem else "", _p("Copy it from the pack."),
                 _p(f"The label says: “{m.directions}”") if m and m.directions else "",
                 _form_to(f"{here}/edit" if m else f"{here}/add", _input("name", "Name", typed.get("name", "")),
                          _input("strength", "Strength, if it has one", typed.get("strength", ""), placeholder="For example, 10 mg"),
                          _input("amount", "How many each time", typed.get("amount", ""), inputmode="decimal", placeholder="For example, 1"),
                          _select("unit", "Counted in", UNIT_NAMES, typed.get("unit", "tablet")),
                          _time_fields(typed), _submit("Save")),
                 _small("For a medicine taken only when it’s needed, or every other day, the app can’t remind yet."))


def _time_fields(typed: dict[str, str], room: int = TIMES) -> str:
    """The times and days, in `edit_page` and `new_times_page`."""
    days = _ticks("Days", *(_tick(f"day{i}", day, checked=f"day{i}" in typed) for i, day in enumerate(medicines.DAYS, 1)))
    return "".join(f'<label class="f">{"Time" if i == 1 else f"Time {i}, if there is one"}<input type="time" name="time{i}"'
                   f' value="{_time(typed.get(f"time{i}", ""))}"></label>' for i in range(1, room + 1)) + _h2("On which days") + days


def _typed_times(form: dict[str, str], room: int = TIMES) -> tuple[list[str], str]:
    return [t for i in range(1, room + 1) if (t := form.get(f"time{i}"))], "".join(str(i) for i in range(1, 8) if f"day{i}" in form)


def _time(text: str) -> str:
    """What goes in a time field: only a time can."""
    try:
        return f"{datetime.strptime(text, '%H:%M'):%H:%M}"
    except ValueError:
        return ""


def _as_typed(m: Medicine | None) -> dict[str, str]:
    if m is None:
        return {f"day{i}": "1" for i in range(1, 8)}
    return {"name": m.name, "strength": m.strength, "amount": medicines.number(m.amount) if m.amount else "", "unit": m.unit,
            **{f"time{i}": t for i, t in enumerate(m.schedule.times, 1)}, **{f"day{d}": "1" for d in m.schedule.weekdays}}


def save(web, visit: Visit, place: Place, medicine: int | None = None) -> Page:
    _on(place)
    form, here = visit.form, place.coach.medication
    amount = _decimal_typed(form.get("amount", ""))
    times, weekdays = _typed_times(form)
    typed = {"name": form.get("name", ""), "strength": form.get("strength", ""), "amount": amount, "unit": form.get("unit", ""),
             "times": times, "weekdays": weekdays}
    if medicine is not None:
        there = _find(place, medicine, confirmed=False)
        # A photo can hold more times than the form has room for.
        typed["times"] += there.schedule.times[TIMES:]
        typed["directions"] = there.directions
    try:
        if form.get("amount", "").strip() and amount is None:
            raise ApiError(400, "Type how many as a number, such as 1 or 2.5")
        if medicine is None:
            medicine = here.add(place.person, **typed)
        else:
            here.correct(medicine, **typed)
    except ApiError as e:
        return edit_page(web, visit, place, medicine, f"{e.message}.")
    return _go(f"{_here(place, medicine)}/check")


# One medicine ------------------------------------------------------------------------------

def one_page(web, visit: Visit, place: Place, medicine: int) -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    now = web._coach.clock().astimezone(ZoneInfo(place.coach.data.time_zone))
    parts = [_p(". ".join(p for p in (m.how_many, m.when) if p) + ".")]
    if place.may_change:
        parts.append(_link(f"{here}/times", "Change the times"))
    if min(dict(m.schedule.starts).get(t, "") for t in m.schedule.times) > f"{now:%Y-%m-%d}":
        starts = f"{medicines.Schedule(m.schedule.times, m.schedule.weekdays, m.schedule.starts).next(now):%Y-%m-%d}"
        still = [clock(f"{at:%H:%M}") for at in m.schedule.between(now, now.replace(hour=23, minute=59)) if f"{at:%H:%M}" in dict(m.schedule.ends)]
        parts.insert(1, _p((f"Today it’s still at {listed(still)}. " if still else "") + f"These times start {medicines.day_said(starts, now.date())}."))
    if m.days_left is not None:
        ends = now + timedelta(days=m.days_left)
        parts.append(_card(_h2(_lasts(m)), _p(f"{medicines.how_many(m.left, m.unit)} left, if none were missed. "
                                              + ("The count has stopped while it’s paused." if m.is_paused else
                                                 f"Runs out around {ends:%A} {ends.day} {ends:%B}."))))
    elif not place.may_change:
        parts.append(_p("Nobody has said how many there are."))
    if place.may_change:
        told = "the people you share with are" if place.is_mine else "you’re"
        quiet = listed([clock(t) for t in place.coach.medication.quiet_times(m)] or [""])
        parts += [_link(f"{here}/bought", "I bought more", ""), _link(f"{here}/count", "Count what’s left"), _rows(
            _tap_row(f"{here}/quiet", "Sound in quiet hours", f"Yes, at {quiet}" if m.quiet_sound else f"No: at {quiet} it’s only shown on the screen",
                     on=int(not m.quiet_sound)) if quiet else "",
            _tap_row(f"{here}/dont-skip", "Don’t skip", f"On: {told} told after 1 isn’t answered" if m.dont_skip else
                     f"Off: {told} told after 2 in a row aren’t answered", on=int(not m.dont_skip)),
            _tap_row(f"{here}/pause", "Paused", "Yes: no reminders, and the count has stopped" if m.is_paused else "No", on=int(not m.is_paused)),
            _row("First warning before it runs out", _count(m.refill_days, "day"), f"{here}/refill")),
            _small("To change the name, strength or how many, add it again, check every line, and take this one off the list."),
            _link(f"{here}/remove", "Take it off the list", "x")]
    return _page(200, m.full_name, _back(_here(place), "Medicines"), *parts)


# Changing the times (#150): the approved wireframes `med-times` and `med-times-ok`. Nothing changes before the second page's button.

def new_times_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    typed = visit.form if visit.form else _as_typed(m)
    return _page(400 if problem else 200, f"When is {m.full_name} taken?", _back(here, m.name), _p(problem, "bad") if problem else "",
                 _p(f"{m.how_many} each time."), _form_to(
                     f"{here}/times", _time_fields(typed, max(TIMES, len(m.schedule.times))),
                     _small("The app only reminds you of what was entered. Ask a doctor or pharmacist about any change."),
                     _p("Nothing changes yet. Next, you check the new times."), _submit("Next")))


def _new_times(place: Place, m: Medicine, form: dict[str, str]) -> NewTimes:
    return place.coach.medication.new_times(m, *_typed_times(form, TIMES_MOST), form.get("first_day"))


def _shown_times(place: Place, m: Medicine, new: NewTimes) -> str:
    """What a check page said the change would do, so its button can't do anything else. The first day is chosen on it."""
    quiet = place.coach.medication.quiet_among(new.schedule.times)
    return hashlib.sha256(repr((m.lines, new.schedule.text, new.first_days, new.said, quiet)).encode()).hexdigest()[:16]


def check_times_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, here, form = _find(place, medicine, confirmed=True), _here(place, medicine), visit.form
    try:
        new = _new_times(place, m, {k: v for k, v in form.items() if k != "first_day"})
    except ApiError as e:
        if e.status == 409:
            return _page(200, e.message, _back(f"{here}/times"), _p(f"{m.when}."), _link(here, "Leave it as it is"))
        return new_times_page(web, visit, place, medicine, f"{e.message}.")
    today = web._coach.clock().astimezone(ZoneInfo(place.coach.data.time_zone)).date()
    quiet = listed([clock(t) for t in place.coach.medication.quiet_among(new.schedule.times)] or [""])
    lasts = medicines.lasts(new.days_left) if new.days_left is not None else ""
    day = lambda d: (said := medicines.day_said(d, today).removeprefix("on "))[0].upper() + said[1:]
    again = {k: v for k, v in form.items() if k.startswith(("time", "day"))}
    return _page(400 if problem else 200, f"Change the times of {m.full_name}?", _back(f"{here}/times"), _p(problem, "bad") if problem else "",
                 _rows(_row(f"Now: {m.when}"), _row(f"New: {new.schedule.text}", f"{m.how_many} each time, as before")), _form_to(
                     f"{here}/times/confirm",
                     _group("When is the first dose on the new days?", *(_choice("first_day", d, day(d), checked=form.get("first_day") == d)
                                                                        for d in new.first_days))
                     + _p("There are no reminders for it before then.") if new.first_days else _p(new.said),
                     _p("It’s paused, so there are no reminders until it’s started again.") if m.is_paused else "",
                     _p(f"{quiet[0].upper()}{quiet[1:]} is in {place.whose} quiet hours.") + _ticks("Quiet hours", _tick(
                         "quiet_sound", f"Make a sound at {quiet}", "Leave it empty, and it’s only shown on the screen then",
                         "quiet_sound" in form if "shown" in form else bool(m.quiet_sound))) if quiet else "",
                     _p(f"What’s left will last {lasts}, not {medicines.lasts(m.days_left)}.")
                     if lasts and not m.needs_count and lasts != medicines.lasts(m.days_left) else "",
                     _small("Ask a doctor or pharmacist about any change."), _submit("Change the times"), shown=_shown_times(place, m, new), **again),
                 _link(here, "Keep the old times"))


def change_times(web, visit: Visit, place: Place, medicine: int) -> Page:
    m, form = _find(place, medicine, confirmed=True), visit.form
    try:
        new = _new_times(place, m, form)
        if form.get("shown") != _shown_times(place, m, new):
            raise ApiError(409, "This has changed since. Check it again")
        quiet_sound = "quiet_sound" in form if place.coach.medication.quiet_among(new.schedule.times) else None
        place.coach.medication.change_times(medicine, place.person, new, quiet_sound)
    except ApiError as e:
        return check_times_page(web, visit, place, medicine, f"{e.message}.")
    return _go(_here(place, medicine))


def _switched(visit: Visit) -> bool:
    if visit.form.get("on") not in ("0", "1"):
        raise _missing()
    return visit.form["on"] == "1"


def switch_dont_skip(web, visit: Visit, place: Place, medicine: int) -> Page:
    _find(place, medicine, confirmed=True)
    place.coach.medication.set_dont_skip(medicine, _switched(visit), place.person)
    return _go(_here(place, medicine))


def switch_quiet_sound(web, visit: Visit, place: Place, medicine: int) -> Page:
    _find(place, medicine, confirmed=True)
    place.coach.medication.set_quiet_sound(medicine, _switched(visit), place.person)
    return _go(_here(place, medicine))


def switch_pause(web, visit: Visit, place: Place, medicine: int) -> Page:
    _find(place, medicine, confirmed=True)
    place.coach.medication.set_paused(medicine, _switched(visit), place.person)
    return _go(_here(place, medicine))


def _counting(m: Medicine, bought: bool) -> tuple[str, str, str]:
    """(the question, what it does, the field's label)"""
    much, units = "many" if medicines.UNITS[m.unit] else "much", medicines.units(m.unit)
    if bought:
        return (f"How {much} {units} did you buy?", "Only the new ones. They’re added to what was left." if m.left is not None else
                "Nobody has counted what was there before, so count everything afterwards.", f"{units.capitalize()} bought")
    return (f"How {much} {units} {'are' if much == 'many' else 'is'} left?", "Count everything there is. This replaces the old count."
            if m.left is not None else f"Count everything there is, and you’ll be warned {_count(m.refill_days, 'day')} before it runs out.",
            f"{units.capitalize()} left")


def count_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, bought = _find(place, medicine, confirmed=True), visit.path.endswith("/bought")
    question, does, label = _counting(m, bought)
    here = _here(place, medicine)
    return _page(400 if problem else 200, question, _back(here), _p(problem, "bad") if problem else "", _p(does), _form_to(
        f"{here}/{'bought' if bought else 'count'}", _input("amount", label, visit.form.get("amount", ""), inputmode="decimal",
                                                            placeholder="For example, 60"), _submit("Save")),
                 "" if m.left is not None or bought else _link(here, "Skip for now"))


def save_count(web, visit: Visit, place: Place, medicine: int) -> Page:
    _find(place, medicine, confirmed=True)
    amount = _decimal_typed(visit.form.get("amount", ""))
    save_it = place.coach.medication.bought if visit.path.endswith("/bought") else place.coach.medication.counted
    try:
        save_it(medicine, amount, place.person)
    except ApiError as e:
        return count_page(web, visit, place, medicine, f"{e.message}.")
    return _go(_here(place, medicine))


def recount_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    """After coach was turned off and on again: every medicine with a count from before."""
    _on(place)
    there = [m for m in place.coach.medication.confirmed() if m.needs_count]
    if not there:
        return _go(_here(place))
    known = lambda m: f"{m.full_name}, {medicines.units(m.unit) if medicines.UNITS[m.unit] else 'how much is'} left"
    return _page(400 if problem else 200, "How many do you have left?" if place.is_mine else "How many are left?", _back(_up(place), "Home" if place.in_app else "Back"),
                 _p(problem, "bad") if problem else "",
                 _p(f"Coach doesn’t know what {'you' if place.is_mine else place.name} took while it was off. Count what’s there now, so it can"
                    " warn before they run out."),
                 _form_to(f"{_here(place)}/recount", *(_input(f"left{m.id}", known(m), visit.form.get(f"left{m.id}", ""), inputmode="decimal")
                                                       for m in there), _submit("Save")), _link(_up(place), "I’ll do it later" if place.is_mine else "Later"))


def save_recount(web, visit: Visit, place: Place) -> Page:
    _on(place)
    typed = {m.id: visit.form.get(f"left{m.id}", "").strip() for m in place.coach.medication.confirmed() if m.needs_count}
    amounts = {i: _decimal_typed(text) for i, text in typed.items() if text}
    try:
        if None in amounts.values():
            raise ApiError(400, "Type each as a number, such as 30")
        place.coach.medication.recount(amounts, place.person)
    except ApiError as e:
        return recount_page(web, visit, place, f"{e.message}.")
    return _go(_up(place) if amounts.keys() == typed.keys() else _here(place))


def refill_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    return _page(400 if problem else 200, "How many days before it runs out should the first warning come?", _back(here),
                 _p(problem, "bad") if problem else "", _p("There’s another at 3 days, and at 1 day."), _form_to(
                     f"{here}/refill", _input("days", "Days", str(m.refill_days), inputmode="numeric"), _submit("Save")))


def save_refill(web, visit: Visit, place: Place, medicine: int) -> Page:
    _find(place, medicine, confirmed=True)
    try:
        place.coach.medication.set_refill_days(medicine, _whole_typed(visit.form.get("days", "")) or 0, place.person)
    except ApiError as e:
        return refill_page(web, visit, place, medicine, f"{e.message}.")
    return _go(_here(place, medicine))


def remove_page(web, visit: Visit, place: Place, medicine: int) -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    return _page(200, f"Take {m.full_name} off the list?", _back(here), _p("The app stops reminding about it. What was answered is kept."),
                 _p("This only changes the reminders. Ask a doctor before stopping a medicine."),
                 _button(f"{here}/remove", "Take it off the list", "x"), _link(here, "Keep it"))


def remove(web, visit: Visit, place: Place, medicine: int) -> Page:
    _on(place)
    place.coach.medication.remove(medicine, place.person)
    return _go(_here(place))


# How reminders reach the owner ------------------------------------------------------------

def _after(field: str) -> dict[str, str]:
    return {str(n): "Straight away" if n == 0 else f"{n} minutes" for n in MINUTES[field]}


def _says_only(place: Place) -> str:
    """For an owner who chose text only, whatever is chosen here."""
    if place.coach.speaks:
        return ""
    return _p("You chose text only, so nothing speaks. You can change that under “Text or voice”." if place.is_mine else
              f"{place.name} chose text only, so nothing speaks.")


def reminders_page(web, visit: Visit, place: Place) -> Page:
    _on(place)
    now = place.coach.medication.reminders()
    choice = lambda value, text, small="": _choice("highest", value, text, small, now["highest"] == value)
    return _page(200, "My reminders" if place.is_mine else f"{place.whose} reminders", _back(_up(place)), _form_to(
        f"{_reminders(place)}", _group("For medicines, the phone can", choice(LOCK_SCREEN, "Show it quietly", "On the home screen and lock screen"),
                                       choice(SOUND, "Also make a sound"),
                                       choice(SPOKEN_ALARM, "Also speak out loud", f"If {'you haven’t' if place.is_mine else 'nobody has'} answered")),
        _says_only(place),
        _group("Medicine names on the home and lock screens", _choice("show_name", 1, "Show the name", "“8 pm: Amlodipine”", now["show_name"]),
               _choice("show_name", 0, "Hide the name", "“1 thing to do”", not now["show_name"])), _submit("Save")),
                 _link(f"{_reminders(place)}/times", "When the phone makes a sound"))


def _reminders(place: Place) -> str:
    return f"{place.path}/reminders"


def save_reminders(web, visit: Visit, place: Place) -> Page:
    _on(place)
    if visit.form.get("show_name") not in ("0", "1"):
        raise _missing()
    _try(lambda: place.change("medicine_reminders", {"highest": visit.form.get("highest"), "show_name": visit.form["show_name"] == "1"}))
    return _go(_up(place))


# The wait before a dose counts as missed, by how far reminders go: the field that holds it, and what it is counted from.
WAITS = {LOCK_SCREEN: ("wait_quiet", "it’s due"), SOUND: ("wait_sound", "the sound"), SPOKEN_ALARM: ("wait_spoken", "it last speaks")}


def times_page(web, visit: Visit, place: Place) -> Page:
    """The times of the ladder. Of the three waits only the one that counts now is asked."""
    _on(place)
    now = place.coach.medication.reminders()
    ladder = place.coach.medication.ladder()
    field, since = WAITS[ladder.highest]
    pick = lambda name, label, options, chosen: _select(name, label, options, str(chosen))
    sounds = [_p(f"If {place.name} doesn’t look at the phone often, choose “Straight away”." if not place.is_mine else
                 "If you don’t look at the phone often, choose “Straight away”."),
              pick("sound_after", "How long after it’s due?", _after("sound_after"), now["sound_after"]),
              pick("speak_after", "How long after the sound should it speak out loud?", {"0": "Never", **_after("speak_after")},
                   now["speak_after"] if now["highest"] == SPOKEN_ALARM else 0), _says_only(place),
              ] if ladder.highest != LOCK_SCREEN else [_p("Reminders are only shown on the screen for now, without a sound.")]
    return _page(200, "When should my phone make a sound?" if place.is_mine else f"When should {place.whose} phone make a sound?",
                 _back(_reminders(place)), _form_to(
                     f"{_reminders(place)}/times", *sounds,
                     pick(field, f"How long after {since} does it count as not answered?", _after(field), now[field]),
                     _p(f"Now that is {ladder.missed_after} minutes after it’s due."), _submit("Save")),
                 _small("A medicine in quiet hours can have its own rule: see its page."))


def save_times(web, visit: Visit, place: Place) -> Page:
    _on(place)
    chosen = {}
    for field in MINUTES:
        if field in visit.form:
            chosen[field] = _whole_typed(visit.form[field])
    if chosen.get("speak_after") == 0:
        del chosen["speak_after"]
        chosen["highest"] = SOUND
    elif "speak_after" in chosen:
        chosen["highest"] = SPOKEN_ALARM
    _try(lambda: place.change("medicine_reminders", chosen))
    return _go(_reminders(place))


def _try(change) -> None:
    """Does it, or stops with the page that says why not."""
    try:
        change()
    except ApiError as e:
        raise Stop(_page(e.status, e.message, _p("Go back and try again.")))


# The alert ---------------------------------------------------------------------------------

def alert_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    """What an alert opens. It says who is checking, never who was told and didn't act."""
    alert = place.coach.alerts.shown_to(place.person)
    if alert is None:
        return _page(200, f"Nothing needs you about {place.name}", _back("/", "Your people"))
    here, checking = f"{place.path}/missed", alert["checking"]
    at = since(checking["since"], ZoneInfo(place.coach.data.time_zone)) if checking else ""
    doses = [_p(f"{line}.") for line in alert["doses"]] + [_p("It may have been taken without tapping the button.")] + (
        [_p(alert["silent"])] if alert["silent"] else [])
    say = lambda said, text, kind="": _button(here, text, kind, answer=said, alert=alert["id"], count=alert["count"])
    if checking and not checking["you"]:
        return _page(200, f"{checking['name']} is checking on {place.name}", _back("/", "Your people"),
                     _p(f"Since {at}. You’ll be told how it went."), _p(f"{alert['title']}."), *doses)
    if checking:
        buttons = [_p(f"You’re checking on {place.name}. The others can see that."), say(TAKEN, "They took it"),
                   say(NOT_TAKEN, "They didn’t take it", "o"), say(CANT, "I can’t check after all", "o")]
    else:
        buttons = [_p("Nobody is checking yet."), say(CHECK, f"I’ll check on {place.name}")]
    return _page(409 if problem else 200, alert["title"], _back("/", "Your people"), _p(problem, "bad") if problem else "", *doses, *buttons,
                 _small(f"Times are where {place.name} is."))


def answer_alert(web, visit: Visit, place: Place) -> Page:
    form = visit.form
    if form.get("answer") not in ANSWERS:
        raise _missing()
    try:
        left = place.coach.alerts.answer(_whole_typed(form.get("alert", "")) or 0, place.person, form["answer"],
                                         _whole_typed(form.get("count", "")))
    except ApiError as e:
        # It ended, someone else is checking, or there is more: the page says which.
        return alert_page(web, visit, place, "There’s more to check on now." if e.status == 409 else "")
    return _go(f"{place.path}/missed" if left else "/")


# As `web.PEOPLE_ROUTES`; an `<id>` in it is a medicine's.
MEDICINE_ROUTES = (
    ("GET", "/medicines", VIEWS, list_page),
    ("GET", "/medicines/photo", CHANGES, photo_page),
    ("POST", "/medicines/photo", CHANGES, read_photo),
    ("GET", "/medicines/add", CHANGES, edit_page),
    ("POST", "/medicines/add", CHANGES, save),
    ("GET", "/medicines/recount", CHANGES, recount_page),
    ("POST", "/medicines/recount", CHANGES, save_recount),
    ("GET", "/medicines/<id>/check", CHANGES, check_page),
    ("POST", "/medicines/<id>/check", CHANGES, check),
    ("GET", "/medicines/<id>/edit", CHANGES, edit_page),
    ("POST", "/medicines/<id>/edit", CHANGES, save),
    ("GET", "/medicines/<id>", VIEWS, one_page),
    ("GET", "/medicines/<id>/times", CHANGES, new_times_page),
    ("POST", "/medicines/<id>/times", CHANGES, check_times_page),
    ("POST", "/medicines/<id>/times/confirm", CHANGES, change_times),
    ("POST", "/medicines/<id>/dont-skip", CHANGES, switch_dont_skip),
    ("POST", "/medicines/<id>/quiet", CHANGES, switch_quiet_sound),
    ("GET", "/reminders", CHANGES, reminders_page),
    ("POST", "/reminders", CHANGES, save_reminders),
    ("GET", "/reminders/times", CHANGES, times_page),
    ("POST", "/reminders/times", CHANGES, save_times),
    ("POST", "/medicines/<id>/pause", CHANGES, switch_pause),
    ("GET", "/medicines/<id>/bought", CHANGES, count_page),
    ("POST", "/medicines/<id>/bought", CHANGES, save_count),
    ("GET", "/medicines/<id>/count", CHANGES, count_page),
    ("POST", "/medicines/<id>/count", CHANGES, save_count),
    ("GET", "/medicines/<id>/refill", CHANGES, refill_page),
    ("POST", "/medicines/<id>/refill", CHANGES, save_refill),
    ("GET", "/medicines/<id>/remove", CHANGES, remove_page),
    ("POST", "/medicines/<id>/remove", CHANGES, remove),
    ("GET", "/missed", CARES, alert_page),
    ("POST", "/missed", CARES, answer_alert),
)
