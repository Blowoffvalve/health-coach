"""Signing in on the web: links that work once, sessions, asking for a link, and the admin's authenticator (#70)."""
import unittest
from datetime import datetime, timedelta, timezone

from coach import totp
from coach.store import hashed
from tests.harness import Browser, Server

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"


class Web(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=NOW, rules=[]))
        self.coach = self.s.coach
        self.circle = self.coach.new_circle("Folake")
        self.amara = self.caregiver("Amara", owner_alias="Mum")
        self.browser = Browser(self.s)

    def caregiver(self, name, circle=None, **place):
        person = self.coach.new_person(f"zz-{name}")
        self.coach.add_caregiver(circle or self.circle, person, name, **place)
        self.coach.allow_caregiver(circle or self.circle, person)
        return person

    def link(self, person=None):
        return "/in/" + self.coach.new_sign_in_link(person or self.amara)

    def signed_in(self, browser=None):
        return "Your people" in (browser or self.browser).get("/").text


class LinkTests(Web):
    def test_opening_a_link_doesnt_use_it_up_and_the_button_does(self):
        link = self.link()
        for _ in range(3):
            page = Browser(self.s, "WhatsApp/2.24").get(link)
            self.assertEqual(page.status, 200)
            self.assertNotIn("Set-Cookie", page.headers)
        page = self.browser.post(link)
        self.assertEqual((page.status, page.path), (200, "/"))
        self.assertIn("Mum", page.text)
        self.assertTrue(self.signed_in())

    def test_a_used_link_doesnt_sign_anyone_else_in(self):
        link = self.link()
        self.browser.post(link)
        other = Browser(self.s)
        self.assertIn("This link has stopped working", other.get(link).text)
        self.assertIn("This link has stopped working", other.post(link).text)
        self.assertFalse(self.signed_in(other))

    def test_a_link_lasts_48_hours(self):
        late, just = self.link(), self.link()
        self.s.clock.advance(hours=47, minutes=59)
        self.assertIn("Sign in", self.browser.get(late).text)
        self.browser.post(just)
        self.assertTrue(self.signed_in())
        self.s.clock.advance(minutes=1)
        other = Browser(self.s)
        self.assertIn("stopped working", other.get(late).text)
        self.assertIn("stopped working", other.post(late).text)
        self.assertFalse(self.signed_in(other))

    def test_a_pairing_code_isnt_a_link_nor_a_link_a_pairing_code(self):
        code, link = self.coach.new_pairing_code(circle=self.circle), self.link()
        self.assertIn("stopped working", self.browser.post(f"/in/{code}").text)
        self.assertEqual(self.s.call("POST", "/pair", {"code": link.removeprefix("/in/")})[0], 403)

    def test_a_link_never_shows_the_account_name(self):
        self.assertIn("Hello, Amara", self.browser.get(self.link()).text)
        self.assertNotIn("zz-", self.browser.get(self.link()).html)
        # Two circles, two names for one person: neither is theirs to read here.
        self.coach.add_caregiver(1, self.amara, "Auntie A")
        self.assertNotIn("Amara", self.browser.get(self.link()).text)

    def test_wrong_links_are_limited_without_blocking_right_ones(self):
        # Behind a proxy everyone may share one address.
        self.assertEqual([self.browser.post("/in/guess").status for _ in range(6)], [410] * 5 + [429])
        self.browser.post(self.link())
        self.assertTrue(self.signed_in())


class SessionTests(Web):
    def test_a_session_ends_30_days_after_the_last_visit(self):
        self.browser.post(self.link())
        for _ in range(3):
            self.s.clock.advance(days=29)
            self.assertTrue(self.signed_in())
        self.s.clock.advance(days=30)
        self.assertFalse(self.signed_in())

    def test_each_browser_has_its_own_and_signing_out_ends_one(self):
        laptop = Browser(self.s)
        self.browser.post(self.link())
        laptop.post(self.link())
        self.browser.post("/sign-out")
        self.assertEqual((self.signed_in(), self.signed_in(laptop)), (False, True))

    def test_a_new_link_in_the_same_browser_replaces_its_session(self):
        self.browser.post(self.link())
        old = dict(self.browser.cookies)
        self.browser.post(self.link())
        stolen = Browser(self.s)
        stolen.cookies = old
        self.assertFalse(self.signed_in(stolen))

    def test_the_cookie_is_out_of_reach_of_scripts_and_of_plain_http_once_there_is_https(self):
        for url, secure in ((None, False), ("https://coach.example", True)):
            self.coach.url = url
            browser = Browser(self.s)
            cookie = browser.post(self.link()).headers["Set-Cookie"]
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=Lax", cookie)
            self.assertEqual("Secure" in cookie, secure)

    def test_another_sites_form_is_refused(self):
        self.browser.post(self.link())
        for origin in ("https://evil.example", "null"):
            self.assertEqual(self.browser.post("/sign-out", {"Origin": origin}).status, 403)
        self.assertTrue(self.signed_in())

    def test_a_caregiver_sees_only_the_circles_that_let_them(self):
        other = self.coach.new_circle("Zz-Bola")
        self.coach.add_caregiver(other, self.amara, "Auntie A")
        self.browser.post(self.link())
        there = f'href="/people/{other}"'
        self.assertNotIn(there, self.browser.get("/").html)
        self.assertIn("Waiting for Zz-Bola", self.browser.get("/").text)
        self.coach.allow_caregiver(other, self.amara)
        self.assertIn(there, self.browser.get("/").html)

    def test_pages_arent_kept_framed_or_told_to_other_sites(self):
        page = self.browser.get(self.link())
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertEqual(page.headers["Referrer-Policy"], "same-origin")
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])


class AskTests(Web):
    def asked(self):
        return [(r.person_id, r.typed_name) for r in self.coach.store.sign_in_requests()]

    def test_an_unknown_browser_gives_a_name_first_and_the_admin_gets_a_push_without_it(self):
        self.assertIn("Who are you?", self.browser.post("/ask").text)
        self.assertEqual(self.asked(), [])
        page = self.browser.post("/ask", name="  zz-Danny ")
        self.assertIn("We’ve got your request", page.text)
        self.assertEqual(self.asked(), [(None, "zz-Danny")])
        self.assertEqual(self.s.push.next(), ("Family coach", "Someone is asking to sign in."))
        self.assertTrue(self.s.push.quiet())

    def test_a_used_link_says_who_is_asking(self):
        link = self.link()
        self.browser.post(link)
        page = Browser(self.s).post("/ask", link=link.removeprefix("/in/"))
        self.assertIn("We’ve got your request", page.text)
        self.assertEqual(self.asked(), [(self.amara, None)])

    def test_asking_again_doesnt_send_another_push(self):
        for name in ("Danny", "danny", "Danny"):
            self.browser.post("/ask", name=name)
        self.assertEqual(len(self.asked()), 1)
        self.s.push.next()
        self.assertTrue(self.s.push.quiet())

    def test_asking_is_limited(self):
        pages = [self.browser.post("/ask", name=f"Name {n}") for n in range(6)]
        self.assertEqual([p.status for p in pages], [200] * 5 + [429])
        self.assertEqual(len(self.asked()), 5)

    def test_unanswered_requests_dont_pile_up(self):
        for n in range(21):
            if n % 5 == 0:
                self.s.clock.advance(minutes=11)
            page = self.browser.post("/ask", name=f"Name {n}")
        self.assertEqual((page.status, len(self.asked())), (429, 20))
        # Made-up names don't keep out someone the server knows.
        self.s.clock.advance(minutes=11)
        self.browser.post(self.link())
        self.assertIn("We’ve got your request", self.browser.post("/ask").text)

    def test_a_push_that_fails_loses_nothing(self):
        self.s.push.fail = True
        self.assertIn("We’ve got your request", self.browser.post("/ask", name="Danny").text)
        self.assertEqual(len(self.asked()), 1)

    def test_a_name_has_to_be_short(self):
        self.assertIn("Who are you?", self.browser.post("/ask", name="x" * 61).text)
        self.assertEqual(self.asked(), [])


class AdminSignInTests(Web):
    def setUp(self):
        super().setUp()
        self.admin = self.coach.store.admin()

    def code(self, secret, ago=0):
        return totp.code(secret, self.s.clock() - timedelta(seconds=ago))

    def enrol(self):
        page = self.browser.post(self.link(self.admin))
        secret = page.find(r'name="secret" value="([A-Z2-7]+)"')
        page = self.browser.post("/admin/code", secret=secret, code=self.code(secret))
        self.assertIn("Create a circle", page.text)
        return secret

    def test_the_link_alone_doesnt_open_the_admin_page(self):
        secret = self.enrol()
        other = Browser(self.s)
        page = other.post(self.link(self.admin))
        self.assertIn("Enter your code", page.text)
        self.assertNotIn(secret, page.html)
        self.assertNotIn("Folake", other.get(f"/admin/circles/{self.circle}").text)
        # A made-up secret of one's own doesn't replace the one there.
        mine = totp.new_secret()
        self.assertIn("isn’t right", other.post("/admin/code", secret=mine, code=self.code(mine)).text)
        self.s.clock.advance(seconds=30)
        self.assertIn("Create a circle", other.post("/admin/code", code=self.code(secret)).text)

    def test_setting_up_needs_a_right_code(self):
        page = self.browser.post(self.link(self.admin))
        secret = page.find(r'name="secret" value="([A-Z2-7]+)"')
        page = self.browser.post("/admin/code", secret=secret, code="000000")
        self.assertIn("isn’t right", page.text)
        # The same secret again: it may already be in their app.
        self.assertEqual(page.find(r'name="secret" value="([A-Z2-7]+)"'), secret)

    def is_open(self):
        """Opens the admin page, which keeps it open."""
        return "Create a circle" in self.browser.get("/admin").text

    def test_the_admin_page_closes_after_10_minutes_without_activity_and_the_session_goes_on(self):
        secret = self.enrol()
        self.s.clock.advance(minutes=9, seconds=59)
        self.assertTrue(self.is_open())
        self.s.clock.advance(minutes=10)
        for path in ("/admin", "/admin/you", "/admin/circles/new", f"/admin/circles/{self.circle}", "/admin/reports", "/admin/nothing"):
            page = self.browser.get(path)
            self.assertIn("Enter your code", page.text)
            self.assertNotIn("Folake", page.text)
        self.assertTrue(self.signed_in())
        self.assertIn("Create a circle", self.browser.post("/admin/code", code=self.code(secret)).text)
        self.assertTrue(self.is_open())

    def test_a_form_sent_too_late_changes_nothing(self):
        self.enrol()
        circles = self.coach.store.circles()
        self.s.clock.advance(minutes=10)
        self.assertIn("Enter your code", self.browser.post("/admin/circles", account="Zz-Bola", owner_name="Bola").text)
        self.assertIn("Enter your code", self.browser.post(f"/admin/circles/{self.circle}/pair").text)
        self.assertEqual(self.coach.store.circles(), circles)
        self.assertEqual(self.coach.store.read("SELECT COUNT(*) FROM one_time_code WHERE purpose = 'pair'"), [(0,)])

    def test_pages_and_forms_keep_the_admin_page_open_for_at_most_12_hours(self):
        secret = self.enrol()
        for n in range(79):  # 11 hours 51 minutes
            self.s.clock.advance(minutes=9)
            page = self.browser.post("/admin/reports/done", person=1, report="none") if n % 2 else self.browser.get("/admin/you")
            self.assertNotIn("Enter your code", page.text)
        self.s.clock.advance(minutes=8, seconds=59)
        self.assertTrue(self.is_open())
        self.s.clock.advance(seconds=1)
        self.assertFalse(self.is_open())
        self.assertTrue(self.signed_in())
        self.assertIn("Create a circle", self.browser.post("/admin/code", code=self.code(secret)).text)

    def test_other_pages_and_the_code_screen_dont_keep_the_admin_page_open(self):
        self.enrol()
        self.s.clock.advance(minutes=9)
        for path in ("/", "/preferences", "/privacy", "/people/1"):
            self.browser.get(path)
        # Where a tab left alone goes: it doesn't close the admin page for the others either.
        self.assertIn("Enter your code", self.browser.get("/admin/code").text)
        self.s.clock.advance(seconds=59)
        self.assertTrue(self.is_open())
        self.s.clock.advance(minutes=9)
        self.browser.get("/admin/code")
        self.browser.post("/admin/code", code="000000")
        self.s.clock.advance(minutes=1)
        self.assertFalse(self.is_open())

    def test_each_browser_has_its_own_10_minutes(self):
        secret = self.enrol()
        self.s.clock.advance(minutes=5)
        other = Browser(self.s)
        other.post(self.link(self.admin))
        other.post("/admin/code", code=self.code(secret))
        self.s.clock.advance(minutes=5)
        self.assertFalse(self.is_open())
        self.assertIn("Create a circle", other.get("/admin").text)

    def test_a_restart_asks_for_a_code_again(self):
        self.enrol()
        with Server(start=self.s.clock(), db=self.s.path, rules=[]) as again:
            self.browser._server = again
            self.assertFalse(self.is_open())

    def test_only_admin_pages_clear_themselves_off_the_screen(self):
        self.enrol()
        for path in ("/admin", "/admin/you", "/admin/nothing"):
            self.assertIn('<body data-idle="600000">', self.browser.get(path).html)
        # The code screen would keep going to itself, and lose what is typed.
        for path in ("/admin/code", "/", "/privacy"):
            self.assertNotIn("data-idle=", self.browser.get(path).html)

    def test_alerts_go_on_in_that_browser_after_a_new_code(self):
        secret = self.enrol()
        session = hashed(self.browser.cookies["coach_session"])
        with self.coach.store.transaction() as db:
            db.execute("INSERT INTO push_subscription (endpoint, person_id, session_hash, created_at)"
                       " VALUES ('https://push.example/1', ?, ?, '2026-12-08T15:00:00.000Z')",
                       (self.admin, session))
        self.s.clock.advance(minutes=10)
        self.browser.get("/admin")
        self.browser.post("/admin/code", code=self.code(secret))
        self.assertEqual(hashed(self.browser.cookies["coach_session"]), session)
        self.assertEqual(self.coach.store.read("SELECT session_hash FROM push_subscription"), [(session,)])

    def test_a_code_works_once_and_a_minute_old_one_doesnt(self):
        secret = self.enrol()
        other = Browser(self.s)
        other.post(self.link(self.admin))
        self.assertIn("isn’t right", other.post("/admin/code", code=self.code(secret)).text)
        self.s.clock.advance(minutes=5)
        self.assertIn("isn’t right", other.post("/admin/code", code=self.code(secret, ago=60)).text)

    def test_a_used_code_doesnt_work_again_after_a_restart(self):
        secret = self.enrol()
        other = Browser(self.s)
        other.post(self.link(self.admin))
        with Server(start=self.s.clock(), db=self.s.path, rules=[]) as again:
            self.s, server = again, self.s
            other._server = again
            self.assertIn("isn’t right", other.post("/admin/code", code=self.code(secret)).text)
            again.clock.advance(seconds=30)
            self.assertIn("Create a circle", other.post("/admin/code", code=self.code(secret)).text)
            self.s = server

    def test_guessing_codes_is_limited(self):
        secret = self.enrol()
        self.s.clock.advance(hours=12)
        for _ in range(5):
            self.browser.post("/admin/code", code="000000")
        self.assertEqual(self.browser.post("/admin/code", code=self.code(secret)).status, 429)

    def test_a_lost_authenticator_is_reset_on_the_server_which_ends_everything_open(self):
        old = self.enrol()
        waiting = self.link(self.admin)
        link = "/in/" + self.coach.reset_authenticator()
        self.assertFalse(self.signed_in())
        self.assertIn("stopped working", Browser(self.s).get(waiting).text)
        page = self.browser.post(link)
        self.assertNotEqual(page.find(r'name="secret" value="([A-Z2-7]+)"'), old)

    def test_a_caregiver_never_reaches_the_admin_page(self):
        self.browser.post(self.link())
        for path in ("/admin", f"/admin/circles/{self.circle}"):
            self.assertEqual(self.browser.get(path).status, 404)
        secret = totp.new_secret()
        self.assertEqual(self.browser.post("/admin/code", secret=secret, code=self.code(secret)).status, 404)
        self.assertIn("Sign in", Browser(self.s).get("/admin").text)


class TotpTests(unittest.TestCase):
    def test_the_codes_are_the_standards(self):
        # RFC 6238, appendix B (SHA-1), last 6 digits.
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        for at, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")):
            self.assertEqual(totp.code(secret, datetime.fromtimestamp(at, timezone.utc)), code)


class ForgottenTests(Web):
    def test_what_has_ended_is_deleted(self):
        self.browser.post(self.link())
        self.link()
        self.coach.new_pairing_code(circle=self.circle)
        self.browser.post("/ask", name="Danny")
        count = lambda table: self.coach.store.read(f"SELECT COUNT(*) FROM {table}")[0][0]
        self.coach.tick()
        self.assertEqual([count(t) for t in ("one_time_code", "web_session", "sign_in_request")], [3, 1, 1])
        self.s.clock.advance(minutes=10)
        self.coach.tick()
        self.assertEqual(count("one_time_code"), 2)
        self.s.clock.advance(days=30)
        self.coach.tick()
        self.assertEqual([count(t) for t in ("one_time_code", "web_session", "sign_in_request")], [0, 0, 0])


if __name__ == "__main__":
    unittest.main()
