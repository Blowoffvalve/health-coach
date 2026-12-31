"""What an owner's phone says about itself, and the admin page that shows it (#130)."""
import json
import unittest
from datetime import timedelta
from pathlib import Path

from coach import phones, schema, totp
from coach.app_release import Release
from coach.errors import ApiError
from coach.server import TYPES
from coach.store import hashed
from tests.harness import Browser, sample, steps
from tests.test_admin_page import Admin
from tests.test_circles import REPORT, CircleApi

FIXTURE = Path(__file__).parent / "fixtures" / "phone_report.json"
OLD_APP = "This version of the app doesn’t report its settings yet"


class Phones(Admin):
    def setUp(self):
        super().setUp()
        self.app = CircleApi(self, self.s, self.circle)
        # Otherwise that nobody is one is listed too.
        with self.coach.store.transaction() as db:
            db.execute("UPDATE membership SET is_primary = 1")

    def report(self, **changes):
        self.app.ok("POST", "/phone/report", {**REPORT, **changes})

    def upload(self, *samples):
        self.app.ok("POST", "/samples", {"zone": "UTC", "samples": list(samples)})

    def look(self, path):
        """A page the admin sees, with a new code when the last one has run out."""
        page = self.page.get(path)
        if "Enter your code" in page.text:
            self.page.post("/admin/code", code=totp.code(self.secret, self.s.clock()))
            page = self.page.get(path)
        return page.text

    def on_page(self):
        return self.look(self.here)

    def needs(self):
        """What the admin's first page says before the list of circles."""
        text = self.look("/admin")
        return text.split(" Circles ")[0].partition("To do ")[2]

    def kept(self):
        return self.coach.store.read("SELECT circle_id, app_version FROM phone_report")

    def published(self, version):
        self.coach.app.latest = lambda: Release(version, "0.5", 1, "", "")


class RouteTests(Phones):
    def test_the_app_sends_exactly_this(self):
        # The app's PhoneReportTest writes the same file, so the two can't drift apart.
        self.app.ok("POST", "/phone/report", json.loads(FIXTURE.read_text()))
        page = self.on_page()
        for line in ("The app can’t read sleep Ask them", "Battery setting is limiting the app Ask them to choose “Unrestricted”",
                     "Version 518000, installed by itself 3 days ago", "Samsung SM-S921B, Android 16"):
            self.assertIn(line, page)

    def test_only_the_latest_is_kept_with_when_it_came(self):
        self.report()
        self.s.clock.advance(minutes=20)
        self.report(version=35)
        self.assertEqual(self.kept(), [(self.circle, 35)])
        self.assertEqual(self.coach.store.phone_report(self.circle).reported_at, schema.utc_text(self.s.clock()))

    def test_a_read_only_token_is_refused(self):
        code = self.coach.new_pairing_code(read_only=True)
        token = self.s.call("POST", "/pair", {"code": code})[1]["token"]
        self.assertEqual(self.s.call("POST", "/phone/report", REPORT, token=token)[0], 403)
        self.assertEqual(self.s.call("POST", "/phone/report", REPORT)[0], 401)
        self.assertEqual(self.kept(), [])

    def test_setup_gives_the_app_s_version_and_last_update_and_nothing_else(self):
        # The Mac's read-only token is for the admin's own circle.
        mine = CircleApi(self, self.s)
        token = self.s.call("POST", "/pair", {"code": self.coach.new_pairing_code(read_only=True)})[1]["token"]
        setup = lambda: self.s.call("GET", "/setup", token=token)[1]
        self.report()  # another circle's
        self.assertIsNone(setup()["app"])
        mine.ok("POST", "/phone/report", {**REPORT, "version": 35})
        at = schema.utc_text(self.s.clock())
        self.assertEqual(setup(), {"last_upload": None, "phone_paired": at, "app": {"version": 35, "update": None, "reported_at": at}})
        update = {"version": 36, "outcome": "play_protect", "at": "2026-12-05T15:00:00.000Z"}
        self.s.clock.advance(minutes=20)
        mine.ok("POST", "/phone/report", {**REPORT, "version": 35, "update": update})
        self.assertEqual(setup(), {"last_upload": None, "phone_paired": at,
                                   "app": {"version": 35, "update": update, "reported_at": schema.utc_text(self.s.clock())}})

    def test_anything_else_is_refused_and_changes_nothing(self):
        self.report()
        update = {"version": 34, "outcome": "installed", "at": "2026-12-05T15:00:00Z"}
        for change in ({"health": None}, {"health": ["steps"]}, {"health": {"steps": 1}}, {"background": None}, {"background": "yes"},
                       {"battery_exempt": None}, {"notifications": 1}, {"installs": "on"}, {"version": True}, {"version": 0}, {"version": 2**70},
                       {"number": None}, {"number": True}, {"number": -1}, {"number": "3"}, {"number": 2**63},
                       {"update": {**update, "outcome": "zz"}}, {"update": {**update, "outcome": []}}, {"update": {**update, "at": 5}},
                       {"update": {**update, "at": None}}, {"update": "installed"}, {"phone": None},
                       {"phone": {"maker": "x", "model": "y" * 81, "android": "16"}}, {"phone": {"maker": "x", "model": "y"}}):
            with self.subTest(change):
                self.assertEqual(self.s.call("POST", "/phone/report", {**REPORT, "version": 99, **change}, token=self.app.token)[0], 400)
        self.assertEqual(self.kept(), [(self.circle, 34)])

    def test_a_type_only_a_newer_app_knows_is_left_out(self):
        self.report(health={"steps": True, "zz-new": False})
        self.assertIn("All permissions on", self.on_page())

    def test_nothing_is_kept_before_the_owner_agrees(self):
        other = self.coach.new_circle("Bola")
        api = CircleApi(self, self.s, other)
        with self.coach.store.transaction() as db:
            db.execute("DELETE FROM consent WHERE circle_id = ?", (other,))
        self.assertEqual(self.s.call("POST", "/phone/report", REPORT, token=api.token)[0], 428)
        self.assertEqual(self.kept(), [])

    def test_it_goes_when_the_phone_is_unpaired_or_replaced(self):
        self.report()
        self.page.post(self.page.get(self.here).find(r'href="(/admin/phones/[0-9]+)"') + "/unpair")
        self.assertEqual(self.kept(), [])
        self.app = CircleApi(self, self.s, self.circle)
        self.report()
        self.s.pair(self.circle)
        self.assertEqual(self.kept(), [])

    def test_one_that_was_on_its_way_when_the_phone_was_unpaired_isnt_kept(self):
        circle = self.coach.circle(self.circle)
        self.coach.unpair(self.coach.store.phones(circle.data.owner_id)[0][0])
        with self.assertRaises(ApiError):
            circle._phone_report(REPORT, hashed(self.app.token))
        self.assertEqual(self.kept(), [])

    def test_one_that_was_on_its_way_when_the_phone_was_replaced_isnt_kept_so_the_new_phones_count(self):
        circle, old = self.coach.circle(self.circle), self.app.token
        self.app = CircleApi(self, self.s, self.circle)
        with self.assertRaises(ApiError):
            circle._phone_report({**REPORT, "number": 900}, hashed(old))
        self.report(number=1, version=35)
        self.assertEqual(self.kept(), [(self.circle, 35)])

    def test_an_older_one_that_arrives_later_changes_nothing(self):
        self.report(number=8, notifications=True)
        came = self.coach.store.phone_report(self.circle)
        self.s.clock.advance(minutes=1)
        late = self.app.ok("POST", "/phone/report", {**REPORT, "number": 7, "notifications": False})
        self.assertEqual(late, {"reported": came.reported_at})
        self.assertEqual(self.coach.store.phone_report(self.circle), came)
        self.assertNotIn("Notifications are off", self.on_page())
        self.report(number=9, notifications=False)
        self.assertIn("Notifications are off", self.on_page())

    def test_one_sent_twice_is_taken_twice(self):
        for _ in range(2):
            self.report(number=8)
        self.assertEqual(self.kept(), [(self.circle, 34)])

    def test_one_without_a_number_is_from_before_the_app_was_updated(self):
        self.report(version=33)
        self.report(version=34)
        self.assertEqual(self.kept(), [(self.circle, 34)])
        self.report(version=35, number=1)
        self.report(version=34)
        self.assertEqual(self.kept(), [(self.circle, 35)])

    def test_unpairing_a_read_only_token_leaves_it(self):
        mine = CircleApi(self, self.s)
        mine.ok("POST", "/phone/report", REPORT)
        code = self.coach.new_pairing_code(read_only=True)
        self.s.call("POST", "/pair", {"code": code})
        self.page.post(self.page.get("/admin/circles/1").find(r'href="(/admin/phones/[0-9]+)"[^>]*><span><strong>Read-only') + "/unpair")
        self.assertEqual(len(self.kept()), 1)

    def test_it_goes_with_the_circle(self):
        self.report()
        self.app.ok("POST", "/turn-off", {})
        self.s.clock.advance(days=30)
        self.s.coach.tick()
        self.assertEqual(self.kept(), [])


class WordingTests(Phones):
    def test_a_phone_with_everything_on(self):
        self.report()
        page = self.on_page()
        for line in ("Last in touch just now", "No data from it yet", "All permissions on", "Version 34", "Google Pixel 8, Android 16"):
            self.assertIn(line, page)
        self.assertNotIn("Ask them", page)
        self.assertEqual(self.needs(), "")

    def test_each_setting_that_is_off_says_what_to_ask_and_clears_once_it_is_on(self):
        for change, title, ask in (
                ({"health": {"steps": True, "sleep": False}}, "The app can’t read sleep", "tap “Allow health access”"),
                ({"health": {"steps": True, "sleep": False, "spo2": False, "hrv": False}},
                 "The app can’t read heart rate variability, sleep and blood oxygen", "tap “Allow health access”"),
                ({"background": False}, "The app can’t read health data in the background", "tap “Allow health access”"),
                ({"health": None, "background": None}, "Health Connect doesn’t answer the app", "restart the phone"),
                ({"battery_exempt": False}, "Battery setting is limiting the app", "choose “Unrestricted”"),
                ({"notifications": False}, "Notifications are off", "tap “Allow notifications”"),
                ({"installs": False}, "The app isn’t allowed to update itself", "tap “Allow updates”")):
            with self.subTest(title):
                self.report(**change)
                for text in (self.on_page(), self.needs()):
                    self.assertIn(title[1:], text)
                    self.assertIn(ask, text)
                self.assertNotIn("All permissions on", self.on_page())
                self.report()
                self.assertNotIn(title[1:], self.on_page())
                self.assertEqual(self.needs(), "")

    def test_a_phone_with_no_permissions_left_says_so_and_isnt_quiet(self):
        self.s.clock.advance(hours=30)
        self.report(health={"steps": False, "sleep": False}, background=False)
        self.assertIn("The app can’t read any health data", self.on_page())
        self.assertIn("Last in touch just now", self.on_page())
        needs = self.needs()
        self.assertIn("2 phone settings to change The app can’t read any health data. The app can’t read health data in the background", needs)
        self.assertNotIn("hasn’t sent anything", needs)

    def test_an_old_app_isnt_called_wrong(self):
        self.assertNotIn(OLD_APP, self.on_page())  # nothing came from it yet, so nobody knows
        self.upload()
        self.assertIn(OLD_APP, self.on_page())
        self.assertNotIn("Ask them", self.on_page())
        self.assertEqual(self.needs(), "")
        self.report()
        self.assertNotIn(OLD_APP, self.on_page())

    def test_when_each_kind_of_data_last_arrived(self):
        now = self.s.clock()
        self.upload(steps("a", now - timedelta(days=3), 7654), sample("weight", "w", now - timedelta(days=2), kg=81.5))
        self.s.clock.advance(hours=3)
        self.upload(steps("b", now, 4321))
        self.s.clock.advance(minutes=4)
        page = self.on_page()
        self.assertIn("Last data: steps 4 minutes ago, weight 3 hours ago", page)
        for reading in ("7654", "7,654", "4321", "81.5"):
            self.assertNotIn(reading, page)

    def test_every_type_has_a_name(self):
        self.assertEqual(set(phones.RECORD_NAMES), set(TYPES))


class QuietTests(Phones):
    def test_a_phone_is_listed_after_24_hours_without_a_word(self):
        self.upload()
        self.s.clock.advance(hours=23, minutes=59)
        self.assertEqual(self.needs(), "")
        self.s.clock.advance(hours=2, minutes=1)
        self.assertIn("phone hasn’t sent anything for 26 hours Give them a call", self.needs())
        self.assertIn("Last in touch 26 hours ago Give them a call", self.on_page())
        self.report()
        self.assertEqual(self.needs(), "")

    def test_a_new_phone_has_a_day_whenever_the_old_one_went_quiet(self):
        self.upload()
        self.s.clock.advance(days=5)
        self.app = CircleApi(self, self.s, self.circle)
        self.assertEqual(self.needs(), "")
        self.assertIn("Nothing from this phone yet", self.on_page())
        self.s.clock.advance(hours=25)
        self.assertIn("hasn’t sent anything since it was paired, 25 hours ago", self.needs())

    def test_an_owner_who_hasnt_agreed_is_asked_to_answer(self):
        other = self.coach.new_circle("Bola")
        self.s.pair(other)
        with self.coach.store.transaction() as db:
            db.execute("DELETE FROM consent WHERE circle_id = ?", (other,))
        self.s.clock.advance(hours=25)
        self.assertIn("Ask them to open the app and answer its questions", self.needs())

    def test_a_circle_without_a_phone_or_turned_off_isnt_listed(self):
        self.coach.new_circle("Bola")
        self.report(notifications=False)
        self.app.ok("POST", "/turn-off", {})
        self.s.clock.advance(days=3)
        self.assertEqual(self.needs(), "")


class UpdateTests(Phones):
    def said(self, version, outcome, published=35, running=34):
        self.published(published)
        self.report(version=running, update={"version": version, "outcome": outcome, "at": self.s.clock().isoformat()})
        self.s.clock.advance(hours=2)
        return self.on_page()

    def test_an_app_that_is_up_to_date(self):
        self.assertIn("App is up to date Version 35, installed by itself 2 hours ago", self.said(35, "installed", running=35))

    def test_every_outcome_reads_as_a_sentence_and_isnt_something_the_admin_must_do(self):
        for outcome, (state, ask) in phones.WAITING.items():
            with self.subTest(outcome):
                page = self.said(35, outcome)
                self.assertIn(f"A newer version of the app is waiting Version 34. Last update: version 35 {state}, 2 hours ago. {ask}".strip(), page)
                self.assertEqual(self.needs(), "")

    def test_an_older_updates_trouble_needs_nothing_any_more(self):
        page = self.said(35, "cancelled", running=36, published=36)
        self.assertIn("App is up to date Version 36. Last update: version 35 was cancelled, 2 hours ago.", page)
        self.assertNotIn("accept it", page)

    def test_a_version_just_published(self):
        self.published(35)
        self.report()
        self.assertIn("A newer version of the app is waiting Version 34. It installs the new one by itself", self.on_page())


class WhoTests(Phones):
    def test_only_the_admin_sees_it(self):
        self.report(notifications=False)
        amara, no_code = Browser(self.s), Browser(self.s)
        amara.post("/in/" + self.coach.new_sign_in_link(self.amara))
        no_code.post("/in/" + self.coach.new_sign_in_link(self.admin))
        for browser in (amara, no_code, Browser(self.s)):
            for path in ("/admin", self.here):
                self.assertNotRegex(browser.get(path).text, "Notifications are off|Pixel")
        self.assertNotIn("Pixel", amara.get(f"/people/{self.circle}").text)


if __name__ == "__main__":
    unittest.main()
