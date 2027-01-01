"""What running the coach costs: the admin hears once a month when hosting and AI reach 80% of the $50 ceiling (#52)."""
import contextlib
import io
import unittest
from datetime import datetime, timezone

from coach import totp
from coach.server import Coach
from tests.harness import Browser, Server

WARNED = ("Family coach", "Running costs are at $40 of $50 this month.")


class SpendingTests(unittest.TestCase):
    def setUp(self):
        # Hosting $8 a month, so AI may cost $32 before the warning.
        self.s = self.enterContext(Server(hosting_usd=8, start=datetime(2026, 12, 8, 15, tzinfo=timezone.utc)))
        self.token = self.s.pair()

    def check(self, spent):
        self.s.model.spent = spent
        self.s.coach.check_spending()

    def to_dos(self):
        return [r["title"] for r in self.s.call("GET", "/reminders?zone=UTC", token=self.token)[1]["reminders"]]

    def admin_page(self):
        browser, secret = Browser(self.s), totp.new_secret()
        browser.post("/in/" + self.s.coach.new_sign_in_link(self.s.coach.store.admin()))
        return browser.post("/admin/code", secret=secret, code=totp.code(secret, self.s.clock())).text

    def test_below_80_percent_nothing_is_said(self):
        self.check(31.99)
        self.assertEqual(self.to_dos(), [])
        self.assertTrue(self.s.push.quiet())
        self.assertNotIn("Running costs", self.admin_page())

    def test_at_80_percent_the_admin_is_told_by_ntfy_and_on_their_page(self):
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)
        self.assertEqual(self.to_dos(), [])  # not in the app, which is for the owner's own health (#219)
        self.assertIn("Running costs are at $40 of $50 this month Hosting $8, AI $32", self.admin_page())

    def test_once_a_month_even_as_it_rises(self):
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)
        self.check(45)
        self.assertTrue(self.s.push.quiet())
        self.s.clock.advance(days=24)  # January: the month's count starts again
        self.check(0.5)
        self.assertNotIn("Running costs", self.admin_page())
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)

    def test_a_restart_doesnt_repeat_it(self):
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)
        again = Coach(self.s.path, clock=self.s.clock, model=self.s.model, push=self.s.push, hosting_usd=8)
        self.addCleanup(again.close)
        again.check_spending()
        self.assertTrue(self.s.push.quiet())

    def test_without_a_topic_it_goes_once_there_is_one(self):
        self.s.coach.push = None
        self.check(32)
        self.s.coach.push = self.s.push
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)

    def test_until_the_admins_topic_is_set_it_goes_to_the_one_before(self):
        self.s.coach.is_admin_topic = False
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)

    def test_a_phone_message_that_cant_be_sent_is_tried_again(self):
        self.s.push.fail = True
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.check(32)
        self.assertIn("ntfy didn't take it (OSError)", log.getvalue())
        self.assertNotIn("no route", log.getvalue())
        # Tried again at the next check, until it is sent.
        self.s.push.fail = False
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)
        self.check(32)
        self.assertTrue(self.s.push.quiet())

    def test_a_cost_that_cant_be_read_says_nothing(self):
        self.s.model.fail = True
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.check(100)
        self.assertEqual(self.to_dos(), [])
        self.assertIn("model unavailable", log.getvalue())


class NotAgreedTests(unittest.TestCase):
    def test_before_the_admin_agrees_they_hear_once_too(self):
        with Server(hosting_usd=8, agreed=False) as s:
            s.model.spent = 32
            for coach in (s.coach, Coach(s.path, clock=s.clock, model=s.model, push=s.push, hosting_usd=8)):  # and after a restart
                coach.check_spending()
            self.assertEqual(s.push.next(), WARNED)
            self.assertTrue(s.push.quiet())
            coach.close()
            s.agree(1)
            self.assertEqual(s.call("GET", "/reminders?zone=UTC", token=s.pair())[1]["reminders"], [])


if __name__ == "__main__":
    unittest.main()
