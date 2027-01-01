"""Once a night has ended, the first sign that the user is up (100 steps, say) sends what was waiting for the morning,
without the 80 minutes other prompts leave for another piece of the night to arrive."""
import unittest
from datetime import timedelta

from coach.schema import utc_text
from tests.harness import steps
from tests.test_missed_meals import LUNCH_RISE, MissedMealDay, utc
from tests.test_sleep_quiet import SLEEP, session, upload
from tests.test_weekly_report import MONDAY, WeeklyReport
from tests.test_weekly_report import utc as on


class FirstSignTests(MissedMealDay):
    def kinds(self, *days):
        return [(m["kind"], m["time"][11:16]) for d in days for m in self.api.ok(
            "GET", f"/notifications?zone=UTC&date=2026-12-{d:02d}")["notifications"]]

    def run_until(self, until):
        while self.s.clock.now < until:
            self.s.clock.advance(minutes=5)
            self.s.coach.tick()

    def test_did_you_eat_goes_as_soon_as_the_user_is_up(self):
        self.s.clock.now = utc(14, 30)
        # Asleep 13:00-14:30; lunch's rise arrives at 14:35, before any steps.
        upload(self.s, self.api.token, session("nap", utc(13), utc(14, 30)))
        self.run_until(utc(14, 35))
        self.glucose(utc(11), LUNCH_RISE)
        self.assertEqual(self.sent(), [])
        self.run_until(utc(14, 50))
        upload(self.s, self.api.token, steps("up", utc(14, 35), 300, offset=0))
        self.assertEqual(self.kinds(8), [("missed_meal", "14:50")])

    def test_a_reminder_that_came_due_in_the_night_goes_as_soon_as_the_user_is_up(self):
        self.s.coach.circle(1).data.add("to_do", id="check", title="Check", body="Check", due_utc=utc_text(utc(15, day=11)))
        self.s.clock.now = utc(14, 50, day=11)
        upload(self.s, self.api.token, session("night", utc(8, day=11), utc(15, 10, day=11)))
        self.run_until(utc(15, 30, day=11))
        self.assertEqual([k for k in self.kinds(11) if k[0] == "reminder"], [])
        upload(self.s, self.api.token, steps("up", utc(15, 15, day=11), 300, offset=0))
        self.assertEqual([k for k in self.kinds(11) if k[0] == "reminder"], [("reminder", "15:30")])


class MealPromptAfterWakingTests(MissedMealDay):
    """Breakfast is 08:00-10:00, so its prompt goes at 09:00. The set night is 23:00-07:00; this one ran late."""

    def setUp(self):
        super().setUp()
        self.s.clock.now = utc(6)
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.api.ok("PUT", "/settings/meal-windows", {"windows": [{"name": "breakfast", "start": "08:00", "end": "10:00"}]})

    def run_until(self, until):
        while self.s.clock.now < until:
            self.s.clock.advance(minutes=5)
            self.s.coach.tick()

    def meal_prompts(self):
        return [m["time"][11:16] for m in self.api.ok("GET", "/notifications?zone=UTC&date=2026-12-08")["notifications"]
                if m["kind"] == "meal_prompt"]

    def test_have_you_eaten_goes_at_its_time_soon_after_waking(self):
        self.run_until(utc(8, 40))
        upload(self.s, self.api.token, session("night", utc(1), utc(8, 30)), steps("up", utc(8, 32), 300, minutes=5, offset=0))
        self.assertEqual(self.meal_prompts(), [])  # up, but breakfast's prompt is at 09:00
        self.run_until(utc(11))
        self.assertEqual(self.meal_prompts(), ["09:00"])

    def test_sleeping_through_its_time_waking_doesnt_bring_it(self):
        self.run_until(utc(8, 40))
        upload(self.s, self.api.token, session("night", utc(1), utc(9, 10)))
        self.run_until(utc(9, 20))
        upload(self.s, self.api.token, steps("up", utc(9, 12), 300, minutes=5, offset=0))
        self.run_until(utc(11))
        self.assertEqual(self.meal_prompts(), [])


class FirstSignOnMondayTests(WeeklyReport):
    def test_the_weekly_report_goes_as_soon_as_the_user_is_up(self):
        self.run_until(on(MONDAY, 7, 25))
        upload(self.s, self.token, session("sunday", on(MONDAY) - timedelta(hours=1), on(MONDAY, 7)),
               steps("up", on(MONDAY, 7, 5), 300, offset=0))
        self.run_until(on(MONDAY, 9))
        self.assertEqual([time for time, *_ in self.reports()], ["2026-12-14T07:25:00.000Z"])


if __name__ == "__main__":
    unittest.main()
