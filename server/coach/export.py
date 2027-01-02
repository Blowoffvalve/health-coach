"""A copy of one circle's data, for the owner or a primary caregiver (#76): `summary`, what the page to print shows, and `files`, a
zip of everything as spreadsheet files, with the pictures of lab reports. In neither: messages, who changed which setting, and who
the caregivers are."""
import csv
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from coach import engine, medicines, nudges, pictures, weekly
from coach.feature_words import CONDITIONS
from coach.medication import Medicine
from coach.schema import UNKNOWN_DEVICE, utc_text

# How far back the page to print goes. The files have everything.
PRINTED = timedelta(days=90)
# What a health record's `value` is.
MEASURED = {"steps": "steps", "heart_rate": "beats a minute, average", "resting_heart_rate": "beats a minute", "hrv": "ms (RMSSD)",
            "sleep": "minutes from start to end", "exercise": "minutes", "calories_burned": "kcal", "blood_glucose": "mg/dL",
            "blood_pressure": "systolic (the upper number), mmHg", "weight": "kg", "spo2": "% oxygen in the blood"}
# What a day left out was about (`explained_day`).
EXPLAINED = {nudges.STEPS: "steps", nudges.HEART: "resting heart rate", nudges.SLEEP: "sleep", nudges.WEIGHT: "weight"}
# The circle's tables that aren't in the files, and why. One that is in neither this nor `_sheets` fails a test.
LEFT_OUT = {
    "notification": "messages", "to_do": "messages", "alert": "who the caregivers are", "membership": "who the caregivers are",
    "settings_change": "who changed which setting", "consent": "what the app may do, not health data",
    "circle_module": "what the app shows, not health data", "time_off": "when the app was off; the page to print says it",
    "bug_report": "about the app", "medicine_reminders": "how the app reminds, not health data", "spoken_sentence": "what the app says out loud",
    "measure_reminder": "how the app reminds, not health data", "measure_skipped": "an answer to a reminder, not health data",
    "watch_set_up": "about the watch, not health data", "device_reminder": "about the watch, not health data", "phone_report": "about the phone and its settings, not health data",
    "notifications_off_dismissed": "who the caregivers are",
}
# How far a dose's reminder had got (`dose.step`).
REACHED = {1: "home screen", 2: "lock screen", 3: "sound", 4: "spoken alarm", None: ""}
ANSWERS = {"taken": "taken", "not_taken": "not taken", None: "not answered"}


@dataclass(frozen=True)
class Series:
    """One measurement by day, oldest first."""
    days: tuple[tuple[date, float], ...]

    @property
    def average(self) -> float:
        return sum(v for _, v in self.days) / len(self.days)


@dataclass(frozen=True)
class Summary:
    """The page to print. `glucose_range`: the lowest and highest reading, None without any. `doses`: per medicine, (its name, how many
    were taken, not taken, and not answered). `oxygen`: each day twice, its lowest and its highest. `off`: the times coach was off, whose days are missing from all of it, as dates."""
    since: date
    until: date
    conditions: list[str]
    medicines: list[Medicine]
    doses: list[tuple[str, int, int, int]]
    glucose: Series
    glucose_range: tuple[float, float] | None
    systolic: Series
    diastolic: Series
    resting_heart_rate: Series
    oxygen: Series
    weight: Series
    sleep: Series
    steps: Series
    lab_reports: list[date]
    off: list[tuple[date, date]]


class Export:
    def __init__(self, circle, clock):
        """`circle`: its CircleCoach."""
        self._circle, self._data, self._clock = circle, circle.data, clock

    @property
    def _zone(self) -> ZoneInfo:
        return ZoneInfo(self._data.time_zone)

    # To print ---------------------------------------------------------------------------

    def summary(self) -> Summary:
        zone, now = self._zone, self._clock()
        today = now.astimezone(zone).date()
        first = today - PRINTED
        start = datetime.combine(first, datetime.min.time(), zone)
        since = utc_text(start)
        local = lambda t: datetime.fromisoformat(t).astimezone(zone)
        with self._data.transaction():
            records = lambda kind, columns: self._data.rows("health_record", columns, "type = ? AND start_utc >= ?", (kind, since), "ORDER BY start_utc")
            glucose = engine.one_source([engine.GlucoseReading(local(t), v, source) for t, v, source in records("blood_glucose", "start_utc, value, source")])
            heart = [(local(t).date(), v) for t, v in records("resting_heart_rate", "start_utc, value")]
            oxygen = [(d.day, v) for d in self._circle.overview.oxygen_since(first, zone) for v in (d.low, d.high)]
            weights = [(w.at.astimezone(zone).date(), w.kg) for w in self._circle.weights.between(start)]
            nights = weekly.nights(engine.spans([engine.SleepSession(local(a), local(b)) for a, b in records("sleep", "start_utc, end_utc")]))
            by_source = {}
            for t, v, source in records("steps", "start_utc, value, source"):
                # Two devices count the same steps, so a day is its busiest one's.
                day = by_source.setdefault(local(t).date(), {})
                day[source] = day.get(source, 0) + v
            pressure = self._circle.blood_pressure.readings(start)
            names, counts = self._circle.medication.names(), {}
            for d in self._circle.medication.doses(start):
                counts.setdefault(names[d.medicine], {"taken": 0, "not_taken": 0, None: 0})[d.answer] += 1
            return Summary(
                first, today, [CONDITIONS[c].text for c in self._circle.conditions()], self._circle.medication.confirmed(),
                [(name, n["taken"], n["not_taken"], n[None]) for name, n in sorted(counts.items())],
                _by_day([(r.at.date(), r.mg_dl) for r in glucose]),
                (min(r.mg_dl for r in glucose), max(r.mg_dl for r in glucose)) if glucose else None,
                _by_day([(r.at.astimezone(zone).date(), r.systolic) for r in pressure]), _by_day([(r.at.astimezone(zone).date(), r.diastolic) for r in pressure]),
                _by_day(heart), Series(tuple(oxygen)), _by_day(weights),
                Series(tuple((day, slept / timedelta(hours=1)) for day, slept in sorted(nights.items()) if slept >= weekly.NIGHT)),
                Series(tuple((day, max(n.values())) for day, n in sorted(by_source.items()))),
                [r.tested_on for r in self._circle.labs.all()],
                [(off.astimezone(zone).date(), (on or now).astimezone(zone).date()) for off, on in self._circle.turning_off.said()
                 if (on or now) >= start])

    # Files ------------------------------------------------------------------------------

    def files(self) -> bytes:
        out = io.BytesIO()
        with self._data.transaction(), zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, (heads, rows) in self._sheets().items():
                if rows:
                    z.writestr(f"{name}.csv", _csv(heads, rows))
            for report, page, mime, tested in self._pages():
                picture, _ = self._circle.labs.picture(report, page)
                # A picture doesn't get smaller.
                z.writestr(zipfile.ZipInfo(_page_name(tested, report, page, mime)), picture, zipfile.ZIP_STORED)
        return out.getvalue()

    def _pages(self) -> list[tuple[int, int, str, str]]:
        tested = {r.id: r.tested_on.isoformat() for r in self._circle.labs.all()}
        return [(report, page, mime, tested[report]) for report, page, mime in self._data.rows(
            "lab_picture", "report_id, page, mime", then="ORDER BY report_id, page") if report in tested]

    def _at(self, utc: str | None, offset: int | None = None) -> str:
        """A stored time on the clock where it was, or where the owner is now, as spreadsheets read one."""
        if utc is None:
            return ""
        zone = self._zone if offset is None else timezone(timedelta(seconds=offset))
        return f"{datetime.fromisoformat(utc).astimezone(zone):%Y-%m-%d %H:%M}"

    def _sheets(self) -> dict[str, tuple[tuple[str, ...], list[tuple]]]:
        """Each file's name, its column headings and rows. Times are the owner's own clock."""
        at, rows = self._at, self._data.rows
        names, times = self._circle.medication.names(), {}
        for medicine, time in rows("dose_time", "medicine_id, time", "ends_on IS NULL", then="ORDER BY time"):
            times.setdefault(medicine, []).append(time)
        foods = lambda text: "; ".join(f"{i['name']} ({i['kcal']} kcal)" for i in json.loads(text or "[]"))
        sheets = {
            "conditions": (("Condition", "Entered"), [(CONDITIONS[c].text if c in CONDITIONS else c, at(t)) for c, t in rows(
                "circle_condition", "condition, entered_at", then="ORDER BY entered_at")]),
            "medicines": (("Medicine", "Strength", "How many", "Counted in", "Days", "Times", "What the label says", "Reminders started", "Paused",
                           "Taken off the list", "Left when last counted", "Counted"),
                          [(n, s, a, u, ", ".join(medicines.DAYS[int(d) - 1] for d in days), ", ".join(times.get(i, [])), says, at(c), at(p), at(r), left, at(counted))
                           for i, n, s, a, u, days, says, c, p, r, left, counted in rows(
                               "medicine", "id, name, strength, amount, unit, weekdays, directions, confirmed_at, paused_at, removed_at, count_left,"
                               " counted_at", "confirmed_at IS NOT NULL", then="ORDER BY id")]),
            "doses": (("Medicine", "Due", "How many", "Answer", "Answered", "How far the reminder got"),
                      [(names[m], due.replace("T", " "), a, ANSWERS[answer], at(t), REACHED[step]) for m, due, a, answer, t, step in rows(
                          "dose", "medicine_id, due_local, amount, answer, answered_at, step", then="ORDER BY due_utc")]),
            "weights": (("Measured", "kg", "From"), [(f"{w.at:%Y-%m-%d %H:%M}", w.kg, w.source or "Typed in") for w in self._circle.weights.between()]),
            "blood pressure typed in": (("Measured", "Systolic (the upper number)", "Diastolic (the lower number)", "Said aloud"), [
                (at(t, o), upper, lower, "Yes" if spoken else "No") for t, o, upper, lower, spoken in rows(
                "typed_blood_pressure", "measured_utc, measured_offset, systolic, diastolic, is_spoken", then="ORDER BY measured_utc")]),
            "blood pressure target": (("Systolic (the upper number)", "Diastolic (the lower number)"), rows("blood_pressure_target", "systolic, diastolic")),
            "first up": (("Day", "First up"), [(day, at(t, o)[11:]) for day, t, o in rows("first_up", "local_date, up_utc, up_offset",
                                                                                         then="ORDER BY local_date")]),
            "days left out": (("Day", "Left out of"), [(day, EXPLAINED[about]) for day, about in rows(
                "explained_day", "local_date, about", then="ORDER BY local_date, about")]),
            "meals": (("Eaten", "In your words", "Foods", "kcal", "Corrections", "Taken off"),
                      [(at(t, o), caption, foods(items), kcal, "; ".join(json.loads(notes or "[]")), foods(off)) for t, o, caption, items, kcal, notes, off in rows(
                          "meal", "eaten_utc, eaten_offset, caption, items, total_kcal, notes, not_eaten", "deleted_at IS NULL", then="ORDER BY eaten_utc")]),
            "rises that weren't meals": (("Glucose rose from",), [(at(t),) for (t,) in rows("glucose_rise_dismissed", "start_utc", then="ORDER BY start_utc")]),
            "lab reports": (("Test", "Page", "File"), [(tested, page, _page_name(tested, report, page, mime)) for report, page, mime, tested in self._pages()]),
            "measurements": (("Sex", "Born", "Height in cm"), rows("body_profile", "sex, birth_year, height_cm")),
            "meal times": (("Meal", "From", "Until"), rows("meal_window", "name, start, end", then="ORDER BY start")),
            "sleep times": (("Bedtime", "Wake time", "Bedtime check"), rows("sleep_schedule", "bedtime, wake, wind_down_check")),
            "walk times": (("Time",), rows("walk_time", "time", then="ORDER BY time")),
            "calorie budget": (("kcal under the burn", "Lowest daily target", "Activity factor"), rows("calorie_budget", "deficit, floor, activity_factor")),
            "calorie corrections": (("From", "kcal a day"), rows("burn_correction", "week, correction", then="ORDER BY week")),
        }
        for (kind,) in rows("health_record", "DISTINCT type", then="ORDER BY type"):
            sheets[f"readings/{kind.replace('_', ' ')}"] = (
                ("Start", "End", MEASURED.get(kind, "Value"), "From", "Device", "Details"),
                [(at(a, oa), at(b, ob if ob is not None else oa), v, source, "" if device == UNKNOWN_DEVICE else device, detail) for a, b, oa, ob, v, source, device, detail in rows(
                    "health_record", "start_utc, end_utc, start_offset, end_offset, value, source, device_type, detail", "type = ?", (kind,), "ORDER BY start_utc")])
        return sheets


def _by_day(values: list[tuple[date, float]]) -> Series:
    """Each day's average."""
    days = {}
    for day, value in values:
        days.setdefault(day, []).append(value)
    return Series(tuple((day, sum(v) / len(v)) for day, v in sorted(days.items())))


def _page_name(tested: str, report: int, page: int, mime: str) -> str:
    return f"lab reports/{tested} report {report} page {page}.{pictures.ending(mime)}"


def _csv(heads: tuple[str, ...], rows: list[tuple]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(heads)
    writer.writerows([_cell(v) for v in row] for row in rows)
    # The mark in front tells Excel it is UTF-8.
    return out.getvalue().encode("utf-8-sig")


def _cell(value):
    """What someone typed mustn't run as a formula when a spreadsheet opens it."""
    return f"'{value}" if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
