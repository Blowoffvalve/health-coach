"""Once a night has ended, the first sign that the user is up (100 steps, say) sends what was waiting for the morning,
without the 80 minutes other prompts leave for another piece of the night to arrive."""
import unittest
from datetime import timedelta

from tests.harness import steps
from tests.test_missed_meals import LUNCH_RISE, MissedMealDay, utc
from tests.test_sleep_quiet import session, upload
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
        self.glucose(utc(11), LUNCH_RISE)  # its prompt, at 15:00 on the 8th, makes the review due at 15:00 on the 11th
        self.s.clock.now = utc(14, 50, day=11)
        upload(self.s, self.api.token, session("night", utc(8, day=11), utc(15, 10, day=11)))
        self.run_until(utc(15, 30, day=11))
        self.assertEqual([k for k in self.kinds(11) if k[0] == "reminder"], [])
        upload(self.s, self.api.token, steps("up", utc(15, 15, day=11), 300, offset=0))
        self.assertEqual([k for k in self.kinds(11) if k[0] == "reminder"], [("reminder", "15:30")])


class FirstSignOnMondayTests(WeeklyReport):
    def test_the_weekly_report_goes_as_soon_as_the_user_is_up(self):
        self.run_until(on(MONDAY, 7, 25))
        upload(self.s, self.token, session("sunday", on(MONDAY) - timedelta(hours=1), on(MONDAY, 7)),
               steps("up", on(MONDAY, 7, 5), 300, offset=0))
        self.run_until(on(MONDAY, 9))
        self.assertEqual([time for time, *_ in self.reports()], ["2026-12-14T07:25:00.000Z"])


if __name__ == "__main__":
    unittest.main()
