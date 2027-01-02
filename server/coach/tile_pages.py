"""The small charts on a circle's own page (#186): the approved wireframes `ct-mum` and `ct-mum-gap`. Only how they are drawn; what they
show is in `coach/overview_pages.py`. The page allows no inline styles, so the colours are classes in `web.STYLE`."""
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape

from coach.web import _small

# Every chart's width, in its own units; each has its own height. The days' names stand under it.
WIDTH = 320
TOP, NAMES = 12, 24
# How much of its column a day's bar leaves free on each side, and the grey of a day without readings.
BESIDE_BAR, BESIDE_GAP = 9, 4
# The least that is drawn of a bar, so that a very small number still shows.
LEAST = 2


def tile(title: str, value: str, about: str, chart: str, to: str) -> str:
    """The number with its chart; all of it opens the page `to`."""
    return (f'<a class="tile" href="{escape(to)}"><span class="top"><strong>{escape(title)}</strong> <b>{escape(value)}</b></span>'
            f'{_small(about)}{chart}</a>')


@dataclass(frozen=True)
class Bar:
    """A day's column. `spans`: from where to where something is drawn; none on a day without readings. `usual`: a line across.
    `is_left_out`: someone left the day out, so it is an outline. `above` and `below`: what is written at the ends of what is drawn."""
    day: date
    spans: tuple[tuple[float, float], ...] = ()
    usual: float | None = None
    is_left_out: bool = False
    above: str = ""
    below: str = ""


@dataclass(frozen=True)
class Dot:
    """A day's reading; None on a day without. `lower`: a second line's, for the diastolic blood pressure."""
    day: date
    value: float | None = None
    lower: float | None = None
    is_left_out: bool = False


def bars(days: Sequence[Bar], bottom: float, top: float, height: int, said: str, lines: Iterable[float] = (),
         band: tuple[float, float] | None = None) -> str:
    """`bottom` and `top`: the values there; a time of day runs downwards, so its `bottom` is the larger. `lines`: dashed, all the way across.
    `band`: a shaded range. `said`: all of it in words."""
    column, floor, ceiling = WIDTH / len(days), height - NAMES, TOP + 4
    y = lambda v: floor - (v - bottom) / (top - bottom) * (floor - ceiling)
    drawn = [_band(*map(y, band))] if band else []
    drawn += [_dashed(y(v)) for v in lines]
    for i, d in enumerate(days):
        x = i * column
        if not d.spans:
            drawn.append(_gap(x + BESIDE_GAP, column - 2 * BESIDE_GAP, ceiling, floor))
            drawn.append(_text(x + column / 2, (ceiling + floor) / 2 + 5, "?"))
        for span in d.spans:
            high, low = sorted(map(y, span))
            high = min(high, low - LEAST)
            drawn.append(f'<rect class="{_mark(d.is_left_out)}" x="{x + BESIDE_BAR:.1f}" y="{high:.1f}" width="{column - 2 * BESIDE_BAR:.1f}" height="{low - high:.1f}" rx="3"/>')
            drawn += [_text(x + column / 2, at, text) for at, text in ((high - 5, d.above), (low + 13, d.below)) if text]
        if d.usual is not None:
            drawn.append(f'<path class="usual" d="M{x + 3:.1f} {y(d.usual):.1f}h{column - 6:.1f}"/>')
        drawn.append(_text(x + column / 2, height - 4, f"{d.day:%a}"))
    return _svg(height, said, drawn)


def dots(days: Sequence[Dot], bottom: float, top: float, height: int, said: str, band: tuple[float, float] | None = None,
         goal: float | None = None) -> str:
    """A dot a day, joined, but never across a day without readings. `band`: a shaded range; `goal`: a dashed line."""
    column, floor = WIDTH / len(days), height - NAMES
    x, y = lambda i: (i + 0.5) * column, lambda v: floor - (v - bottom) / (top - bottom) * (floor - TOP)
    drawn = [_gap(i * column + column / 20, column * 0.9, TOP, floor) for i, d in enumerate(days) if d.value is None]
    if band:
        drawn.append(_band(*map(y, band)))
    if goal is not None:
        drawn.append(_dashed(y(goal)))
    drawn.append(f'<path class="second" d="{_path([None if d.lower is None else (x(i), y(d.lower)) for i, d in enumerate(days)])}"/>'
                 if any(d.lower is not None for d in days) else "")
    drawn.append(f'<path class="trend" d="{_path([None if d.value is None else (x(i), y(d.value)) for i, d in enumerate(days)])}"/>')
    for i, d in enumerate(days):
        if d.lower is not None:
            drawn.append(f'<rect class="ink" x="{x(i) - 3:.1f}" y="{y(d.lower) - 3:.1f}" width="6" height="6"/>')
        if d.value is not None:
            drawn.append(f'<circle class="{_mark(d.is_left_out)}" cx="{x(i):.1f}" cy="{y(d.value):.1f}" r="4"/>')
        drawn.append(f'<path class="axis" d="M{x(i):.1f} {floor}v5"/>' + _text(x(i), height - 4, f"{d.day:%a}"))
    return _svg(height, said, drawn)


def trend(points: Sequence[tuple[float, float]], bottom: float, top: float, height: int, said: str, is_left_out: bool = False) -> str:
    """A line through (how far along, from 0 to 1; value), oldest first, with a dot at the newest. `is_left_out`: someone left that one out."""
    beside = 8
    at = [(beside + along * (WIDTH - 2 * beside), height - 6 - (v - bottom) / (top - bottom) * (height - 6 - TOP)) for along, v in points]
    return _svg(height, said, [f'<path class="trend" d="{_path(at)}"/>', f'<circle class="{_mark(is_left_out)}" cx="{at[-1][0]:.1f}" cy="{at[-1][1]:.1f}" r="5"/>'])


def _svg(height: int, said: str, drawn: list[str]) -> str:
    return f'<svg viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(said)}">{"".join(drawn)}</svg>'


def _mark(is_left_out: bool) -> str:
    return "out" if is_left_out else "mark"


def _gap(x: float, width: float, top: float, bottom: float) -> str:
    return f'<rect class="gap" x="{x:.1f}" y="{top}" width="{width:.1f}" height="{bottom - top}"/>'


def _band(low: float, high: float) -> str:
    return f'<rect class="band" x="0" y="{high:.1f}" width="{WIDTH}" height="{low - high:.1f}"/>'


def _dashed(y: float) -> str:
    return f'<path class="goal" d="M0 {y:.1f}H{WIDTH}"/>'


def _text(x: float, y: float, text: str) -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle">{text}</text>'


def _path(points: Iterable[tuple[float, float] | None]) -> str:
    """Broken at None."""
    path, joined = "", False
    for p in points:
        if p:
            path += f"{'L' if joined else 'M'}{p[0]:.1f} {p[1]:.1f}"
        joined = p is not None
    return path
