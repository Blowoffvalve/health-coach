"""Runs the meal-estimate cases against the real model and prints what each answer got wrong.

    OPENROUTER_API_KEY=... python3 evals/run.py [--runs 3] [case ...]

It uses the server's own client (server/coach/openrouter.py), so the prompt, the model and the zero-retention routing
are the ones the server uses. OPENROUTER_MODEL picks another model. Costs a few cents. Exits 1 if any answer was wrong.
"""
import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "server"))

from coach.model import MealItem, ModelError, Revision  # noqa: E402
from coach.openrouter import DEFAULT_MODEL, OpenRouter  # noqa: E402


class Recorder(OpenRouter):
    """The server's client, keeping the model's replies: the amounts, wholes and shares behind the calories. Asks once
    more when OpenRouter can't be reached, which says nothing about the estimate."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.replies = []

    def _chat(self, messages: list) -> str:
        try:
            reply = super()._chat(messages)
        except ModelError as e:
            if "unreachable" not in str(e):
                raise
            reply = super()._chat(messages)
        self.replies.append(" ".join(reply.split()))
        return reply


# How far off counts as wrong. Estimates run high on purpose, so there's more room above than below.
KCAL_OVER, KCAL_UNDER = 0.4, 0.1
SHARE_OFF = 0.35  # of the share: the whole is itself an estimate, made in another call


def score(expected: dict, items: list[tuple[str, int]], whole: int | None = None) -> list[str]:
    """What is wrong with an answer, `items` as (name, kcal); empty when nothing is. `whole`: the model's estimate of
    the whole dish, for a case that scores a share."""
    problems = []
    total = sum(kcal for _, kcal in items)
    count = expected.get("item_count")
    if count is not None and len(items) != count:
        problems.append(f"{len(items)} items, expected {count}")
    named = lambda words: any(re.search(words, name, re.IGNORECASE) for name, _ in items)
    problems += [f"nothing named {w}" for w in expected.get("must_include", []) if not named(w)]
    problems += [f"{w} listed" for w in expected.get("must_not_include", []) if named(w)]
    if kcal := expected.get("kcal"):
        off = total / kcal - 1
        if not -KCAL_UNDER <= off <= KCAL_OVER:
            problems.append(f"{total} kcal, {abs(off):.0%} {'over' if off > 0 else 'under'} {kcal}")
    if share := expected.get("share"):
        got = total / max(whole, 1)
        if abs(got / share["fraction"] - 1) > SHARE_OFF:
            problems.append(f"{total} kcal is {got:.0%} of the whole ({whole}), expected {share['fraction']:.0%}")
    return problems


def request(case: dict) -> tuple[str | None, Revision | None, bool]:
    """The caption, the revision (for a case with `notes`) and whether the photo is marked, as the server sends them."""
    items = lambda listed: tuple(MealItem(i["name"], i["kcal"]) for i in listed)
    revision = None
    if case.get("notes"):
        revision = Revision(items(case["first_estimate"]["items"]), tuple(case["notes"]), items(case.get("not_eaten", [])))
    return case["caption"], revision, case.get("marked", False)


def run(client: OpenRouter, folder: Path) -> tuple[list, int | None, str | None]:
    """One answer to the case in `folder`, as (name, kcal) items; for a case that scores a share, also the model's
    estimate of the whole dish; and why there is no answer, if there is none."""
    case = json.loads((folder / "case.json").read_text())
    photo = (folder / case["photo"]).read_bytes() if case.get("photo") else None
    caption, revision, marked = request(case)
    ask = lambda words, start: [(i.name, i.kcal) for i in client.estimate_meal(photo, case.get("mime"), words, start, marked)]
    try:
        items = ask(caption, revision)
        share = case["expected"].get("share")
        whole = sum(kcal for _, kcal in ask(share["of"], None)) if share else None
    except ModelError as e:
        return [], None, str(e)
    return items, whole, None


def answer(key: str, model: str, folder: Path) -> tuple[tuple, list[str]]:
    """What run gives for the case in `folder`, and the model's replies behind it."""
    client = Recorder(key, model, timeout=60)
    return run(client, folder), client.replies


def score_runs(expected: dict, answers: list) -> list[list[str]]:
    """What is wrong with each of a case's `answers` (see run). A share is scored against the median of the runs'
    whole-dish estimates: a single one varies too much to measure by."""
    wholes = [whole for _, whole, _ in answers if whole is not None]
    whole = round(median(wholes)) if wholes else None
    return [[f"no answer: {error}"] if error else score(expected, items, whole) for items, _, error in answers]


def main() -> int:
    parser = argparse.ArgumentParser(description="Runs the meal-estimate cases against the real model.")
    parser.add_argument("cases", nargs="*", help="case folder names (default: all)")
    parser.add_argument("--runs", type=int, default=3, help="answers to ask for per case (default 3)")
    args = parser.parse_args()
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        parser.error("set OPENROUTER_API_KEY")
    model = os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL
    cases = HERE / "meal-estimates"
    names = args.cases or sorted(p.parent.name for p in cases.glob("*/case.json"))
    with ThreadPoolExecutor(8) as pool:
        answers = {n: [pool.submit(answer, key, model, cases / n) for _ in range(args.runs)] for n in names}
        failed = 0
        for name, futures in answers.items():
            results, replies = zip(*(f.result() for f in futures))
            scored = score_runs(json.loads((cases / name / "case.json").read_text())["expected"], results)
            right = sum(not problems for problems in scored)
            failed += len(results) - right
            wholes = [whole for _, whole, _ in results if whole is not None]
            print(f"{right}/{len(results)}  {name}" + (f"  (whole dish: {', '.join(map(str, wholes))} kcal)" if wholes else ""))
            for said, problems in zip(replies, scored):
                if problems:
                    print(f"       {'; '.join(problems)}")
                    # The answer, then (for a share) the whole dish it was compared with.
                    print("".join(f"         said: {reply}\n" for reply in said), end="")
    print(f"{model}: {failed} wrong answers" if failed else f"{model}: all right")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
