"""Moving to a new phone: the old phone shows a code, the new one a number, and the old one picks it (#75)."""
import hashlib
import secrets
import unittest
import urllib.error
import urllib.request
from datetime import timedelta

from coach.app_release import AppReleases
from tests.harness import Browser, Stream, steps
from tests.test_roles import NOW
from tests.test_setup_pages import Pages


class Moving(Pages):
    """Folake's phone, and a new one."""

    def start(self, token=None):
        """The code the old phone shows."""
        status, body = self.s.call("POST", "/phone/move", {}, token=token or self.phone)
        self.assertEqual(status, 200, body)
        return body["code"]

    def try_scan(self, code, token=None):
        return self.s.call("POST", "/phone/move/scan", {"code": code, "token": token or secrets.token_urlsafe(32)})

    def scan(self, code):
        """The new phone: its code, its token-to-be and the number it shows."""
        token = secrets.token_urlsafe(32)
        status, body = self.try_scan(code, token)
        self.assertEqual(status, 200, body)
        return {"code": code, "token": token, **body}

    def numbers(self):
        return self.s.call("GET", "/phone/move", token=self.phone)[1]["numbers"]

    def pick(self, number):
        status, body = self.s.call("POST", "/phone/move/pick", {"number": number}, token=self.phone)
        self.assertEqual(status, 200, body)
        return body["result"]

    def wrong(self, new):
        return next(n for n in self.numbers() if n != new["number"])

    def ask_number(self, new):
        return self.try_scan(new["code"], new["token"])

    def opens(self, token):
        """The status of what a phone reads, and of what it uploads."""
        upload = {"samples": [steps("a", NOW - timedelta(hours=1), 100)]}
        return self.s.call("GET", "/today", token=token)[0], self.s.call("POST", "/samples", upload, token=token)[0]


class MoveTests(Moving):
    def test_the_right_pick_moves_everything_to_the_new_phone(self):
        new = self.scan(self.start())
        numbers = self.numbers()
        self.assertEqual((len(set(numbers)), new["number"] in numbers), (3, True))
        self.assertTrue(all(10 <= n <= 99 for n in numbers))
        self.assertEqual(self.numbers(), numbers)
        self.assertEqual(self.ask_number(new), (200, {"number": new["number"]}))
        self.assertEqual(self.pick(new["number"]), "moved")
        self.assertEqual(self.ask_number(new), (200, {"number": None}))
        self.assertEqual(self.opens(new["token"]), (200, 200))
        self.assertEqual(self.opens(self.phone), (401, 401))

    def test_the_old_phones_stream_and_pages_stop_too(self):
        new = self.scan(self.start())
        with Stream(self.s, self.phone) as stream:
            stream.backlog()
            self.pick(new["number"])
            with self.assertRaises(EOFError):
                stream.message()
        self.assertEqual(self.folake.get("/people/mine/who").status, 401)

    def test_the_code_alone_opens_nothing(self):
        code = self.start()
        new = self.scan(code)
        for secret in (code, new["token"]):
            self.assertEqual(self.opens(secret), (401, 401))
        self.assertEqual(self.opens(self.phone), (200, 200))

    def test_a_wrong_pick_cancels_and_the_old_phone_goes_on(self):
        code = self.start()
        new = self.scan(code)
        self.assertEqual(self.pick(self.wrong(new)), "wrong")
        self.assertEqual(self.pick(new["number"]), "expired")
        self.assertEqual(self.ask_number(new)[0], 410)
        self.assertEqual(self.try_scan(code)[0], 410)
        self.assertEqual((self.opens(self.phone), self.opens(new["token"])), ((200, 200), (401, 401)))

    def test_the_code_lasts_30_minutes(self):
        code = self.start()
        self.s.clock.advance(minutes=30)
        self.assertEqual(self.try_scan(code)[0], 410)
        self.assertEqual(self.s.call("GET", "/phone/move", token=self.phone)[1], {"numbers": None, "expires": None})

    def test_the_number_lasts_30_minutes_from_the_scan(self):
        code = self.start()
        self.s.clock.advance(minutes=29)
        new = self.scan(code)
        self.s.clock.advance(minutes=29)
        self.assertEqual(self.ask_number(new)[0], 200)
        self.s.clock.advance(minutes=1)
        self.assertEqual((self.ask_number(new)[0], self.pick(new["number"])), (410, "expired"))
        self.assertEqual(self.opens(self.phone), (200, 200))

    def test_nothing_to_pick_until_a_phone_has_scanned_it(self):
        self.start()
        self.assertIsNone(self.numbers())
        self.assertIsNotNone(self.s.call("GET", "/phone/move", token=self.phone)[1]["expires"])
        self.assertEqual(self.pick(47), "not scanned")
        self.assertIsNotNone(self.s.call("GET", "/phone/move", token=self.phone)[1]["expires"])

    def test_a_second_phone_cant_scan_the_same_code(self):
        code = self.start()
        new = self.scan(code)
        self.assertEqual(self.try_scan(code)[0], 409)
        self.assertEqual(self.pick(new["number"]), "moved")

    def test_starting_again_ends_the_first_try(self):
        first = self.start()
        new = self.scan(first)
        second = self.start()
        self.assertEqual(self.ask_number(new)[0], 410)
        self.assertEqual(self.try_scan(first)[0], 410)
        self.assertEqual(self.pick(self.scan(second)["number"]), "moved")

    def test_two_people_can_move_at_once(self):
        other = self.s.pair()
        mine, theirs = self.start(), self.start(other)
        new, others = self.scan(mine), self.scan(theirs)
        self.pick(new["number"])
        self.assertEqual(self.opens(other), (200, 200))
        self.assertEqual(self.ask_number(others)[0], 200)

    def test_a_number_that_isnt_one_is_refused_and_cancels_nothing(self):
        new = self.scan(self.start())
        for number in (None, "47", 9, 100, True):
            self.assertEqual(self.s.call("POST", "/phone/move/pick", {"number": number}, token=self.phone)[0], 400)
        self.assertEqual(self.pick(new["number"]), "moved")

    def test_a_token_a_stranger_could_guess_is_refused(self):
        self.assertEqual(self.try_scan(self.start(), "short")[0], 400)

    def test_guessing_codes_is_stopped(self):
        guess = lambda: self.try_scan("made-up")[0]
        self.assertEqual([guess() for _ in range(6)], [410] * 5 + [429])

    def test_a_scan_has_no_reason_to_be_large(self):
        self.assertEqual(self.try_scan("x" * 100_000)[0], 413)


class ToldTests(Moving):
    def move(self):
        self.pick(self.scan(self.start())["number"])

    def test_primary_caregivers_are_told_and_others_arent(self):
        plain = self.browser(self.caregiver())
        waiting = self.browser(self.caregiver(primary=True, allowed=False))
        self.move()
        self.assertIn("Mum’s app has moved to a new phone.", self.sade.get("/").text)
        for other in (plain, waiting):
            self.assertNotIn("new phone", other.get("/").text)

    def test_nobody_is_told_of_a_wrong_pick(self):
        self.pick(self.wrong(self.scan(self.start())))
        self.assertNotIn("new phone", self.sade.get("/").text)

    def test_the_admin_is_told_in_their_own_app(self):
        admin = self.s.pair()
        self.move()
        (told,) = [r for r in self.s.call("GET", "/reminders", token=admin)[1]["reminders"] if r["id"].startswith("circle-access-")]
        self.assertEqual(told["title"], "Folake's app has moved to a new phone")

    def test_an_admin_who_moves_their_own_isnt_told(self):
        self.phone = self.s.pair()
        new = self.scan(self.start())
        self.pick(new["number"])
        self.assertNotIn("circle-access-", repr(self.s.call("GET", "/reminders", token=new["token"])[1]))


class PageTests(Moving):
    """What the new phone's camera opens."""

    def publish(self):
        upload = self.s.path.parent / "incoming.apk"
        upload.write_bytes(b"build")
        AppReleases(self.s.path.parent / "app").publish(upload, 7, "0.5", hashlib.sha256(b"build").hexdigest(), "a1" * 32)

    def apk(self, code):
        try:
            with urllib.request.urlopen(f"{self.s.base}/move/{code}/coach.apk") as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, None

    def test_it_offers_the_app_and_opens_it_and_uses_nothing_up(self):
        self.publish()
        code = self.start()
        for _ in range(2):
            page = Browser(self.s).get(f"/move/{code}")
        self.assertEqual(page.status, 200)
        self.assertEqual(page.find(r'href="([^"]*apk)"'), f"/move/{code}/coach.apk")
        server = self.s.base.replace(":", "%3A").replace("/", "%2F")
        self.assertEqual(page.find(r'href="(coach:[^"]*)"'), f"coach://move?server={server}&code={code}")
        self.assertNotIn("Folake", page.html)
        self.assertEqual(self.apk(code), (200, b"build"))
        self.assertIsNone(self.numbers())
        self.scan(code)
        # Still there for the same phone to come back to.
        self.assertEqual(Browser(self.s).get(f"/move/{code}").status, 200)

    def test_without_a_published_app_it_only_opens_it(self):
        page = Browser(self.s).get(f"/move/{self.start()}")
        self.assertNotIn("coach.apk", page.html)
        self.assertIn("coach://move", page.html)

    def test_an_old_or_made_up_code_gets_neither(self):
        self.publish()
        code = self.start()
        self.s.clock.advance(minutes=30)
        for dead in (code, "made-up"):
            page = Browser(self.s).get(f"/move/{dead}")
            self.assertEqual((page.status, "coach:" in page.html), (410, False))
            self.assertEqual(self.apk(dead), (404, None))


class LostPhoneTests(Moving):
    def test_a_code_from_the_admin_still_replaces_a_lost_phone(self):
        new = self.scan(self.start())
        token = self.token(self.owner)
        # Whoever holds the lost phone can't finish a move they began.
        self.assertEqual(self.s.call("POST", "/phone/move/pick", {"number": new["number"]}, token=self.phone)[0], 401)
        self.assertEqual((self.opens(token), self.opens(new["token"])), ((200, 200), (401, 401)))


if __name__ == "__main__":
    unittest.main()
