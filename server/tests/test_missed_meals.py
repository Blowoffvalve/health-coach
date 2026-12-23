"""Missed meals: a rise in the (delayed, 5-minute, 55-200 clipped) glucose with no meal logged near it asks "did you
eat around 12:00?"; the user answers by logging a meal (the same as an earlier one, a photo, or a few words) or "no"."""
import unittest
from datetime import datetime, timedelta, timezone

from coach.model import MealItem
from tests.harness import LINGO, Server, sample, steps
from tests.test_meals import PHOTO, Api


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def curve(start, values, source=LINGO):
    """Glucose samples every 5 min from `start`, one per value, as Lingo sends them through Health Connect."""
    return [sample("blood_glucose", f"bg-{source}-{(start + timedelta(minutes=5 * n)).isoformat()}",
                   start + timedelta(minutes=5 * n), source=source, offset=0, mg_dl=float(v))
            for n, v in enumerate(values)]


def flat(n, value=95):
    return [value] * n


# 95 from 11:00 to 12:00, then up 10 every 5 min to 165 at 12:35, and back down by 13:30. It crosses 30 above its
# baseline at 12:15; the baseline's last reading, 12:00, is when the rise started.
LUNCH_RISE = flat(13) + [105, 115, 125, 140, 155, 160, 165, 160, 150, 140, 130, 120, 110, 100, 95, 95, 95]


class MissedMealDay(unittest.TestCase):
    """The phone's zone is UTC. The clock starts at 15:00, about 3 h after the glucose it is shown."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(15)))
        self.api = Api(self, self.s)

    def glucose(self, start, values, source=LINGO):
        self.api.ok("POST", "/samples", {"zone": "UTC", "samples": curve(start, values, source)})

    def sent(self):
        """The day's missed-meal prompts as (title, body, screen)."""
        return [(m["title"], m["body"], m["screen"]) for m in self.api.ok(
            "GET", "/notifications?zone=UTC&date=2026-12-08")["notifications"] if m["kind"] == "missed_meal"]


class DetectionTests(MissedMealDay):
    def test_a_rise_with_no_meal_logged_asks_whether_the_user_ate_when_it_started(self):
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual(self.sent(), [(
            "Did you eat around 12:00?",
            "Your glucose started rising then. If you ate, tap to log it: the same as an earlier meal, a photo, "
            "or a few words about what it was.",
            "missed_meal")])

    def test_no_prompt_when_a_meal_is_logged_near_the_rise_start(self):
        # Eaten 11:15 (45 min before the rise showed) or 12:20 (logged a little late): either explains it.
        for eaten in (utc(11, 15), utc(12, 20)):
            with self.subTest(eaten=eaten), Server(start=utc(15)) as s:
                self.s, self.api = s, Api(self, s)
                self.api.meal(time=eaten, zone="UTC")
                self.glucose(utc(11), LUNCH_RISE)
                self.assertEqual(self.sent(), [])

    def test_a_meal_well_before_or_after_the_rise_doesnt_explain_it(self):
        for eaten in (utc(10, 15), utc(12, 45)):
            with self.subTest(eaten=eaten), Server(start=utc(15)) as s:
                self.s, self.api = s, Api(self, s)
                self.api.meal(time=eaten, zone="UTC")
                self.glucose(utc(11), LUNCH_RISE)
                self.assertEqual([t for t, _, _ in self.sent()], ["Did you eat around 12:00?"])

    def test_a_deleted_meal_doesnt_explain_a_rise(self):
        meal = self.api.meal(time=utc(11, 45), zone="UTC")["meal"]
        self.api.ok("DELETE", f"/meals/{meal['id']}?zone=UTC")
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual(len(self.sent()), 1)

    def test_climbing_out_of_a_compression_low_is_not_a_meal(self):
        # Lying on the sensor: clipped at 55 for half an hour, then back to 95, where it was before: 40 up, but no meal.
        self.glucose(utc(11), flat(6) + flat(6, 55) + [70, 85, 95] + flat(10))
        self.assertEqual(self.sent(), [])

    def test_climbing_out_of_a_compression_low_is_not_a_meal_when_the_usual_level_is_higher(self):
        # Fasting at 108: down to 55 for half an hour, back to 108. 53 up from the floor of 70, but no higher than before.
        self.glucose(utc(11), flat(6, 108) + flat(6, 55) + [80, 108] + flat(10, 108))
        self.assertEqual(self.sent(), [])

    def test_a_rise_from_noisy_readings_starts_where_the_climb_does(self):
        # Sensor noise of a few mg/dL: a 94 at 11:30 among 95-97 doesn't move the start back half an hour.
        noisy = [96, 95, 97, 96, 95, 97, 94, 96, 95, 97, 96, 95, 96]
        self.glucose(utc(11), noisy + LUNCH_RISE[13:])
        self.assertEqual([t for t, _, _ in self.sent()], ["Did you eat around 12:00?"])

    def test_a_meal_logged_just_after_a_noisy_rise_starts_explains_it(self):
        self.api.meal(time=utc(12, 5), zone="UTC")
        self.glucose(utc(11), [96, 95, 97, 96, 95, 97, 94, 96, 95, 97, 96, 95, 96] + LUNCH_RISE[13:])
        self.assertEqual(self.sent(), [])

    def test_a_slow_drift_is_not_a_meal(self):
        # Up 2 every 5 min: 40 in 100 min, but never 30 within an hour.
        self.glucose(utc(11), [90 + 2 * n for n in range(21)])
        self.assertEqual(self.sent(), [])

    def test_a_rise_clipped_at_200_still_counts(self):
        self.glucose(utc(11), flat(13, 160) + [175, 190, 200, 200, 200, 200, 190, 175, 160])
        self.assertEqual([t for t, _, _ in self.sent()], ["Did you eat around 12:00?"])

    def test_a_gap_in_the_readings_is_not_a_rise(self):
        # Sensor off from 11:30 to 13:00 (a warm-up): 95 before, 140 after. Nothing within the hour to rise from.
        self.glucose(utc(11), flat(7))
        self.glucose(utc(13), flat(6, 140))
        self.assertEqual(self.sent(), [])

    def test_the_prompt_names_the_rise_in_the_phones_zone(self):
        self.api.ok("POST", "/samples", {"zone": "America/Chicago", "samples": curve(utc(11), LUNCH_RISE)})
        self.assertEqual([t for t, _, _ in self.sent()], ["Did you eat around 06:00?"])


class OnePromptTests(MissedMealDay):
    def test_a_rise_is_asked_about_once_however_often_the_engine_runs_or_readings_arrive(self):
        self.glucose(utc(11), LUNCH_RISE[:20])
        for _ in range(12):
            self.s.clock.advance(minutes=5)
            self.s.coach.tick()
        # The rest of the curve, and a reading backfilled into the baseline, arrive later.
        self.glucose(utc(11), LUNCH_RISE)
        self.glucose(utc(11, 55), [94])
        self.assertEqual(len(self.sent()), 1)

    def test_two_rises_in_one_batch_send_one_prompt_for_the_newer(self):
        # Breakfast at 08:00 and lunch at 12:00 arrive together after the phone was offline.
        self.glucose(utc(7), flat(13) + LUNCH_RISE[13:] + flat(18) + LUNCH_RISE)
        self.assertEqual([t for t, _, _ in self.sent()], ["Did you eat around 12:00?"])

    def test_a_later_rise_gets_its_own_prompt(self):
        self.glucose(utc(7), flat(13) + LUNCH_RISE[13:])
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual([t for t, _, _ in self.sent()], ["Did you eat around 08:00?", "Did you eat around 12:00?"])

    def test_a_rise_older_than_12_hours_is_not_asked_about(self):
        self.s.clock.now = utc(12, 30, day=9)
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual(self.sent(), [])

    def test_a_rise_found_while_asleep_waits_for_waking(self):
        # Usual night 22:00-07:00. An evening snack at 21:00 shows up at midnight, when the user is asleep.
        self.api.ok("PUT", "/settings/sleep", {"bedtime": "22:00", "wake": "07:00"})
        self.s.clock.now = utc(0, day=9)
        self.glucose(utc(20), LUNCH_RISE)
        self.assertEqual(self.sent(), [])
        # Up at 07:00: 300 steps. The prompt goes then.
        self.s.clock.now = utc(7, 20, day=9)
        self.api.ok("POST", "/samples", {"zone": "UTC", "samples": [steps("s1", utc(7, 0, day=9), 300, offset=0)]})
        notes = self.api.ok("GET", "/notifications?zone=UTC&date=2026-12-09")["notifications"]
        self.assertEqual([m["title"] for m in notes if m["kind"] == "missed_meal"], ["Did you eat around 21:00?"])

    def test_no_prompt_for_a_rise_inside_a_sleep_session(self):
        # A rise at 03:00, inside a night Fitbit recorded from 23:00 to 07:00: not a meal.
        self.s.clock.now = utc(9, day=9)
        self.api.ok("POST", "/samples", {"zone": "UTC", "samples": [
            sample("sleep", "night", utc(23), utc(7, day=9), offset=0, stages=[])]})
        self.glucose(utc(2, day=9), LUNCH_RISE)
        notes = self.api.ok("GET", "/notifications?zone=UTC&date=2026-12-09")["notifications"]
        self.assertEqual([m for m in notes if m["kind"] == "missed_meal"], [])


class AnswerTests(MissedMealDay):
    def test_open_rises_are_listed_newest_first_in_the_asked_zone(self):
        self.glucose(utc(7), flat(13) + LUNCH_RISE[13:] + flat(18) + LUNCH_RISE)
        self.assertEqual(self.api.ok("GET", "/rises?zone=America/Chicago"), {"rises": [
            {"start": "2026-12-08T06:00:00-06:00", "baseline_mg_dl": 95.0, "peak_mg_dl": 165.0},
            {"start": "2026-12-08T02:00:00-06:00", "baseline_mg_dl": 95.0, "peak_mg_dl": 165.0},
        ]})

    def test_no_is_stored_and_that_rise_is_not_asked_about_again(self):
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual(self.api.ok("POST", "/rises/declined", {"start": "2026-12-08T12:00:00Z"}),
                         {"declined": "2026-12-08T12:00:00+00:00"})
        self.assertEqual(self.api.ok("GET", "/rises?zone=UTC"), {"rises": []})
        # Lingo rewrites two readings, which moves the start to 12:10: the same rise, still answered.
        self.glucose(utc(12, 5), [96, 95])
        self.assertEqual(self.api.ok("GET", "/rises?zone=UTC"), {"rises": []})
        self.assertEqual(len(self.sent()), 1)

    def test_no_before_the_prompt_goes_out_means_no_prompt(self):
        # The user, looking at the app while asleep hours were quiet, already said no.
        self.api.ok("POST", "/rises/declined", {"start": "2026-12-08T12:05:00Z"})
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual(self.sent(), [])

    def test_no_for_one_rise_leaves_the_others(self):
        self.glucose(utc(7), flat(13) + LUNCH_RISE[13:] + flat(18) + LUNCH_RISE)
        self.api.ok("POST", "/rises/declined", {"start": "2026-12-08T12:00:00Z"})
        self.assertEqual([r["start"] for r in self.api.ok("GET", "/rises?zone=UTC")["rises"]],
                         ["2026-12-08T08:00:00+00:00"])

    def test_saying_no_twice_is_fine(self):
        for _ in range(2):
            self.api.ok("POST", "/rises/declined", {"start": "2026-12-08T12:00:00Z"})

    def test_a_bad_answer_is_refused(self):
        for body in ({}, {"start": "noon"}, {"start": "2026-12-08T12:00:00"}, {"start": "2026-12-08T16:00:00Z"}):
            with self.subTest(body):
                self.assertEqual(self.s.call("POST", "/rises/declined", body, token=self.api.token)[0], 400)


class SameAgainTests(MissedMealDay):
    def meal(self, caption, time, items=None):
        if items:
            self.s.model.items = [MealItem(n, k) for n, k in items]
        return self.api.ok("POST", "/meals", {"photo": PHOTO, "caption": caption, "zone": "UTC",
                                              "time": time.isoformat()})["meal"]

    def test_recent_meals_are_distinct_and_newest_first_up_to_six(self):
        eaten = []
        for n in range(8):
            eaten.append(self.meal(f"meal {n}", utc(1 + n, day=7), [(f"dish {n}", 100 + n)]))
        # The same plate again (same dishes, names in another case and order) shows once, as its newest.
        self.meal("egusi", utc(9, day=7), [("Egusi soup", 650), ("Eba", 700)])
        again = self.meal("egusi again", utc(10, day=7), [("eba", 720), ("egusi soup", 600)])
        recent = self.api.ok("GET", "/meals/recent")["meals"]
        self.assertEqual([m["caption"] for m in recent],
                         ["egusi again", "meal 7", "meal 6", "meal 5", "meal 4", "meal 3"])
        self.assertEqual(recent[0], {k: v for k, v in again.items() if k != "estimate_ms"})

    def test_deleted_meals_and_meals_over_30_days_old_are_not_offered(self):
        self.s.clock.now = utc(15, day=9)
        old = self.meal("old", utc(14, day=8) - timedelta(days=30))
        gone = self.meal("gone", utc(9), [("toast", 200)])
        self.api.ok("DELETE", f"/meals/{gone['id']}?zone=UTC")
        self.assertEqual(old["caption"], "old")
        self.assertEqual(self.api.ok("GET", "/meals/recent"), {"meals": []})

    def test_same_again_logs_a_copy_at_the_rise_start_without_calling_the_model(self):
        lunch = self.meal("jollof and chicken", utc(13, day=7), [("jollof rice", 600), ("chicken", 300)])
        self.api.ok("PUT", f"/meals/{lunch['id']}", {"total_kcal": 950, "zone": "UTC"})
        self.glucose(utc(11), LUNCH_RISE)
        seen = len(self.s.model.seen)
        answer = self.api.ok("POST", "/meals", {"id": "phone-1", "same_as": lunch["id"], "zone": "UTC",
                                                "time": "2026-12-08T12:00:00+00:00"})
        self.assertEqual(answer["meal"], {"id": "phone-1", "time": "2026-12-08T12:00:00+00:00",
                                          "caption": "jollof and chicken",
                                          "items": [{"name": "jollof rice", "kcal": 600},
                                                    {"name": "chicken", "kcal": 300}],
                                          "total_kcal": 950, "notes": [], "not_eaten": []})
        self.assertEqual(len(self.s.model.seen), seen)
        self.assertEqual(answer["budget"]["eaten"], 950)
        # The rise is answered.
        self.assertEqual(self.api.ok("GET", "/rises?zone=UTC"), {"rises": []})
        # Sent again (the phone retrying), it is stored once.
        self.api.ok("POST", "/meals", {"id": "phone-1", "same_as": lunch["id"], "zone": "UTC",
                                       "time": "2026-12-08T12:00:00+00:00"})
        self.assertEqual(len(self.api.ok("GET", "/meals?zone=UTC")["meals"]), 1)

    def test_same_again_as_a_meal_that_is_gone_is_refused(self):
        gone = self.meal("toast", utc(9))
        self.api.ok("DELETE", f"/meals/{gone['id']}?zone=UTC")
        for same_as in (gone["id"], "nope", 7):
            with self.subTest(same_as):
                status, _ = self.s.call("POST", "/meals", {"same_as": same_as, "zone": "UTC"}, token=self.api.token)
                self.assertEqual(status, 400 if same_as == 7 else 404)

    def test_a_meal_described_in_words_answers_the_rise(self):
        self.glucose(utc(11), LUNCH_RISE)
        self.api.ok("POST", "/meals", {"caption": "a plate of efo riro with semo", "zone": "UTC",
                                       "time": "2026-12-08T12:00:00+00:00"})
        self.assertEqual(self.api.ok("GET", "/rises?zone=UTC"), {"rises": []})


if __name__ == "__main__":
    unittest.main()
