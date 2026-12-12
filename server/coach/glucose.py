"""Glucose metrics, the same for the coach's morning summary and scripts/glucose_report.py (which imports them).

Readings are `Reading`s sorted by time, all naive or all aware: hours of the day are read on their own clock.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class Reading:
    time: datetime
    mgdl: float


def pct(readings: list[Reading], lo: float = float("-inf"), hi: float = float("inf")) -> float:
    return 100 * sum(lo <= r.mgdl <= hi for r in readings) / len(readings)


def summary(readings: list[Reading]) -> dict:
    vals = [r.mgdl for r in readings]
    mean = statistics.fmean(vals)
    sd = statistics.pstdev(vals)
    gaps = [(b.time - a.time).total_seconds() / 60 for a, b in zip(readings, readings[1:])]
    interval = statistics.median(gaps) if gaps else 5
    span_min = (readings[-1].time - readings[0].time).total_seconds() / 60 + interval
    return {
        "start": readings[0].time,
        "end": readings[-1].time,
        "n": len(vals),
        "coverage": min(100.0, 100 * len(vals) * interval / span_min),
        "mean": mean,
        "sd": sd,
        "cv": 100 * sd / mean,
        "gmi": 3.31 + 0.02392 * mean,
        "tight": pct(readings, 70, 140),
        "tir": pct(readings, 70, 180),
        "above140": pct(readings, 140.0001),
        "above180": pct(readings, 180.0001),
        "below70": pct(readings, hi=69.9999),
        "below54": pct(readings, hi=53.9999),
    }


def overnight_by_day(readings: list[Reading]) -> dict:
    """Mean of 03:00–06:00 readings per day: a proxy for fasting glucose."""
    by_day = defaultdict(list)
    for r in readings:
        if 3 <= r.time.hour < 6:
            by_day[r.time.date()].append(r.mgdl)
    return {d: statistics.fmean(v) for d, v in by_day.items()}


@dataclass
class MealResponse:
    time: datetime
    meal: str
    baseline: float
    peak: float
    rise: float
    minutes_to_peak: int
    minutes_to_baseline: int | None


def meal_responses(readings: list[Reading], meals: list[tuple[datetime, str]]) -> list[MealResponse]:
    out = []
    for t, name in meals:
        before = [r.mgdl for r in readings if t - timedelta(minutes=20) <= r.time <= t]
        after = [r for r in readings if t < r.time <= t + timedelta(hours=3)]
        if not before or len(after) < 6:
            continue
        base = statistics.fmean(before)
        peak = max(after, key=lambda r: r.mgdl)
        back = next((r for r in after if r.time > peak.time and r.mgdl <= base + 10), None)
        out.append(
            MealResponse(
                time=t,
                meal=name,
                baseline=base,
                peak=peak.mgdl,
                rise=peak.mgdl - base,
                minutes_to_peak=int((peak.time - t).total_seconds() // 60),
                minutes_to_baseline=int((back.time - t).total_seconds() // 60) if back else None,
            )
        )
    return out
