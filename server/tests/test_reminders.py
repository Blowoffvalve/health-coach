"""To-dos (reminders, in the API): what owners have to do later lives in the app, not in their head. The server notifies once when one is
due, and lists it on Home until they mark it done. Chores for running the server are none (#219)."""
import unittest

from coach.schema import utc_text
from tests.test_missed_meals import LUNCH_RISE, MissedMealDay, utc

CHECK = {"id": "check", "title": "Check your birth year", "body": "Is it right?", "due": "2026-12-11T15:00:00+00:00"}


class ReminderTests(MissedMealDay):
    def schedule(self):
        self.s.coach.circle(1).data.add("to_do", id=CHECK["id"], title=CHECK["title"], body=CHECK["body"], due_utc=utc_text(utc(15, day=11)))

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

    def test_missed_meal_prompts_make_no_to_do(self):
        self.glucose(utc(11), LUNCH_RISE)
        self.advance_to(utc(20, day=12))
        self.assertEqual(len(self.sent("missed_meal")), 1)
        self.assertEqual(self.reminders(), [])
        self.assertEqual(self.sent(), [])

    def test_it_shows_from_when_it_is_due_and_notifies_once(self):
        self.schedule()
        self.advance_to(utc(14, 30, day=11))
        self.assertEqual(self.reminders(), [])
        self.advance_to(utc(20, day=11))
        self.assertEqual(self.reminders(), [CHECK])
        self.assertEqual(self.sent(), [(CHECK["title"], CHECK["body"], "home")])

    def test_done_takes_it_off_the_list_for_good(self):
        self.schedule()
        self.advance_to(utc(16, day=11))
        self.assertEqual(self.api.ok("POST", "/reminders/check/done"), {"done": "check"})
        self.advance_to(utc(16, day=12))
        self.assertEqual(self.reminders(), [])
        self.assertEqual(len(self.sent()), 1)

    def test_a_reminder_due_while_asleep_waits_for_waking(self):
        self.schedule()
        # Asleep 13:00-21:00 (UTC) from then on: it falls due at 15:00 on the 11th, mid-sleep.
        self.api.ok("PUT", "/settings/sleep", {"bedtime": "13:00", "wake": "21:00"})
        self.advance_to(utc(20, 30, day=11))
        self.assertEqual(self.sent(), [])
        self.advance_to(utc(21, 30, day=11))
        self.assertEqual([t for t, _, _ in self.sent()], [CHECK["title"]])

    def test_one_stored_by_an_older_server_no_longer_names_a_page(self):
        body = "The coach can show it. To use it, turn on {} under Features."
        for to_do, feature in (("new-blood-pressure", "Blood pressure"), ("new-medication", "Medicines")):
            self.s.coach.circle(1).data.add("to_do", id=to_do, title="New", body=body.format(feature), due_utc=utc_text(utc(15)))
        self.assertEqual({r["body"] for r in self.reminders()}, {f"The coach can show it. To use it, turn on {f}." for f in ("Blood pressure", "Medicines")})

    def test_marking_an_unknown_reminder_done_is_404(self):
        self.assertEqual(self.s.call("POST", "/reminders/nope/done", {}, token=self.api.token)[0], 404)


if __name__ == "__main__":
    unittest.main()
