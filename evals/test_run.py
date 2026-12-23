"""The scoring in run.py, without calling a model: python3 -m unittest discover evals"""
import unittest

from run import request, score, score_runs


class ScoreTests(unittest.TestCase):
    EXPECTED = {"item_count": 1, "must_include": ["shrimp|prawn"], "must_not_include": ["pizza"], "kcal": None}

    def test_a_right_answer_has_no_problems(self):
        self.assertEqual(score(self.EXPECTED, [("Prawn tempura", 400)]), [])

    def test_each_thing_wrong_is_named(self):
        self.assertEqual(score(self.EXPECTED, [("Pizza", 900), ("rice", 200)]),
                         ["2 items, expected 1", "nothing named shrimp|prawn", "pizza listed"])

    def test_known_calories_are_scored_with_the_direction(self):
        expected = {"kcal": 1000}
        self.assertEqual(score(expected, [("rice", 1300)]), [])
        self.assertEqual(score(expected, [("rice", 1500)]), ["1500 kcal, 50% over 1000"])
        self.assertEqual(score(expected, [("rice", 800)]), ["800 kcal, 20% under 1000"])

    def test_a_share_is_scored_against_the_same_models_estimate_of_the_whole(self):
        expected = {"share": {"of": "all of it", "fraction": 0.25}}
        self.assertEqual(score(expected, [("lasagna", 700)], whole=2400), [])
        self.assertEqual(score(expected, [("lasagna", 2400)], whole=2400), ["2400 kcal is 100% of the whole (2400), expected 25%"])

    def test_one_odd_estimate_of_the_whole_doesnt_fail_a_right_share(self):
        expected = {"share": {"of": "all of it", "fraction": 0.5}}
        answers = [([("fries", 480)], 4670, None), ([("fries", 500)], 1000, None), ([("fries", 1000)], 900, None), ([], None, "timed out")]
        self.assertEqual(score_runs(expected, answers),
                         [[], [], ["1000 kcal is 100% of the whole (1000), expected 50%"], ["no answer: timed out"]])

    def test_a_case_with_notes_is_sent_as_a_correction(self):
        case = {"caption": None, "marked": True, "notes": ["a big slice"], "not_eaten": [{"name": "latte", "kcal": 150}],
                "first_estimate": {"items": [{"name": "quiche", "kcal": 500}]}}
        caption, revision, marked = request(case)
        self.assertEqual((caption, marked), (None, True))
        self.assertEqual((revision.items[0].name, revision.notes, revision.not_eaten[0].name), ("quiche", ("a big slice",), "latte"))
        self.assertEqual(request({"caption": "rice", "first_estimate": {"items": []}}), ("rice", None, False))


if __name__ == "__main__":
    unittest.main()
