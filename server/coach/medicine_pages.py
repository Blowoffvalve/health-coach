"""The pages for medicines (#56): the approved wireframes `med-*`. The same pages
for a primary caregiver in a browser and the owner inside the app; other caregivers see the list without the buttons.
What they say about a medicine and its reminders is in `coach/medicine_words.py`.

The app takes a 404 or 5xx for a server it can't use (`FeaturesScreen.kt`), so what these pages explain has other statuses."""
import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from coach import medicine_words as words
from coach import medicines
from coach.consent import AI_PHOTOS
from coach.errors import ApiError
from coach.medication import MINUTES, SHOWN, TIMES_MOST, Medicine, NewTimes
from coach.medicines import LOCK_SCREEN, SOUND, SPOKEN_ALARM
from coach.store import CHANGES, VIEWS
from coach.web import (Page, Place, Stop, Visit, _back, _button, _card, _choice, _group, _decimal_typed, _form_to, _go, _h2, _input, _link, _p,
                       _page, _row, _rows, _small, _submit, _tap_row, _tick, _ticks, _whole_typed, _missing, _select)

# Each line someone checks, and how many times a day the form has room for.
LINES, TIMES = ("Name", "Strength", "How many", "When"), 4
UNIT_NAMES = {**medicines.UNITS, "": "Something else"}


def _on(place: Place) -> None:
    if not place.coach.medication.is_on:
        raise Stop(_page(409, words.SWITCHED_OFF, _back(_up(place)), _p(words.SWITCH_ON),
                         _link(f"{place.path}/features", "Features") if place.may_change else ""))


def _up(place: Place) -> str:
    return "/" if place.in_app else place.path


def _here(place: Place, medicine: int | None = None) -> str:
    return f"{place.path}/medicines" + ("" if medicine is None else f"/{medicine}")


def _find(place: Place, medicine: int, confirmed: bool) -> Medicine:
    _on(place)
    found = place.coach.medication.find(medicine)
    if found is None or found.is_confirmed != confirmed:
        raise Stop(_page(410, words.CHANGED, _p(words.CHANGED_BY_OTHERS), _link(_here(place), "Medicines")))
    return found


def list_page(web, visit: Visit, place: Place) -> Page:
    _on(place)
    there = place.coach.medication.all()
    rows = []
    for m in there:
        if m.is_confirmed:
            rows.append(_row(m.full_name, words.in_list(m), _here(place, m.id)))
        elif place.may_change:
            rows.append(_row(m.full_name or words.NO_NAME, words.NOT_CHECKED, f"{_here(place, m.id)}/check"))
    now = web._coach.clock()
    doses, not_taken = place.coach.medication.settled(now - timedelta(days=7), now)
    return _page(200, words.whose(place.reader), _back(_up(place)), place.whose_times, _rows(*rows) if rows else _p(words.NONE),
                 *([_h2(words.last_week(len(doses) - len(not_taken), len(doses))),
                    *(_p(line) for line in medicines.not_taken_said(not_taken, place.coach.medication.names(), now.astimezone(place.coach.zone).date()))] if doses else []),
                 _small(words.ONLY_REMINDS),
                 *([_link(f"{_here(place)}/photo", "Add from a photo", "") if place.coach.data.consent(AI_PHOTOS) else "",
                    _link(f"{_here(place)}/add", "Type one in")] if place.may_change else []))


# Adding one --------------------------------------------------------------------------------

def photo_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    _on(place)
    if not place.coach.data.consent(AI_PHOTOS):
        return _go(f"{_here(place)}/add")
    return _page(422 if problem else 200, "Photograph the prescription or the pack", _back(_here(place)),
                 _p(problem, "bad") if problem else "", _p(words.PHOTO_HOW),
                 f'<form method="post" action="{_here(place)}/photo" enctype="multipart/form-data"><label class="f">Photo'
                 '<input type="file" name="photo" id="photo" accept="image/jpeg,image/png,image/webp" required></label>'
                 f'{_submit("Read the photo")}</form>', _small(words.PHOTO_GOES),
                 _link(f"{_here(place)}/add", "Type it in instead"))


def read_photo(web, visit: Visit, place: Place) -> Page:
    _on(place)
    if visit.photo is None:
        return photo_page(web, visit, place, words.NO_PHOTO)
    try:
        found = place.coach.read_medicines(*visit.photo, place.person)
    except ApiError as e:
        # One about the server or the owner's choice of AI isn't from `medicine_words`, and has no full stop.
        return photo_page(web, visit, place, f"{e.message.removesuffix('.')}.")
    # Several on one prescription: each is checked by itself, from the list.
    return _go(f"{_here(place, found[0])}/check" if len(found) == 1 else _here(place))


def _shown(place: Place, m: Medicine) -> str:
    """Which values a check page showed, so ticks can't confirm others."""
    return hashlib.sha256(repr((m.lines, place.coach.medication.quiet_times(m))).encode()).hexdigest()[:16]


def _quiet_line(place: Place, m: Medicine, checked: bool) -> list[str]:
    """Whether it may make a sound at the times in the owner's quiet hours. Not one of LINES: it can be turned down."""
    times = place.coach.medication.quiet_times(m)
    return _quiet_question(place, times, checked) if times else []


def _quiet_question(place: Place, times: list[str], checked: bool) -> list[str]:
    return [_p(words.in_quiet_hours(place.reader, times)),
            _ticks("Quiet hours", _tick("quiet_sound", words.make_sound(times), words.WITHOUT_SOUND, checked))]


def check_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m = _find(place, medicine, confirmed=False)
    here = _here(place, medicine)
    ticks = _ticks("Lines to check", *(_tick(f"line{i}", words.line(what, value), words.TICK_LINE,
                                             visit.form.get("shown") == _shown(place, m) and f"line{i}" in visit.form)
                                       for i, (what, value) in enumerate(m.lines)))
    return _page(400 if problem else 200, words.SAME_AS_PACK, _back(_here(place)), place.whose_times, _p(problem, "bad") if problem else "",
                 _p(words.TICK_LINES), _p(words.label_says(m.directions)) if m.directions else "",
                 _form_to(f"{here}/check", ticks, *_quiet_line(place, m, "quiet_sound" in visit.form), _submit("Start reminders"),
                          shown=_shown(place, m)) if not m.missing else
                 _rows(*(_row(words.line(what, value)) for what, value in m.lines)),
                 _p(words.NOT_STARTED if not m.missing else words.FILL_IN_FIRST),
                 _link(f"{here}/edit", "Correct something" if not m.missing else "Fill in what’s missing", "o" if not m.missing else ""),
                 _button(f"{here}/remove", "Don’t add it", "x"))


def check(web, visit: Visit, place: Place, medicine: int) -> Page:
    m = _find(place, medicine, confirmed=False)
    left = sum(f"line{i}" not in visit.form for i in range(len(LINES)))
    if visit.form.get("shown") != _shown(place, m):
        return check_page(web, visit, place, medicine, words.CORRECTED)
    if left:
        return check_page(web, visit, place, medicine, words.lines_to_check(left))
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
    return _page(400 if problem else 200, "Correct the medicine" if m else "Type in the medicine", _back(f"{here}/check" if m else here), place.whose_times,
                 _p(problem, "bad") if problem else "", _p(words.COPY_IT),
                 _p(words.label_says(m.directions)) if m and m.directions else "",
                 _form_to(f"{here}/edit" if m else f"{here}/add", _input("name", "Name", typed.get("name", "")),
                          _input("strength", "Strength, if it has one", typed.get("strength", ""), placeholder="For example, 10 mg"),
                          _input("amount", "How many each time", typed.get("amount", ""), inputmode="decimal", placeholder="For example, 1"),
                          _select("unit", "Counted in", UNIT_NAMES, typed.get("unit", "tablet")),
                          _time_fields(typed), _submit("Save")),
                 _small(words.ONLY_FIXED_TIMES))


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
            raise ApiError(400, words.AMOUNT_NO_NUMBER)
        if medicine is None:
            medicine = here.add(place.person, **typed)
        else:
            here.correct(medicine, **typed)
    except ApiError as e:
        return edit_page(web, visit, place, medicine, e.message)
    return _go(f"{_here(place, medicine)}/check")


# One medicine ------------------------------------------------------------------------------

def one_page(web, visit: Visit, place: Place, medicine: int) -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    now = web._coach.clock().astimezone(ZoneInfo(place.coach.data.time_zone))
    parts = [_p(words.about(m))]
    if place.may_change:
        parts.append(_link(f"{here}/times", "Change the times"))
    if starts := words.starts(m, now):
        parts.insert(1, _p(starts))
    if m.days_left is not None:
        parts.append(_card(_h2(words.left(m)), _p(words.runs_out(m, now))))
    elif not place.may_change:
        parts.append(_p(words.NOT_COUNTED))
    if place.may_change:
        quiet = place.coach.medication.quiet_times(m)
        parts += [_link(f"{here}/bought", "I bought more", ""), _link(f"{here}/count", "Count what’s left"), _rows(
            _tap_row(f"{here}/quiet", "Sound in quiet hours", words.sound_in_quiet_hours(m, quiet), on=int(not m.quiet_sound)) if quiet else "",
            _tap_row(f"{here}/dont-skip", "Don’t skip", words.dont_skip(place.reader, m), on=int(not m.dont_skip)),
            _tap_row(f"{here}/pause", "Paused", words.paused(m), on=int(not m.is_paused)),
            _row("First warning before it runs out", words.first_warning(m), f"{here}/refill")),
            _small(words.TO_CHANGE), _link(f"{here}/remove", "Take it off the list", "x")]
    return _page(200, m.full_name, _back(_here(place), "Medicines"), place.whose_times, *parts)


# Changing the times (#150): the approved wireframes `med-times` and `med-times-ok`. Nothing changes before the second page's button.

def new_times_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    typed = visit.form if visit.form else _as_typed(m)
    return _page(400 if problem else 200, words.when_taken(m), _back(here, m.name), place.whose_times, _p(problem, "bad") if problem else "",
                 _p(words.each_time(m)), _form_to(
                     f"{here}/times", _time_fields(typed, max(TIMES, len(m.schedule.times))),
                     _small(words.ONLY_REMINDS), _p(words.NOTHING_YET), _submit("Next")))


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
            return _page(200, _heading(e), _back(f"{here}/times"), place.whose_times, _p(words.as_now(m)), _link(here, "Leave it as it is"))
        return new_times_page(web, visit, place, medicine, e.message)
    today = web._coach.clock().astimezone(ZoneInfo(place.coach.data.time_zone)).date()
    quiet, lasts = place.coach.medication.quiet_among(new.schedule.times), words.will_last(m, new)
    again = {k: v for k, v in form.items() if k.startswith(("time", "day"))}
    return _page(400 if problem else 200, words.changing(m), _back(f"{here}/times"), place.whose_times, _p(problem, "bad") if problem else "",
                 _rows(_row(words.old_times(m)), _row(words.new_times(new), words.same_amount(m))), _form_to(
                     f"{here}/times/confirm",
                     _group(words.WHICH_FIRST_DAY, *(_choice("first_day", d, words.first_day(d, today), checked=form.get("first_day") == d)
                                                     for d in new.first_days))
                     + _p(words.NONE_BEFORE) if new.first_days else _p(new.said),
                     _p(words.STAYS_PAUSED) if m.is_paused else "",
                     *(_quiet_question(place, quiet, "quiet_sound" in form if "shown" in form else bool(m.quiet_sound)) if quiet else []),
                     _p(lasts) if lasts else "",
                     _small(words.ASK_ABOUT_CHANGE), _submit("Change the times"), shown=_shown_times(place, m, new), **again),
                 _link(here, "Keep the old times"))


def change_times(web, visit: Visit, place: Place, medicine: int) -> Page:
    m, form = _find(place, medicine, confirmed=True), visit.form
    try:
        new = _new_times(place, m, form)
        if form.get("shown") != _shown_times(place, m, new):
            raise ApiError(409, words.CHANGED_SINCE)
        quiet_sound = "quiet_sound" in form if place.coach.medication.quiet_among(new.schedule.times) else None
        place.coach.medication.change_times(medicine, place.person, new, quiet_sound)
    except ApiError as e:
        return check_times_page(web, visit, place, medicine, e.message)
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


def count_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, bought = _find(place, medicine, confirmed=True), visit.path.endswith("/bought")
    question, does = (words.how_many_bought(m), words.buying(m)) if bought else (words.how_many_left(m), words.counting(m))
    label = f"{medicines.units(m.unit).capitalize()} {'bought' if bought else 'left'}"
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
        return count_page(web, visit, place, medicine, e.message)
    return _go(_here(place, medicine))


def recount_page(web, visit: Visit, place: Place, problem: str = "") -> Page:
    """After coach was turned off and on again: every medicine with a count from before."""
    _on(place)
    there = [m for m in place.coach.medication.confirmed() if m.needs_count]
    if not there:
        return _go(_here(place))
    return _page(400 if problem else 200, words.count_again(place.reader), _back(_up(place), "Home" if place.in_app else "Back"),
                 _p(problem, "bad") if problem else "", _p(words.why_count_again(place.reader)),
                 _form_to(f"{_here(place)}/recount", *(_input(f"left{m.id}", words.left_of(m), visit.form.get(f"left{m.id}", ""), inputmode="decimal")
                                                       for m in there), _submit("Save")), _link(_up(place), "I’ll do it later" if place.is_mine else "Later"))


def save_recount(web, visit: Visit, place: Place) -> Page:
    _on(place)
    typed = {m.id: visit.form.get(f"left{m.id}", "").strip() for m in place.coach.medication.confirmed() if m.needs_count}
    amounts = {i: _decimal_typed(text) for i, text in typed.items() if text}
    try:
        if None in amounts.values():
            raise ApiError(400, words.NO_NUMBERS)
        place.coach.medication.recount(amounts, place.person)
    except ApiError as e:
        return recount_page(web, visit, place, e.message)
    return _go(_up(place) if amounts.keys() == typed.keys() else _here(place))


def refill_page(web, visit: Visit, place: Place, medicine: int, problem: str = "") -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    return _page(400 if problem else 200, words.FIRST_WARNING, _back(here),
                 _p(problem, "bad") if problem else "", _p(words.OTHER_WARNINGS), _form_to(
                     f"{here}/refill", _input("days", "Days", str(m.refill_days), inputmode="numeric"), _submit("Save")))


def save_refill(web, visit: Visit, place: Place, medicine: int) -> Page:
    _find(place, medicine, confirmed=True)
    try:
        place.coach.medication.set_refill_days(medicine, _whole_typed(visit.form.get("days", "")) or 0, place.person)
    except ApiError as e:
        return refill_page(web, visit, place, medicine, e.message)
    return _go(_here(place, medicine))


def remove_page(web, visit: Visit, place: Place, medicine: int) -> Page:
    m, here = _find(place, medicine, confirmed=True), _here(place, medicine)
    return _page(200, words.removing(m), _back(here), _p(words.REMINDING_STOPS), _p(words.ONLY_REMINDERS_STOP),
                 _button(f"{here}/remove", "Take it off the list", "xx"), _link(here, "Keep it"))


def remove(web, visit: Visit, place: Place, medicine: int) -> Page:
    _on(place)
    place.coach.medication.remove(medicine, place.person)
    return _go(_here(place))


# How reminders reach the owner ------------------------------------------------------------

def _after(field: str) -> dict[str, str]:
    return {str(n): words.wait(n) for n in MINUTES[field]}


def _says_only(place: Place) -> str:
    """For an owner who chose text only, whatever is chosen here."""
    return "" if place.coach.speaks else _p(words.text_only(place.reader))


def reminders_page(web, visit: Visit, place: Place) -> Page:
    _on(place)
    now = place.coach.medication.reminders()
    choices = lambda field, options: [_choice(field, value, text, small, now[field] == value) for value, text, small in options]
    return _page(200, words.whose_reminders(place.reader), _back(_up(place)), _form_to(
        _reminders(place), _group(words.THE_PHONE_CAN, *choices("highest", words.how_far(place.reader))), _says_only(place),
        _group(words.NAMES_SHOWN, *choices("show_name", words.SHOW_NAME)),
        _group(words.WHEN_IT_SPEAKS, *choices("full_screen", words.FULL_SCREEN)), _submit("Save")),
                 _link(f"{_reminders(place)}/times", "When the phone makes a sound"))


def _reminders(place: Place) -> str:
    return f"{place.path}/reminders"


def save_reminders(web, visit: Visit, place: Place) -> Page:
    _on(place)
    # A page from before the full screen was a choice doesn't have it: that stays as it is.
    shown = {field: visit.form[field] for field in SHOWN if field in visit.form}
    if "show_name" not in shown or not set(shown.values()) <= {"0", "1"}:
        raise _missing()
    _try(lambda: place.change("medicine_reminders", {"highest": visit.form.get("highest"), **{k: v == "1" for k, v in shown.items()}}))
    return _go(_up(place))


# The wait before a dose counts as missed, by how far reminders go: the field that holds it.
WAITS = {LOCK_SCREEN: "wait_quiet", SOUND: "wait_sound", SPOKEN_ALARM: "wait_spoken"}


def times_page(web, visit: Visit, place: Place) -> Page:
    """The times of the ladder. Of the three waits only the one that counts now is asked."""
    _on(place)
    now = place.coach.medication.reminders()
    ladder = place.coach.medication.ladder()
    field = WAITS[ladder.highest]
    pick = lambda name, label, options, chosen: _select(name, label, options, str(chosen))
    sounds = [_p(words.looks_rarely(place.reader)),
              pick("sound_after", words.SOUND_AFTER, _after("sound_after"), now["sound_after"]),
              pick("speak_after", words.SPEAK_AFTER, {"0": words.NEVER, **_after("speak_after")},
                   now["speak_after"] if now["highest"] == SPOKEN_ALARM else 0), _says_only(place),
              ] if ladder.highest != LOCK_SCREEN else [_p(words.NO_SOUND)]
    return _page(200, words.when_sound(place.reader), _back(_reminders(place)), _form_to(
                     f"{_reminders(place)}/times", *sounds,
                     pick(field, words.when_not_answered(ladder.highest), _after(field), now[field]),
                     _p(words.not_answered_after(ladder.missed_after)), _submit("Save")),
                 _small(words.OWN_RULE))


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


def _heading(reason: ApiError) -> str:
    """Why something is refused, as the heading of a page of its own: without the full stop."""
    return reason.message.removesuffix(".")


def _try(change) -> None:
    """Does it, or stops with the page that says why not."""
    try:
        change()
    except ApiError as e:
        raise Stop(_page(e.status, _heading(e), _p("Go back and try again.")))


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
)
