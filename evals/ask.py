"""Asks one version of the server's model client about the cases. run.py starts it once per version, as two versions of
the same package can't be loaded together.

    ask.py SERVER_FOLDER    stdin: {"key", "model" or null, "jobs": [...]}; stdout: {"model", "answers": [...]}

The key comes on stdin, never as an argument, and is never printed.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def job(case: dict, folder: Path) -> dict:
    """What a case asks the model."""
    start = case.get("first_estimate", {}).get("items", [])
    return {"photo": str(folder / case["photo"]) if case.get("photo") else None, "mime": case.get("mime"), "caption": case["caption"],
            "marked": case.get("marked", False), "notes": case.get("notes", []), "start": start if case.get("notes") else [],
            "not_eaten": case.get("not_eaten", []), "whole": (case["expected"].get("share") or {}).get("of")}


def main() -> None:
    sys.path.insert(0, sys.argv[1])
    from coach.model import MealItem, ModelError, Revision
    from coach.openrouter import DEFAULT_MODEL, OpenRouter

    class Recorder(OpenRouter):
        """Keeps the model's replies: the amounts, wholes and shares behind the calories. Asks once more when OpenRouter
        can't be reached, which says nothing about the estimate."""

        def _chat(self, messages):
            try:
                reply = super()._chat(messages)
            except ModelError as e:
                if "unreachable" not in str(e):
                    raise
                reply = super()._chat(messages)
            self.replies.append(" ".join((reply or "").split()))
            return reply

    given = json.load(sys.stdin)
    model = given["model"] or DEFAULT_MODEL
    listed = lambda items: tuple(MealItem(i["name"], i["kcal"]) for i in items)

    def answer(j: dict) -> dict:
        client = Recorder(given["key"], model, timeout=60)
        client.replies = []
        photo = Path(j["photo"]).read_bytes() if j["photo"] else None
        revision = Revision(listed(j["start"]), tuple(j["notes"]), listed(j["not_eaten"])) if j["notes"] else None
        ask = lambda words, start: [[i.name, i.kcal] for i in client.estimate_meal(photo, j["mime"], words, start, j["marked"])]
        items, whole, error = [], None, None
        try:
            items = ask(j["caption"], revision)
            if j["whole"]:
                whole = sum(kcal for _, kcal in ask(j["whole"], None))
        except ModelError as e:
            items, error = [], str(e)
        return {"items": items, "whole": whole, "error": error, "replies": client.replies}

    with ThreadPoolExecutor(12) as pool:
        json.dump({"model": model, "answers": list(pool.map(answer, given["jobs"]))}, sys.stdout)


if __name__ == "__main__":
    main()
