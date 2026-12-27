"""What running the coach costs: the admin hears once a month when hosting and AI reach 80% of the $50 ceiling (#52)."""
import contextlib
import io
import unittest
from datetime import datetime, timezone

from coach import totp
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

    def test_at_80_percent_the_admin_is_told_everywhere_they_look(self):
        self.check(32)
        self.assertEqual(self.to_dos(), ["Running costs are at $40 of $50 this month"])
        self.assertEqual(self.s.push.next(), WARNED)
        self.assertIn("Running costs are at $40 of $50 this month Hosting $8, AI $32", self.admin_page())

    def test_once_a_month_even_as_it_rises(self):
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)
        self.check(45)
        self.assertTrue(self.s.push.quiet())
        self.assertEqual(len(self.to_dos()), 1)
        self.s.clock.advance(days=24)  # January: the month's count starts again
        self.check(0.5)
        self.assertNotIn("Running costs", self.admin_page())
        self.check(32)
        self.assertEqual(self.s.push.next(), WARNED)

    def test_marked_done_it_stays_done_that_month(self):
        self.check(32)
        [to_do] = self.s.call("GET", "/reminders?zone=UTC", token=self.token)[1]["reminders"]
        self.s.call("POST", f"/reminders/{to_do['id']}/done", {}, token=self.token)
        self.check(33)
        self.assertEqual(self.to_dos(), [])

    def test_a_phone_message_that_cant_be_sent_leaves_the_to_do_and_is_tried_again(self):
        self.s.push.fail = True
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.check(32)
        self.assertEqual(len(self.to_dos()), 1)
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
    def test_before_the_admin_agrees_nothing_is_stored_but_they_still_hear_once(self):
        with Server(hosting_usd=8, agreed=False) as s:
            s.model.spent = 32
            s.coach.check_spending()
            s.coach.check_spending()
            self.assertEqual(s.push.next(), WARNED)
            self.assertTrue(s.push.quiet())
            s.agree(1)
            self.assertEqual(s.call("GET", "/reminders?zone=UTC", token=s.pair())[1]["reminders"], [])


if __name__ == "__main__":
    unittest.main()
