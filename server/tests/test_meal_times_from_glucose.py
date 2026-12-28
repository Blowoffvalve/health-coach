"""Meal times learned from glucose too: a rise no logged meal explains is a time the user ate."""
import random
import time as stopwatch
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from coach import engine
from tests.harness import Server, sample
from tests.test_learned_meal_times import at, own
from tests.test_meal_prompts import WINDOWS, prompts
from tests.test_meals import Api
from tests.test_missed_meals import LUNCH_RISE, curve


class MealTimesFromGlucose(unittest.TestCase):
    """The history runs from the 24th of November (day 0) to the 7th of December (day 13); it is the 8th, 15:00 UTC."""

    def setUp(self):
        self.s = self.enterContext(Server())
        self.api = Api(self, self.s)
        self.api.ok("PUT", "/settings/meal-windows", {"windows": WINDOWS, "zone": "UTC"})

    def upload(self, *samples):
        self.api.ok("POST", "/samples", {"zone": "UTC", "samples": list(samples)})

    def rise(self, start, offset=0):
        """Glucose that starts rising at `start`, stamped by the phone as `offset` seconds from UTC."""
        self.upload(*[{**r, "start_offset": offset} for r in curve(start - timedelta(hours=1), LUNCH_RISE)])

    def settings(self):
        return self.api.ok("GET", "/settings/meal-windows")

    def learned(self):
        """Each learned window's name, when it asks, and whether glucose had a part in it."""
        return [(w["name"], w["ask"], w["from_glucose"]) for w in self.settings()["current"] if w["learned"]]


class LearningTests(MealTimesFromGlucose):
    def test_with_few_meals_logged_the_prompt_follows_the_rises(self):
        self.api.meal(time=at(0, "15:00"), zone="UTC")
        for day in range(1, 14):
            self.rise(at(day, "15:00"))
        settings = self.settings()
        self.assertEqual((settings["history_days"], settings["eaten_days"]), (1, 14))
        self.assertEqual(self.learned(), [("lunch", "15:15", True)])
        self.s.clock.now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
        while self.s.clock.now < datetime(2026, 12, 9, 17, 0, tzinfo=timezone.utc):
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)
        self.assertEqual([m["time"] for m in prompts(self.s, self.api.token)], ["2026-12-09T15:15:00.000Z"])

    def test_a_meal_also_seen_as_a_rise_counts_once(self):
        for day in range(14):
            self.api.meal(time=at(day, "12:00"), zone="UTC")
            self.rise(at(day, "12:20"))
        # As from the meals alone: 12:15 is 15 min after them, not after the rises.
        self.assertEqual(self.settings()["eaten_days"], 14)
        self.assertEqual(self.learned(), [("lunch", "12:15", False)])

    def test_a_time_learned_from_meals_alone_doesnt_say_glucose(self):
        for day in range(14):
            self.api.meal(time=at(day, "08:00"), zone="UTC")
            self.rise(at(day, "15:00"))
        self.assertEqual(self.learned(), [("breakfast", "08:15", False), ("lunch", "15:15", True)])

    def test_scattered_rises_leave_the_users_own_times(self):
        for day in range(14):
            self.rise(at(day, f"{8 + day:02d}:00"))
        settings = self.settings()
        self.assertEqual((settings["eaten_days"], settings["current"]),
                         (14, own(WINDOWS)))

    def test_no_prompts_stays_no_prompts(self):
        self.api.ok("PUT", "/settings/meal-windows", {"windows": []})
        for day in range(14):
            self.rise(at(day, "15:00"))
        self.assertEqual(self.settings()["current"], [])

    def test_rises_dont_count_while_glucose_is_switched_off(self):
        for day in range(14):
            self.rise(at(day, "15:00"))
        self.api.ok("PUT", "/settings/modules", {"glucose": False})
        self.assertEqual((self.settings()["eaten_days"], self.learned()), (0, []))


class NotAMealTests(MealTimesFromGlucose):
    """14 days of rises at 15:00 that would move lunch there, but for what else was going on."""

    def rises(self, around):
        for day in range(14):
            around(day)
            self.rise(at(day, "15:00"))
        return self.settings()["eaten_days"], self.learned()

    def exercise(self, start, end):
        return lambda day: self.upload(sample("exercise", f"ex-{day}", at(day, start), at(day, end), offset=0, exercise_type=79))

    def test_a_rise_during_just_before_or_soon_after_a_workout(self):
        for start, end in (("14:45", "15:30"), ("15:30", "16:00"), ("13:30", "14:00")):
            with self.subTest(start=start), Server() as s:
                self.s, self.api = s, Api(self, s)
                self.api.ok("PUT", "/settings/meal-windows", {"windows": WINDOWS, "zone": "UTC"})
                self.assertEqual(self.rises(self.exercise(start, end)), (0, []))

    def test_a_workout_well_before_or_after_changes_nothing(self):
        for start, end in (("15:35", "16:00"), ("13:00", "13:55")):
            with self.subTest(start=start), Server() as s:
                self.s, self.api = s, Api(self, s)
                self.api.ok("PUT", "/settings/meal-windows", {"windows": WINDOWS, "zone": "UTC"})
                self.assertEqual(self.rises(self.exercise(start, end)), (14, [("lunch", "15:15", True)]))

    def test_a_rise_during_sleep(self):
        self.assertEqual(self.rises(lambda day: self.upload(
            sample("sleep", f"nap-{day}", at(day, "14:00"), at(day, "16:00"), offset=0, stages=[]))), (0, []))

    def test_a_rise_answered_i_didnt_eat(self):
        self.assertEqual(self.rises(lambda day: self.api.ok(
            "POST", "/rises/declined", {"start": at(day, "15:00").isoformat()})), (0, []))


class ZoneTests(MealTimesFromGlucose):
    def night(self, day, zone):
        """A night's sleep that ends at 07:00 on the clock of `zone`."""
        end = at(day, "07:00", zone)
        self.upload(sample("sleep", f"night-{day}", end - timedelta(hours=8), end,
                           offset=int(end.utcoffset().total_seconds()), stages=[]))

    def test_a_rise_is_read_on_the_clock_of_the_records_around_it(self):
        # Lunch at 13:00 where the user is: a week in New York, then one in Los Angeles. The phone stamps every
        # reading as Los Angeles, where it was when it sent them; the nights say where they were.
        for day in range(14):
            zone = ZoneInfo("America/New_York" if day < 7 else "America/Los_Angeles")
            self.night(day, zone)
            self.rise(at(day, "13:00", zone), offset=-8 * 3600)
        self.assertEqual(self.learned(), [("lunch", "13:15", True)])

    def test_with_nothing_else_to_go_by_the_readings_own_zone_counts(self):
        for day in range(14):
            self.rise(at(day, "13:00", ZoneInfo("America/New_York")), offset=-5 * 3600)
        self.assertEqual(self.learned(), [("lunch", "13:15", True)])


class RuleTests(unittest.TestCase):
    OWN = (engine.MealWindow("lunch", *(datetime(2026, 1, 1, h).time() for h in (12, 14))),)

    def test_rises_need_a_more_regular_time_than_logged_meals_do(self):
        # 5 of 14 days at 13:00, the others far apart: more than a third of the days, less than 40%.
        times = [at(day, "13:00") for day in range(5)] + [at(day, f"{day + 10 - (12 if day > 7 else 0):02d}:00")
                                                          for day in range(5, 14)]
        self.assertEqual([w.learned for w in engine.learn_meal_windows(self.OWN, times) if w.name == "lunch"], [True])
        self.assertEqual(engine.learn_meal_windows(self.OWN, (), times), self.OWN)

    def test_a_lunch_that_moves_about_isnt_split_into_several(self):
        # Rises at 11:30 on 5 days and 13:30 on 9: one lunch, around 13:30, not one window for each.
        times = [at(day, "11:30" if day < 5 else "13:30") for day in range(14)]
        self.assertEqual(len(engine.learn_meal_windows(self.OWN, times)), 2)
        self.assertEqual([(w.name, f"{w.asks_at():%H:%M}") for w in engine.learn_meal_windows(self.OWN, (), times)],
                         [("lunch", "13:45")])

    def test_four_weeks_of_readings_are_searched_quickly(self):
        # Every minute's tick does it. It took 0.8 s when each reading was compared with every one before it.
        noise = random.Random(1)
        readings = [engine.GlucoseReading(at(0, "00:00") + timedelta(minutes=5 * n), 105 + noise.random() * 8, "x")
                    for n in range(28 * 288)]
        began = stopwatch.process_time()
        engine.find_rises(readings)
        self.assertLess(stopwatch.process_time() - began, 0.4)


if __name__ == "__main__":
    unittest.main()
