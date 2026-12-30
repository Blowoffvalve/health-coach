"""What is wrong with an answer, and how two versions compare. Calls no model."""
import re
from dataclasses import dataclass, field
from math import comb
from statistics import median

LEVELS = ("block", "warn", "off")
NAMES = ("no_answer", "food_missing", "food_extra", "item_count", "wrong_name", "general_name", "share", "calories")
LIMITS = {"share": {"within"}, "calories": {"under", "over"}}


class Checks:
    """What checks.yaml says. ValueError if it says something else than it can: a misspelt check would silently not count."""

    def __init__(self, said: dict):
        if not isinstance(said, dict) or set(said) != set(NAMES):
            raise ValueError(f"checks.yaml must list exactly these: {', '.join(NAMES)}")
        self.levels, self.limits = {}, {}
        for name, value in said.items():
            value = dict(value) if isinstance(value, dict) else {"level": value}
            # YAML reads a bare off as false.
            level = "off" if value.get("level") is False else value.get("level")
            value.pop("level", None)
            if level not in LEVELS:
                raise ValueError(f"checks.yaml: {name} must be one of {', '.join(LEVELS)}")
            if set(value) != LIMITS.get(name, set()) or not all(type(n) in (int, float) and n >= 0 for n in value.values()):
                raise ValueError(f"checks.yaml: {name} needs the limits {sorted(LIMITS.get(name, set())) or 'none'}, as numbers")
            self.levels[name], self.limits[name] = level, value


@dataclass(frozen=True)
class Problem:
    check: str
    text: str


def score(expected: dict, items: list, checks: Checks, whole: int | None = None) -> list[Problem]:
    """What is wrong with an answer, `items` as (name, kcal); empty when nothing is. `whole`: the model's estimate of
    the whole dish, for a case that scores a share."""
    found = []
    wrong = lambda check, text: found.append(Problem(check, text))
    total = sum(kcal for _, kcal in items)
    named = lambda words: any(re.search(words, name, re.IGNORECASE) for name, _ in items)
    count = expected.get("item_count")
    if count is not None and len(items) != count:
        wrong("item_count", f"{len(items)} items, expected {count}")
    for words in expected.get("must_include", []):
        if not named(words):
            wrong("food_missing", f"nothing named {words}")
    for words in expected.get("must_not_include", []):
        if named(words):
            wrong("food_extra", f"{words} listed")
    if dish := expected.get("dish"):
        if named(dish["wrong"]):
            wrong("wrong_name", f"named as {dish['wrong']}")
        elif not (dish.get("right") and named(dish["right"])):
            if not named(dish["general"]):
                wrong("food_missing", f"nothing named {dish.get('right') or dish['general']}")
            elif dish.get("right"):
                wrong("general_name", f"only a general name, not {dish['right']}")
    if kcal := expected.get("kcal"):
        off, limits = total / kcal - 1, checks.limits["calories"]
        if not -limits["under"] <= off <= limits["over"]:
            wrong("calories", f"{total} kcal, {abs(off):.0%} {'over' if off > 0 else 'under'} {kcal}")
    if share := expected.get("share"):
        got = total / max(whole or 0, 1)
        if whole is None:
            wrong("no_answer", "no answer about the whole dish")
        elif abs(got / share["fraction"] - 1) > checks.limits["share"]["within"]:
            wrong("share", f"{total} kcal is {got:.0%} of the whole ({whole}), expected {share['fraction']:.0%}")
    return [p for p in found if checks.levels[p.check] != "off"]


@dataclass
class Answer:
    """One answer to a case: (name, kcal) items, or why there is none. `whole`: the model's estimate of the whole dish."""
    items: list = field(default_factory=list)
    whole: int | None = None
    error: str | None = None
    replies: list = field(default_factory=list)


def score_runs(expected: dict, answers: list[Answer], checks: Checks) -> list[list[Problem]]:
    """What is wrong with each of a case's answers. A share is scored against the median of the runs' whole-dish
    estimates: a single one varies too much to measure by."""
    wholes = [a.whole for a in answers if a.whole is not None]
    whole = round(median(wholes)) if wholes else None
    failed = lambda a: [Problem("no_answer", f"no answer: {a.error}")] if checks.levels["no_answer"] != "off" else []
    return [failed(a) if a.error else score(expected, a.items, checks, whole) for a in answers]


def cost(problems: list[list[Problem]]) -> float:
    """How bad a case's answers are, to compare two versions by. A confident wrong name is worse than a general one."""
    return sum(0.5 if p.check == "general_name" else 1 for answer in problems for p in answer)


def chance(right: int, of: int, other_right: int, other_of: int) -> float:
    """How likely two versions that are equally good differ at least this much in right answers (Fisher's exact test)."""
    total, rights = of + other_of, right + other_right
    ways = lambda k: comb(of, k) * comb(other_of, rights - k)
    possible = range(max(0, rights - other_of), min(of, rights) + 1)
    return sum(ways(k) for k in possible if ways(k) <= ways(right)) / comb(total, rights)


@dataclass(frozen=True)
class Calories:
    """How the estimates compare with the known figures: one per meal, the median of its answers."""
    meals: int
    under: int
    typical: float  # how far off the typical meal is, either way
    lean: float  # the same with its direction: above 0 is high

    def __str__(self) -> str:
        return f"{self.under} of {self.meals} meals under, typically {self.typical:.0%} off ({self.lean:+.0%} in the middle)"


def calories(cases: list[tuple[dict, list[Answer]]]) -> Calories | None:
    """None without a case that has known calories. Leaves out corrections: their figure is a first estimate."""
    off = []
    for case, answers in cases:
        totals = [sum(kcal for _, kcal in a.items) for a in answers if not a.error]
        if case["expected"].get("kcal") and not case.get("notes") and totals:
            off.append(median(totals) / case["expected"]["kcal"] - 1)
    if not off:
        return None
    return Calories(len(off), sum(o < 0 for o in off), median(abs(o) for o in off), median(off))
