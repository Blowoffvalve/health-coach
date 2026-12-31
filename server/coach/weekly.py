"""The weekly report (ticket 15, #16): this week against the week before, and the budget recalibrated from the real
weight trend. Pure: the server gathers a `Week`, the engine's `weekly_report` rule sends what `facts` and `text` make.

Weeks run Monday to Sunday in the phone's zone; the report goes on WEEKLY_DAY (Monday), after waking, about the seven
days before it.
"""
import statistics
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from coach import glucose as metrics

WEEKLY_DAY = 0  # Monday
WEEK = 7
TITLE = "Your weekly report"
# A night belongs to the morning it ends: the sleep starting from NIGHT_FROM the evening before to NIGHT_UNTIL that
# day (a nap in the afternoon is no part of it). A night with under NIGHT of sleep in it (only a nap, or a piece of a
# night that hasn't landed) doesn't count.
NIGHT_FROM = time(18)
NIGHT_UNTIL = time(12)
NIGHT = timedelta(hours=3)
# Recalibration. The budget's burn comes from Fitbit or the profile, and the meals from photo estimates; the weight
# trend says what really happened. Over the RECAL_LOOKBACK before the report, the burn that explains it is what was
# eaten plus what was lost (KCAL_PER_KG a kg): the correction is that less the estimated burn, kcal/day. It corrects
# the whole loop (burn estimate and meal estimates alike), which is what the target is compared against.
RECAL_LOOKBACK = timedelta(days=28)
KCAL_PER_KG = 7700
# A correction never takes the target below RECAL_FLOOR, whatever the floor setting.
RECAL_FLOOR = 1500
# It needs weigh-ins on at least RECAL_WEIGH_INS days, the first RECAL_WEIGH_INS_SINCE or more before the report (two
# weeks of them: three weekly weigh-ins, as the app asks for, issue #48), and meals logged on at least RECAL_LOGGED_SHARE of the days from that first weigh-in: the days without
# any are left out of what was eaten, as they say nothing about it. Weight swings a kilo or more from day to day with
# water, so the trend is a least-squares line through every weigh-in, and the correction moves at most RECAL_STEP a
# week, to at most RECAL_MAX either way; a change under RECAL_MIN_CHANGE is noise and leaves it.
RECAL_WEIGH_INS = 3
RECAL_WEIGH_INS_SINCE = timedelta(days=14)
RECAL_LOGGED_SHARE = 0.5
RECAL_STEP = 150
RECAL_MAX = 500
RECAL_MIN_CHANGE = 50


@dataclass(frozen=True)
class Day:
    """One day, local to the phone: `eaten` kcal logged (`logged`: any meal at all), the `target` that applied (None
    without a burn), `burn` the day's burn estimate before any recalibration (None without one), `steps` (busiest
    source, None without any)."""
    day: date
    eaten: int
    logged: bool
    target: int | None
    burn: float | None
    steps: int | None


@dataclass(frozen=True)
class Week:
    """What the weekly report is written from. `days`: the RECAL_LOOKBACK days before `today`, oldest first.
    `weights`: (when measured, local to where, kg) in those days. `sleep`: sleep sessions as (start, end), local.
    `glucose`: one source's readings, local, oldest first. `meals`: when the meals were eaten, local. `deficit` and
    `floor` are the budget's settings; `correction` the burn correction in force before this report. `has_watch`: whether something they wear could have
    measured the burn and their sleep, and `has_glucose_sensor` likewise: what they can't have isn't said to be missing."""
    today: date
    days: tuple[Day, ...]
    weights: tuple[tuple[datetime, float], ...] = ()
    sleep: tuple[tuple[datetime, datetime], ...] = ()
    glucose: tuple[metrics.Reading, ...] = ()
    meals: tuple[datetime, ...] = ()
    deficit: int = 500
    floor: int = 1500
    correction: int = 0
    has_watch: bool = False
    has_glucose_sensor: bool = False


def target(burn: float, correction: int, deficit: int, floor: int) -> int:
    """A day's target: `burn` with the `correction`, less the `deficit`; never below `floor`, and a correction never
    takes it below RECAL_FLOOR (or below what it would be without the correction, if that is lower still)."""
    base = round(burn) - deficit
    corrected = base + correction
    if correction < 0:
        corrected = max(corrected, min(base, RECAL_FLOOR))
    return max(floor, corrected)


def facts(week: Week) -> dict:
    """The report's numbers: "this" week and "last" (the week before), each metric None without data, and the
    recalibration."""
    this = (week.today - timedelta(days=WEEK), week.today)
    last = (week.today - timedelta(days=2 * WEEK), this[0])
    return {
        "from": this[0].isoformat(),
        "to": (this[1] - timedelta(days=1)).isoformat(),
        "this": _week_metrics(week, *this),
        "last": _week_metrics(week, *last),
        "recalibration": recalibrate(week),
        "has_watch": week.has_watch, "has_glucose_sensor": week.has_glucose_sensor,
    }


def nights(sleep) -> dict[date, timedelta]:
    """How long was slept each night, by the morning it ended (see NIGHT_FROM); one under NIGHT is there too. `sleep`:
    sessions as (start, end), local. The app has this rule too (`HomeRules`; tests/fixtures/home.json)."""
    return {morning: sum((b - a for a, b in pieces), timedelta(0)) for morning, pieces in by_night(sleep).items()}


def by_night(sleep) -> dict[date, list]:
    """The sessions of each night, as `nights` counts them."""
    found = {}
    for a, b in sleep:
        morning = a.date() + timedelta(days=1) if a.time() >= NIGHT_FROM else a.date()
        if a.time() >= NIGHT_FROM or a.time() < NIGHT_UNTIL:
            found.setdefault(morning, []).append((a, b))
    return found


def _week_metrics(week: Week, start: date, end: date) -> dict:
    inside = lambda t: start <= t.date() < end
    days = [d for d in week.days if start <= d.day < end]
    weights = [kg for t, kg in week.weights if inside(t)]
    logged = [d for d in days if d.logged]
    targets = [d.target for d in logged if d.target is not None]
    walked = [d.steps for d in days if d.steps is not None]
    slept = [length for morning, length in nights(week.sleep).items() if start <= morning < end and length >= NIGHT]
    readings = [r for r in week.glucose if inside(r.time)]
    g = metrics.summary(readings) if readings else None
    meals = sorted(t for t in week.meals if inside(t))
    rises = [r.rise for r in metrics.meal_responses(list(week.glucose), [(t, "") for t in meals])]
    return {
        "weight_kg": round(statistics.fmean(weights), 1) if weights else None,
        "eaten_kcal": round(statistics.fmean(d.eaten for d in logged)) if logged else None,
        "target_kcal": round(statistics.fmean(targets)) if targets else None,
        "days_logged": len(logged),
        "steps": round(statistics.fmean(walked)) if walked else None,
        "sleep_minutes": round(statistics.fmean(s / timedelta(minutes=1) for s in slept)) if slept else None,
        "glucose": None if g is None else {"time_in_70_140_pct": round(g["tight"]), "mean_mg_dl": round(g["mean"]),
                                           "cv_pct": round(g["cv"])},
        "meal_rise_mg_dl": round(statistics.fmean(rises)) if rises else None,
        "meals_measured": len(rises),
    }


def recalibrate(week: Week) -> dict:
    """The burn correction from the weight trend (see RECAL_LOOKBACK): `status` "changed", "unchanged" (close to the
    prediction), "need_weigh_ins", "need_meals" or "need_burn" (no burn estimate to correct), with the `correction` from
    today and the `previous` one, and the numbers it came from. `before` and `after` are the target on a day like this
    week (its average burn), with the previous correction and the new one."""
    previous = week.correction
    out = {"status": "need_weigh_ins", "correction": previous, "previous": previous}
    weights = sorted(week.weights)
    if (len({t.date() for t, _ in weights}) < RECAL_WEIGH_INS
            or weights[0][0].date() > week.today - RECAL_WEIGH_INS_SINCE):
        return out
    days = [d for d in week.days if d.day >= weights[0][0].date()]
    logged = [d for d in days if d.logged]
    out.update(days=len(days), days_logged=len(logged))
    if len(logged) < RECAL_LOGGED_SHARE * len(days):
        return {**out, "status": "need_meals"}
    burns = [d.burn for d in logged if d.burn is not None]
    if not burns:
        return {**out, "status": "need_burn", "has_watch": week.has_watch}
    eaten, burn = statistics.fmean(d.eaten for d in logged), statistics.fmean(burns)
    first = weights[0][0]
    slope = statistics.linear_regression([(t - first) / timedelta(days=1) for t, _ in weights],
                                         [kg for _, kg in weights]).slope  # kg a day
    measured = eaten - slope * KCAL_PER_KG - burn
    correction = round(min(max(measured, previous - RECAL_STEP), previous + RECAL_STEP))
    correction = min(max(correction, -RECAL_MAX), RECAL_MAX)
    changed = abs(correction - previous) >= RECAL_MIN_CHANGE
    # What the report compares the trend with is the burn as the budget has it now, with the correction in force.
    estimate = burn + previous
    out.update(status="changed" if changed else "unchanged", correction=correction if changed else previous,
               eaten_kcal=round(eaten), burn_kcal=round(estimate), measured=round(measured),
               kg_a_week=round(slope * WEEK, 2), predicted_kg_a_week=round((eaten - estimate) * WEEK / KCAL_PER_KG, 2))
    this_week = [d.burn for d in week.days if d.day >= week.today - timedelta(days=WEEK) and d.burn is not None]
    if this_week:
        typical = statistics.fmean(this_week)
        after = target(typical, out["correction"], week.deficit, week.floor)
        # Held up at the lowest a target goes: the correction alone would have taken it lower.
        held = round(typical) - week.deficit + out["correction"] < after == max(RECAL_FLOOR, week.floor)
        out.update(before=target(typical, previous, week.deficit, week.floor), after=after, at_recal_floor=held)
    return out


def text(f: dict, with_glucose: bool = True) -> str:
    """The report as it goes out: each metric this week, the week before in brackets, then the target. `with_glucose`:
    whether that module is on."""
    this, last = f["this"], f["last"]
    start, end = date.fromisoformat(f["from"]), date.fromisoformat(f["to"])
    span = f"{start.day}-{end:%-d %b}" if start.month == end.month else f"{start:%-d %b}-{end:%-d %b}"
    parts = [f"{span}, with the week before in brackets."]

    weight = f"Weight: {_kg(this['weight_kg'])} on average ({_n(last['weight_kg'], '{:.1f}')})"
    if this["weight_kg"] is None:
        weight = f"Weight: none ({_kg(last['weight_kg'])})"
    elif last["weight_kg"] is not None:
        change = round(this["weight_kg"] - last["weight_kg"], 1)
        weight += f", {'down' if change < 0 else 'up'} {abs(change):.1f} kg" if change else ", steady"
    parts.append(weight + ".")

    def eaten(w, short):
        if w["eaten_kcal"] is None:
            return "none" if short else "none logged"
        target = f" against {'' if short else 'a '}{w['target_kcal']:,}{'' if short else ' target'}" \
            if w["target_kcal"] is not None else ""
        days = f"{w['days_logged']} day{'s' if w['days_logged'] != 1 else ''}"
        return (f"{w['eaten_kcal']:,}{target}, {days}" if short
                else f"{w['eaten_kcal']:,} kcal a day{target}, {days} logged")
    parts.append(f"Eaten: {eaten(this, False)} ({eaten(last, True)}).")

    if this["steps"] is None:
        parts.append(f"Steps: none ({_n(last['steps'], '{:,}')}).")
    else:
        parts.append(f"Steps: {this['steps']:,} a day ({_n(last['steps'], '{:,}')}).")

    hm = lambda m: "none" if m is None else f"{m // 60} h {m % 60} min"
    if f["has_watch"] or this["sleep_minutes"] is not None or last["sleep_minutes"] is not None:
        parts.append(f"Sleep: {hm(this['sleep_minutes'])}{' a night' if this['sleep_minutes'] is not None else ''} "
                     f"({hm(last['sleep_minutes'])}).")

    if with_glucose and (f["has_glucose_sensor"] or this["glucose"] or last["glucose"]):
        parts += _glucose_text(this, last)
    parts.append(_target_text(f["recalibration"]))
    return " ".join(parts)


def _glucose_text(this: dict, last: dict) -> list[str]:
    parts = []
    g, h = this["glucose"], last["glucose"]
    if g is None:
        parts.append(f"Glucose: none ({_glucose_short(h)}).")
    elif h is None:
        parts.append(f"Glucose: {g['time_in_70_140_pct']}% in 70-140, mean {g['mean_mg_dl']} mg/dL, variability "
                     f"{g['cv_pct']}% (none).")
    else:
        parts.append(f"Glucose: {g['time_in_70_140_pct']}% in 70-140 ({h['time_in_70_140_pct']}%), mean "
                     f"{g['mean_mg_dl']} mg/dL ({h['mean_mg_dl']}), variability {g['cv_pct']}% ({h['cv_pct']}%).")

    rise = lambda w: "none" if w["meal_rise_mg_dl"] is None else f"+{w['meal_rise_mg_dl']} over {w['meals_measured']}"
    if this["meal_rise_mg_dl"] is None:
        parts.append(f"After meals: none ({rise(last)}).")
    else:
        parts.append(f"After meals: +{this['meal_rise_mg_dl']} mg/dL on average over {this['meals_measured']} meals "
                     f"({rise(last)}).")
    return parts


def _target_text(r: dict) -> str:
    """What the report says about the target: any change, and why."""
    status = r["status"]
    if status == "need_weigh_ins":
        return (f"Target unchanged: it recalibrates from your weight once there are 2 weeks of weigh-ins, at least "
                f"{RECAL_WEIGH_INS}.")
    if status == "need_meals":
        return (f"Target unchanged: meals were logged on {r['days_logged']} of the last {r['days']} days, and "
                f"recalibrating needs at least half.")
    if status == "need_burn":
        return f"Target unchanged: there is no burn estimate to recalibrate (no profile{', no measured calories' if r['has_watch'] else ''})."
    kg = r["kg_a_week"]
    trend = f"fell {-kg:.2f} kg a week" if kg < 0 else f"rose {kg:.2f} kg a week" if kg > 0 else "held steady"
    predicted = r["predicted_kg_a_week"]
    verb = "lose" if predicted < 0 else "gain"
    eating = f"eating {r['eaten_kcal']:,} kcal a day against an estimated burn of {r['burn_kcal']:,}"
    if status == "unchanged":
        return f"Target unchanged: weight {trend}, close to the {abs(predicted):.2f} that {eating} would {verb}."
    before, after = r.get("before"), r.get("after")
    if before is None or before == after:
        change = f"Burn estimate corrected by {r['correction'] - r['previous']:+} kcal a day from today"
    else:
        floor = ", as low as recalibrating goes" if r["at_recal_floor"] else ""
        change = (f"Target: {abs(after - before):,} kcal a day {'lower' if after < before else 'higher'} from today "
                  f"({before:,} to {after:,} on a day like last week{floor})")
    return f"{change}. Weight {trend}, where {eating} would {verb} {abs(predicted):.2f}."


def _n(value, fmt: str) -> str:
    return "none" if value is None else fmt.format(value)


def _kg(value) -> str:
    return "none" if value is None else f"{value:.1f} kg"


def _glucose_short(g) -> str:
    return "none" if g is None else (f"{g['time_in_70_140_pct']}% in 70-140, mean {g['mean_mg_dl']}, variability "
                                     f"{g['cv_pct']}%")
