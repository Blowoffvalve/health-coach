"""The scoring, the runner and its gate, without calling a model: python3 -m unittest discover evals"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

import run
import scoring
from scoring import Answer, Checks, cost, score, score_runs

SAID = yaml.safe_load((run.HERE / "checks.yaml").read_text())
CHECKS = Checks(SAID)
texts = lambda problems: [p.text for p in problems]
kinds = lambda problems: [p.check for p in problems]


class ChecksTests(unittest.TestCase):
    def test_a_misspelt_missing_or_wrong_setting_is_refused(self):
        for bad in ({**SAID, "caloriess": "warn"}, {k: v for k, v in SAID.items() if k != "share"}, {**SAID, "food_extra": "stop"},
                    {**SAID, "calories": "warn"}, {**SAID, "food_extra": {"level": "warn", "over": 1}}, None):
            with self.assertRaises(ValueError):
                Checks(bad)

    def test_off_works_without_quotes(self):
        checks = Checks({**SAID, **yaml.safe_load("food_extra: off")})
        self.assertEqual(score({"must_not_include": ["pizza"]}, [("Pizza", 900)], checks), [])


class ScoreTests(unittest.TestCase):
    EXPECTED = {"item_count": 1, "must_include": ["shrimp|prawn"], "must_not_include": ["pizza"], "kcal": None}
    EGUSI = {"dish": {"right": "egusi", "general": "soup|stew", "wrong": "efo|ogbono"}}
    CANT_TELL = {"dish": {"right": None, "general": "soup|stew", "wrong": "egusi|efo"}}

    def test_a_right_answer_has_no_problems(self):
        self.assertEqual(score(self.EXPECTED, [("Prawn tempura", 400)], CHECKS), [])

    def test_each_thing_wrong_is_named(self):
        self.assertEqual(texts(score(self.EXPECTED, [("Pizza", 900), ("rice", 200)], CHECKS)),
                         ["2 items, expected 1", "nothing named shrimp|prawn", "pizza listed"])

    def test_calories_may_be_10_percent_under_or_40_over(self):
        for kcal, said in ((900, []), (1400, []), (890, ["890 kcal, 11% under 1000"]), (1410, ["1410 kcal, 41% over 1000"])):
            self.assertEqual(texts(score({"kcal": 1000}, [("rice", kcal)], CHECKS)), said)

    def test_a_wrong_name_is_worse_than_a_general_one_and_that_worse_than_the_right_one(self):
        costs = [cost([score(self.EGUSI, [(name, 600)], CHECKS)]) for name in ("Egusi soup", "leafy soup", "efo riro stew")]
        self.assertEqual(costs, sorted(set(costs)))
        self.assertEqual(kinds(score(self.EGUSI, [("rice", 600)], CHECKS)), ["food_missing"])

    def test_when_the_dish_cant_be_told_the_general_name_is_right(self):
        self.assertEqual(score(self.CANT_TELL, [("leafy stew with beef", 600)], CHECKS), [])
        self.assertEqual(kinds(score(self.CANT_TELL, [("egusi soup", 600)], CHECKS)), ["wrong_name"])

    def test_one_odd_estimate_of_the_whole_doesnt_fail_a_right_share(self):
        expected = {"share": {"of": "all of it", "fraction": 0.5}}
        answers = [Answer([("fries", 480)], 4670), Answer([("fries", 500)], 1000), Answer([("fries", 1000)], 900), Answer(error="timed out")]
        self.assertEqual([texts(p) for p in score_runs(expected, answers, CHECKS)],
                         [[], [], ["1000 kcal is 100% of the whole (1000), expected 50%"], ["no answer: timed out"]])

    def test_the_calories_of_all_meals_say_how_many_were_under_and_leave_corrections_out(self):
        case = lambda **more: {"expected": {"kcal": 1000}, **more}
        meals = [(case(), [Answer([("a", k)]) for k in (900, 950, 2000)]), (case(), [Answer([("a", 1200)])]), (case(), [Answer([("a", 1300)])]),
                 (case(notes=["x"]), [Answer([("a", 100)])]), (case(), [Answer(error="down")])]
        found = scoring.calories(meals)
        self.assertEqual((found.meals, found.under, round(found.typical, 2), round(found.lean, 2)), (3, 1, 0.2, 0.2))


class ReportTests(unittest.TestCase):
    CASES = {"a": {"expected": {"kcal": 1000}}, "b": {"expected": {"kcal": 1000}}}

    def version(self, a, b, checks=CHECKS, runs=4):
        return run.Version("m", {"a": [Answer([("x", a)])] * runs, "b": [Answer([("x", b)])] * runs}, self.CASES, checks)

    def test_it_says_what_got_better_and_worse(self):
        said = run.report(self.CASES, self.version(1000, 2000), self.version(2000, 1000))
        self.assertIn("**Worse: 1**\n- `b`: 4/4 right on main, 0/4 now (things wrong: 0, now 4)", said)
        self.assertIn("**Better: 1**\n- `a`: 0/4 right on main, 4/4 now (things wrong: 4, now 0)", said)
        self.assertIn("Nothing blocks", said)

    def test_a_difference_that_could_be_chance_is_listed_apart(self):
        said = run.report(self.CASES, self.version(1000, 2000, runs=2), self.version(1000, 1000, runs=2))
        self.assertIn("**Worse: none**", said)
        self.assertIn("**Different, but it could be chance: 1**\n- `b`", said)

    def test_how_likely_a_difference_is_by_chance(self):
        self.assertEqual([round(scoring.chance(*n), 3) for n in ((8, 12, 12, 12), (4, 12, 12, 12), (3, 3, 3, 3))], [0.093, 0.001, 1.0])

    def test_more_meals_under_is_worse_even_if_the_average_improves(self):
        self.assertIn("**Worse on calories: 1 meals came out under, 0 on main.**",
                      run.report(self.CASES, self.version(990, 1000), self.version(1400, 1400)))

    def test_one_failing_answer_of_a_blocking_check_blocks(self):
        strict = Checks({**SAID, "calories": {"level": "block", "under": 0.1, "over": 0.4}})
        self.assertEqual(self.version(1000, 2000, strict, runs=1).blocking, [("b", "2000 kcal, 100% over 1000")])
        self.assertEqual(self.version(1000, 2000).blocking, [])


class CompareTests(unittest.TestCase):
    CASES = {"a": {"expected": {"kcal": 1000}}, "b": {"expected": {"kcal": 1000}}}

    def test_only_what_seems_to_differ_is_asked_again_and_all_answers_count(self):
        asked = []

        def version(first_b):
            def ask(cases, n):
                asked.append((sorted(cases), n))
                return "m", {name: [Answer([("x", first_b if name == "b" and n == 2 else 1000)]) for _ in range(n)] for name in cases}
            return ask
        old, new = run.compare(version(5000), version(1000), self.CASES, 2, CHECKS)
        self.assertEqual(sorted(asked), [(["a", "b"], 2)] * 2 + [(["b"], 6)] * 2)
        self.assertEqual((old.right("a"), old.right("b"), new.right("b")), ("2/2", "6/8", "8/8"))


class KeyTests(unittest.TestCase):
    def test_only_a_key_with_the_approved_monthly_limit_is_used(self):
        self.assertIsNone(run.refuse({"limit": 10, "limit_reset": "monthly"}))
        for about in ({"limit": None}, {"limit": 50, "limit_reset": "monthly"}, {"limit": 5, "limit_reset": None}, {}):
            self.assertTrue(run.refuse(about))

    def test_the_factory_cant_run_it(self):
        with mock.patch.dict(os.environ, {"COACH_FACTORY": "1"}), mock.patch.object(sys, "argv", ["run.py"]), \
                mock.patch.object(run, "spending", side_effect=AssertionError), self.assertRaises(SystemExit) as stopped:
            run.main()
        self.assertIn("factory", str(stopped.exception))


CLIENT = '''
import json
DEFAULT_MODEL = "{model}"
class OpenRouter:
    def __init__(self, key, model, timeout): self.key, self.model = key, model
    def _chat(self, messages): return "raw  reply"
    def estimate_meal(self, photo, mime, caption, revision, marked):
        from coach.model import MealItem, ModelError
        self._chat([])
        if caption == "nothing": raise ModelError("no food")
        return [MealItem(f"{{caption}} {{photo}} {{marked}} {{revision and (revision.items[0].name, revision.notes, revision.not_eaten[0].name)}}", {kcal})]
'''


class AskTests(unittest.TestCase):
    """Two versions side by side, each a stand-in for the server's client."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)

    def server(self, name, kcal):
        coach = self.top / name / "coach"
        shutil.copytree(run.TOP / "server/coach", coach, ignore=shutil.ignore_patterns("__pycache__"))
        (coach / "openrouter.py").write_text(CLIENT.format(model=f"model-{name}", kcal=kcal))
        return coach.parent

    def test_each_version_answers_with_its_own_code_and_model(self):
        cases = {"x": {"caption": "rice", "expected": {}}, "y": {"caption": "nothing", "expected": {}}}
        for name, kcal in (("old", 100), ("new", 200)):
            model, answers = run.ask(self.server(name, kcal), "key", None, cases, 2)
            self.assertEqual(model, f"model-{name}")
            self.assertEqual([a.items for a in answers["x"]], [[("rice None False None", kcal)]] * 2)
            self.assertEqual((answers["y"][0].error, answers["x"][0].replies), ("no food", ["raw reply"]))

    def test_a_correction_and_a_share_are_sent_as_the_server_does(self):
        case = {"caption": None, "marked": True, "notes": ["a big slice"], "not_eaten": [{"name": "latte", "kcal": 150}],
                "first_estimate": {"items": [{"name": "quiche", "kcal": 500}]}, "expected": {}}
        share = {"caption": "half", "expected": {"share": {"of": "all", "fraction": 0.5}}}
        _, answers = run.ask(self.server("s", 7), "key", None, {"c": case, "d": share}, 1)
        self.assertEqual(answers["c"][0].items[0][0], "None None True ('quiche', ('a big slice',), 'latte')")
        self.assertEqual(answers["d"][0].whole, 7)

    def test_a_crash_never_prints_the_key(self):
        server = self.server("broken", 1)
        (server / "coach/openrouter.py").write_text(
            "DEFAULT_MODEL = 'm'\nclass OpenRouter:\n    def __init__(self, key, *a, **k): raise RuntimeError(key)\n")
        with self.assertRaises(SystemExit) as stopped:
            run.ask(server, "sk-secret", None, {"x": {"caption": "rice", "expected": {}}}, 1)
        self.assertIn("RuntimeError: (key)", str(stopped.exception))
        self.assertNotIn("sk-secret", str(stopped.exception))


class CasesTests(unittest.TestCase):
    def test_every_case_can_be_asked_and_scored(self):
        known = {"item_count", "must_include", "must_not_include", "kcal", "share", "dish"}
        for file in run.CASES.glob("*/case.json"):
            with self.subTest(file.parent.name):
                case = json.loads(file.read_text())
                self.assertLessEqual(set(case["expected"]), known)
                asked = run.job(case, file.parent)
                self.assertTrue(asked["photo"] is None or Path(asked["photo"]).exists())
                self.assertTrue(asked["photo"] or asked["caption"])
                self.assertTrue(case["why"])
                score(case["expected"], [("x", 1)], CHECKS, 1)


class GateTests(unittest.TestCase):
    """The hook, on a repository of its own."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve() / "repo"
        self.git("init", "-q", "--bare", "-b", "main", str(self.top.parent / "origin.git"), at=self.top.parent)
        self.git("clone", "-q", str(self.top.parent / "origin.git"), str(self.top), at=self.top.parent)
        self.git("switch", "-q", "-c", "main")
        self.commit("server/coach/openrouter.py", "one")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-c", "change")

    def git(self, *args, at=None):
        who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
        return subprocess.run(["git", *who, *args], cwd=at or self.top, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        file = self.top / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "Change")

    def refused(self, command="gh pr create --fill"):
        said = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"tool_input": {"command": command}, "cwd": str(self.top)}))), \
                contextlib.redirect_stderr(said):
            try:
                run.gate.hook()
            except SystemExit as e:
                self.assertEqual(e.code, 2)
                return said.getvalue()
        return None

    def test_only_a_change_to_what_the_ai_is_asked_needs_a_run(self):
        self.commit("server/coach/engine.py", "x")
        self.assertIsNone(self.refused())
        self.commit("server/coach/openrouter.py", "two")
        self.assertIn("evals haven't passed", self.refused())
        self.assertIsNone(self.refused("git status"))

    def test_a_run_counts_for_exactly_the_code_it_asked_with(self):
        self.commit("server/coach/openrouter.py", "two")
        self.assertIn("Recorded", run.gate.record(self.top, run.gate.sent_now(self.top), "fine"))
        self.assertIsNone(self.refused())
        self.commit("README.md", "docs")
        self.assertIsNone(self.refused())
        self.commit("server/coach/openrouter.py", "three")
        self.assertIn("evals haven't passed", self.refused())

    def test_code_that_isnt_committed_isnt_recorded(self):
        (self.top / "server/coach/openrouter.py").write_text("two")
        self.assertIn("Not recorded", run.gate.record(self.top, run.gate.sent_now(self.top), "fine"))

    def test_merging_needs_the_comparison_on_the_pr(self):
        self.commit("server/coach/openrouter.py", "two")
        code, head = run.gate.sent(self.top), self.git("rev-parse", "HEAD")
        run.gate.record(self.top, code, "fine")
        comments = []
        prs = lambda *args, at: json.dumps([{"headRefOid": head, "comments": comments}])
        with mock.patch.object(run.gate.app_check, "target", return_value=(self.top, head)), mock.patch.object(run.gate, "gh", prs):
            self.assertIn("isn't on the PR yet", self.refused("gh pr merge 5"))
            comments.append({"body": "Evals " + run.gate.mark(code)})
            self.assertIsNone(self.refused("gh pr merge 5"))


if __name__ == "__main__":
    unittest.main()
