"""Getting an owner's phone ready (#132): the link to the app, and the admin following the steps."""
import json
import unittest
import urllib.error
import urllib.request

from tests.harness import Browser
from tests.test_circles import REPORT, CircleApi
from tests.test_phones import Phones

SAMSUNG = {"samsung_battery": False, "samsung_health": False}


class LinkTests(Phones):
    def setUp(self):
        super().setUp()
        folder = self.s.path.parent / "app"
        folder.mkdir()
        (folder / "7.apk").write_bytes(b"build")
        (folder / "latest.json").write_text(json.dumps({"version_code": 7, "version_name": "0.7", "size": 5, "sha256": "x", "signer": "y"}))

    def link(self):
        page = self.page.post(f"{self.here}/app-link")
        self.assertEqual(page.status, 200)
        return page.find(r'id="link"[^>]* value="([^"]+)"').removeprefix(self.s.base)

    def apk(self, link):
        try:
            with urllib.request.urlopen(f"{self.s.base}{link}/coach.apk") as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, None

    def test_it_opens_a_page_that_gives_the_app_and_then_opens_it(self):
        link = self.link()
        phone = Browser(self.s)
        page = phone.get(link)
        self.assertEqual((page.status, page.html.count('class="b')), (200, 2))
        self.assertEqual(page.find(r'href="([^"]*apk)"'), f"{link}/coach.apk")
        # The app knows no server until then.
        self.assertEqual(page.find(r'href="(coach:[^"]*)"'), "coach://pair?server=" + self.s.base.replace(":", "%3A").replace("/", "%2F"))
        # A preview or a download that stopped uses nothing up.
        for _ in range(3):
            self.assertEqual(self.apk(link), (200, b"build"))
        self.assertEqual(phone.get(link).status, 200)

    def test_after_48_hours_it_gives_neither_the_button_nor_the_app(self):
        link = self.link()
        self.s.clock.advance(hours=47, minutes=59)
        self.assertEqual((Browser(self.s).get(link).status, self.apk(link)[0]), (200, 200))
        self.s.clock.advance(minutes=1)
        for dead in (link, "/start/made-up"):
            page = Browser(self.s).get(dead)
            self.assertEqual((page.status, "coach.apk" in page.html, "coach:" in page.html), (410, False, False))
            self.assertEqual(self.apk(dead), (404, None))
        self.assertEqual(self.apk("/start/")[0], 410)
        self.coach.store.housekeeping(self.s.clock())
        self.assertEqual(self.coach.store.read("SELECT * FROM app_link"), [])

    def test_it_gives_nothing_else(self):
        link = self.link()
        secret = link.removeprefix("/start/")
        phone = Browser(self.s)
        page = phone.get(link)
        for word in ("Folake", "Mum", "code"):
            self.assertNotIn(word, page.text)
        for path in (f"/in/{secret}", f"/move/{secret}", f"/join/{secret}"):
            self.assertEqual(phone.get(path).status, 410)
        self.assertEqual(self.s.call("GET", "/today", token=secret)[0], 401)
        self.assertEqual(self.s.call("POST", "/pair", {"code": secret})[0], 403)

    def test_the_secret_isnt_stored(self):
        secret = self.link().removeprefix("/start/")
        self.assertNotIn(secret, str(self.coach.store.read("SELECT * FROM app_link")))

    def test_a_build_on_trial_isnt_given(self):
        link = self.link()
        folder = self.s.path.parent / "app"
        (folder / "8.apk").write_bytes(b"trial")
        (folder / "trial-8.json").write_text(json.dumps({"version_code": 8, "version_name": "0.8", "size": 5, "sha256": "x", "signer": "y"}))
        self.assertEqual(self.apk(link), (200, b"build"))

    def test_without_a_published_app_there_is_nothing_to_send(self):
        link = self.link()
        self.coach.app.latest = lambda trials=False: None
        self.assertEqual(self.page.post(f"{self.here}/app-link").status, 409)
        self.assertNotIn("coach.apk", Browser(self.s).get(link).html)

    def test_only_the_admin_makes_one(self):
        amara = Browser(self.s)
        amara.post("/in/" + self.coach.new_sign_in_link(self.amara))
        for browser in (amara, Browser(self.s)):
            self.assertNotIn("/start/", browser.post(f"{self.here}/app-link").html)
        self.assertEqual(self.coach.store.read("SELECT * FROM app_link"), [])


class FollowTests(Phones):
    def follow(self):
        return self.look(f"{self.here}/setup")

    def test_it_is_beside_the_pairing_code(self):
        self.assertIn(f'href="{self.here}/setup"', self.page.post(f"{self.here}/pair").html)

    def test_each_step_is_done_or_not_yet(self):
        self.report(notifications=False, setup={"samsung_battery": True, "samsung_health": False})
        page = self.follow()
        for line in ("4 of 6 steps done.", "Health readings Done", "Notifications Not yet", "Updates Done", "Samsung Health Not yet",
                     "Samsung’s battery saver Done. ", "says so; the app can’t check"):
            self.assertIn(line, page)
        self.assertNotIn("watch", page)

    def test_a_step_shows_as_soon_as_the_phone_says_so_and_opens_again(self):
        self.report(battery_exempt=False)
        self.assertIn("Running in the background Not yet", self.follow())
        self.report()
        self.assertIn("Running in the background Done", self.follow())
        self.report(battery_exempt=False)
        self.assertIn("Running in the background Not yet", self.follow())

    def test_the_page_looks_again_by_itself(self):
        self.report()
        self.assertRegex(self.page.get(f"{self.here}/setup").html, '<meta http-equiv="refresh" content="[0-9];url=[?]again">')

    def test_looking_again_by_itself_doesnt_keep_the_admin_page_open(self):
        self.report()
        opened = self.page.get(f"{self.here}/setup")
        again = f"{self.here}/setup" + opened.find('content="[0-9];url=([^"]+)"')
        for _ in range(9):
            self.s.clock.advance(minutes=1)
            self.assertIn("steps done", self.page.get(again).text)
        self.s.clock.advance(minutes=1)
        page = self.page.get(again)
        self.assertIn("Enter your code", page.text)
        # The code screen stays, so a code can be typed.
        self.assertNotIn("refresh", page.html)

    def test_health_readings_need_every_type_and_the_background(self):
        for change in ({"health": {"steps": True, "sleep": False}}, {"background": False}, {"health": None, "background": None}, {"health": {}}):
            with self.subTest(change):
                self.report(**change)
                self.assertIn("Health readings Not yet", self.follow())

    def test_the_watchs_steps_are_there_once_the_phone_names_them(self):
        self.report(setup={**SAMSUNG, "watch_help": False, "blood_pressure": True})
        page = self.follow()
        self.assertIn("Help from the watch Not yet. The app can’t check this one", page)
        self.assertIn("Blood pressure Done", page)

    def test_it_waits_for_a_phone_and_then_for_the_answers(self):
        self.report()
        # What is known is about the phone before, so it isn't shown for the new one.
        code = self.coach.new_pairing_code(circle=self.circle)
        self.assertIn("Waiting for the code", self.follow())
        with self.coach.store.transaction() as db:
            db.execute("DELETE FROM consent WHERE circle_id = ?", (self.circle,))
        token = self.s.call("POST", "/pair", {"code": code})[1]["token"]
        self.assertIn("once the questions about data are answered", self.follow())
        self.assertEqual(self.s.call("POST", "/phone/report", REPORT, token=token)[0], 428)
        self.assertNotIn("Done.", self.follow())

    def test_a_code_left_over_doesnt_hide_the_steps_of_the_phone_that_was_paired(self):
        first = self.coach.new_pairing_code(circle=self.circle)
        self.s.clock.advance(minutes=1)
        self.app = CircleApi(self, self.s, self.circle)  # with a second code
        self.report()
        self.assertIn("4 of 4 steps done", self.follow())
        # Nor can it put another phone in its place.
        self.assertEqual(self.s.call("POST", "/pair", {"code": first})[0], 403)
        self.report()

    def test_nor_those_of_a_phone_moved_to_with_the_square(self):
        self.coach.new_pairing_code(circle=self.circle)
        code = self.app.ok("POST", "/phone/move", {})["code"]
        token = "n" * 43
        number = self.s.call("POST", "/phone/move/scan", {"code": code, "token": token})[1]["number"]
        self.assertEqual(self.app.ok("POST", "/phone/move/pick", {"number": number})["result"], "moved")
        self.assertEqual(self.s.call("POST", "/phone/report", REPORT, token=token)[0], 200)
        self.assertIn("4 of 4 steps done", self.follow())

    def test_a_code_for_a_read_only_token_is_left_alone(self):
        code = self.coach.new_pairing_code(read_only=True)
        self.s.pair()
        self.assertEqual(self.s.call("POST", "/pair", {"code": code})[0], 200)

    def test_a_new_phone_starts_with_nothing_done(self):
        self.report(setup={"samsung_battery": True, "samsung_health": True})
        self.app = CircleApi(self, self.s, self.circle)
        self.assertNotIn("steps done", self.follow())
        self.report(setup=SAMSUNG)
        self.assertIn("4 of 6 steps done", self.follow())

    def test_no_phone(self):
        self.coach.unpair(self.coach.store.phones(self.coach.circle(self.circle).data.owner_id)[0][0])
        self.assertIn("No phone is paired", self.follow())
        self.assertNotIn("Follow the setup", self.on_page())

    def test_the_circles_page_says_how_many_are_done(self):
        self.report(setup=SAMSUNG)
        self.assertIn("Follow the setup 4 of 6 steps done", self.on_page())

    def test_what_isnt_yes_or_no_is_refused_and_an_unknown_step_left_out(self):
        for setup in ([], "x", {"samsung_health": 1}, {"samsung_health": None}):
            with self.subTest(setup):
                self.assertEqual(self.s.call("POST", "/phone/report", {**REPORT, "setup": setup}, token=self.app.token)[0], 400)
        self.report(setup={"zz-new": True, "health": False})
        self.assertIn("4 of 4 steps done", self.follow())

    def test_what_to_ask_names_the_step_unless_the_app_is_older(self):
        off = {"health": {"steps": False, "sleep": True}, "battery_exempt": False, "notifications": False, "installs": False}
        self.report(**off, setup={})
        page = self.on_page()
        for step in ("Health readings", "Running in the background", "Notifications", "Updates"):
            self.assertIn(f"tap “Set up this phone”, then “{step}”", page)
        self.assertNotIn("Allow notifications", page)
        self.report(**off)
        self.assertNotIn("Set up this phone", self.on_page())

    def test_only_the_admin_follows(self):
        self.report()
        amara = Browser(self.s)
        amara.post("/in/" + self.coach.new_sign_in_link(self.amara))
        self.assertNotIn("steps done", amara.get(f"{self.here}/setup").text)


if __name__ == "__main__":
    unittest.main()
