"""Learned meal times: from 14 days of logged meals, "have you eaten?" follows when the user actually eats."""
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from tests.harness import Server
from tests.test_meal_prompts import WINDOWS, log_meal, prompts

# The 8th at 15:00 UTC (the harness's start); the history below runs from the 24th of November to the 7th of December.
FIRST_DAY = datetime(2026, 11, 24, tzinfo=timezone.utc)


def at(day: int, hhmm: str, zone=timezone.utc) -> datetime:
    """`hhmm` on the history's `day` (0 = the 24th of November), on the clock of `zone`."""
    h, m = map(int, hhmm.split(":"))
    d = (FIRST_DAY + timedelta(days=day)).date()
    return datetime(d.year, d.month, d.day, h, m, tzinfo=zone)


def log_history(s, token, days):
    """Each of `days` (0 = the 24th of November): breakfast at 08:00 and lunch at 12:00 plus 5 min a day (12:00 to
    13:05 over the 14 days); dinner at 19:00 only on the first three."""
    for day in days:
        log_meal(s, token, time=at(day, "08:00"))
        log_meal(s, token, time=at(day, f"{12 + day * 5 // 60}:{day * 5 % 60:02d}"))
        if day < 3:
            log_meal(s, token, time=at(day, "19:00"))


def own(windows):
    return [{**w, "learned": False} for w in windows]


class SwitchOverTests(unittest.TestCase):
    def test_onboarding_windows_until_fourteen_days_of_meals_then_learned_ones(self):
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            log_history(s, token, range(13))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1],
                             {"windows": WINDOWS, "current": own(WINDOWS), "history_days": 13})
            log_history(s, token, [13])
            # Breakfast always at 08:00: from 08:00, asking at 08:15. Lunch from 12:05 (the 10th percentile), asking at
            # 13:05, 15 min after 12:50 (by when lunch was eaten on three days in four). Dinner, logged on 3 days of 14,
            # isn't a habit yet: it keeps the user's own time.
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1], {
                "windows": WINDOWS,
                "current": [{"name": "breakfast", "start": "08:00", "end": "08:30", "learned": True},
                            {"name": "lunch", "start": "12:05", "end": "14:05", "learned": True},
                            {"name": "dinner", "start": "18:00", "end": "20:00", "learned": False}],
                "history_days": 14,
            })

    def test_prompts_follow_the_learned_times(self):
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            log_history(s, token, range(14))
            s.clock.now = datetime(2026, 12, 9, 7, 0, tzinfo=timezone.utc)
            while s.clock.now < datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc):
                s.coach.tick()
                s.clock.advance(minutes=5)
            # Breakfast at 08:15 (not the onboarding window's 08:00), lunch at 13:05; dinner, not learned, at 19:00.
            self.assertEqual([m["time"] for m in prompts(s, token)],
                             ["2026-12-09T08:15:00.000Z", "2026-12-09T13:05:00.000Z", "2026-12-09T19:00:00.000Z"])

    def test_no_meal_times_stays_no_prompts_whatever_the_history(self):
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": []}, token=token)
            log_history(s, token, range(14))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1],
                             {"windows": [], "current": [], "history_days": 14})
            s.clock.now = datetime(2026, 12, 9, 7, 0, tzinfo=timezone.utc)
            while s.clock.now < datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc):
                s.coach.tick()
                s.clock.advance(minutes=15)
            self.assertEqual(prompts(s, token), [])

    def test_before_onboarding_there_are_no_windows_to_learn_into(self):
        with Server() as s:
            token = s.pair()
            log_history(s, token, range(14))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1],
                             {"windows": None, "current": None, "history_days": 14})


class HistoryTests(unittest.TestCase):
    def history_days(self, logging):
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            logging(s, token)
            body = s.call("GET", "/settings/meal-windows", token=token)[1]
            return body["history_days"], any(w["learned"] for w in body["current"])

    def test_a_deleted_meal_isnt_history(self):
        def one_day_deleted(s, token):
            log_history(s, token, range(13))
            meal = log_meal(s, token, time=at(13, "12:30"))
            s.call("DELETE", f"/meals/{meal['id']}", token=token)
        self.assertEqual(self.history_days(one_day_deleted), (13, False))

    def test_only_the_last_four_weeks_count(self):
        def first_day_long_ago(s, token):
            log_meal(s, token, time=at(-15, "12:30"))  # the 9th of November: 29 days before the 8th of December
            log_history(s, token, range(13))
        self.assertEqual(self.history_days(first_day_long_ago), (13, False))

    def test_a_habit_outside_every_window_gets_its_own(self):
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            for day in range(14):
                log_meal(s, token, time=at(day, "12:30"))
                log_meal(s, token, time=at(day, "22:00"))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1]["current"], [
                {"name": "breakfast", "start": "07:00", "end": "09:00", "learned": False},
                {"name": "lunch", "start": "12:30", "end": "13:00", "learned": True},
                {"name": "dinner", "start": "18:00", "end": "20:00", "learned": False},
                {"name": "late meal", "start": "22:00", "end": "22:30", "learned": True},
            ])


class TravelTests(unittest.TestCase):
    def test_meal_times_are_learned_on_the_clock_where_each_meal_was_eaten(self):
        # Lunch at 12:30 every day, a week in New York and a week in Chicago: an hour apart in UTC, the same lunch.
        new_york, chicago = ZoneInfo("America/New_York"), ZoneInfo("America/Chicago")
        with Server(start=datetime(2026, 12, 9, 17, 0, tzinfo=timezone.utc)) as s:  # 11:00 in Chicago
            token = s.pair()
            s.call("POST", "/samples", {"zone": "America/Chicago", "samples": []}, token=token)
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            for day in range(14):
                zone = new_york if day < 7 else chicago
                log_meal(s, token, zone=zone.key, time=at(day, "12:30", zone))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1]["current"], [
                {"name": "breakfast", "start": "07:00", "end": "09:00", "learned": False},
                {"name": "lunch", "start": "12:30", "end": "13:00", "learned": True},
                {"name": "dinner", "start": "18:00", "end": "20:00", "learned": False},
            ])
            # In the phone's zone now: 12:45 in Chicago.
            while s.clock.now < datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc):
                s.coach.tick()
                s.clock.advance(minutes=5)
            self.assertEqual([m["time"] for m in prompts(s, token, "America/Chicago")], ["2026-12-09T18:45:00.000Z"])


if __name__ == "__main__":
    unittest.main()
