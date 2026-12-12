"""Reminders: what the user has to do later lives in the app, not in their head. The server schedules each one from
the data, notifies once when it is due, and lists it on Home until the user marks it done."""
import unittest

from tests.test_missed_meals import LUNCH_RISE, MissedMealDay, utc

REVIEW = {"id": "missed-meal-review", "title": "Check missed-meal detection",
          "body": "Three days of missed-meal prompts so far. Export your glucose as a CSV from the Lingo app, put it "
                  "in data/raw/cgm on the Mac, and ask Claude to review how well the prompts matched your meals.",
          "due": "2026-12-11T15:00:00+00:00"}


class MissedMealReviewTests(MissedMealDay):
    def reminders(self):
        return self.api.ok("GET", "/reminders?zone=UTC")["reminders"]

    def sent(self, kind="reminder"):
        notes = []
        for day in (8, 9, 10, 11, 12):
            notes += self.api.ok("GET", f"/notifications?zone=UTC&date=2026-12-{day:02d}")["notifications"]
        return [(m["title"], m["body"], m["screen"]) for m in notes if m["kind"] == kind]

    def advance_to(self, when):
        while self.s.clock.now < when:
            self.s.clock.advance(minutes=30)
            self.s.coach.tick()

    def test_nothing_to_remind_before_the_first_missed_meal_prompt(self):
        self.advance_to(utc(15, day=12))
        self.assertEqual(self.reminders(), [])
        self.assertEqual(self.sent(), [])

    def test_the_review_is_due_three_days_after_the_first_prompt_and_notifies_once(self):
        self.glucose(utc(11), LUNCH_RISE)  # the first prompt goes at 15:00 on the 8th
        self.advance_to(utc(14, 30, day=11))
        self.assertEqual(self.reminders(), [])
        self.advance_to(utc(20, day=11))
        self.assertEqual(self.reminders(), [REVIEW])
        self.assertEqual(self.sent(), [(REVIEW["title"], REVIEW["body"], "home")])

    def test_done_takes_it_off_the_list_for_good(self):
        self.glucose(utc(11), LUNCH_RISE)
        self.advance_to(utc(16, day=11))
        self.assertEqual(self.api.ok("POST", "/reminders/missed-meal-review/done"), {"done": "missed-meal-review"})
        self.advance_to(utc(16, day=12))
        self.assertEqual(self.reminders(), [])
        self.assertEqual(len(self.sent()), 1)

    def test_a_reminder_due_while_asleep_waits_for_waking(self):
        self.glucose(utc(11), LUNCH_RISE)
        # Asleep 13:00-21:00 (UTC) from then on: the review falls due at 15:00 on the 11th, mid-sleep.
        self.api.ok("PUT", "/settings/sleep", {"bedtime": "13:00", "wake": "21:00"})
        self.advance_to(utc(20, 30, day=11))
        self.assertEqual(self.sent(), [])
        self.advance_to(utc(21, 30, day=11))
        self.assertEqual([t for t, _, _ in self.sent()], [REVIEW["title"]])

    def test_marking_an_unknown_reminder_done_is_404(self):
        self.assertEqual(self.s.call("POST", "/reminders/nope/done", {}, token=self.api.token)[0], 404)


if __name__ == "__main__":
    unittest.main()
