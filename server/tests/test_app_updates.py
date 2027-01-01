"""Publishing a build of the app, and phones fetching it (#101)."""
import hashlib
import json
import os
import subprocess
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from coach import schema
from coach.app_release import MOVED_KEYS, AppReleases, NotPublished
from tests.harness import Server

KEY, OTHER_KEY = "a1" * 32, "b2" * 32
SERVER = Path(__file__).resolve().parent.parent


class AppUpdates(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server())
        self.data = self.s.path.parent

    def upload(self, content=b"build", name="incoming.apk"):
        path = self.data / name
        path.write_bytes(content)
        return path

    def publish(self, version, content=b"build", signer=KEY, sha256=None, trial=False):
        AppReleases(self.data / "app").publish(self.upload(content), version, "0.5",
                                               sha256 or hashlib.sha256(content).hexdigest(), signer, trial)

    def latest(self, token):
        return self.s.call("GET", "/app", token=token)

    def apk(self, token=None):
        """(status, body, headers) of GET /app/apk."""
        request = urllib.request.Request(self.s.base + "/app/apk")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, answer.read(), answer.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers


class RouteTests(AppUpdates):
    def test_with_nothing_published_it_says_so(self):
        token = self.s.pair()
        self.assertEqual(self.latest(token), (200, {"latest": None}))
        self.assertEqual(self.apk(token)[0], 404)

    def test_a_phone_gets_the_latest_version_and_its_apk(self):
        token = self.s.pair()
        self.publish(7, b"seven")
        self.publish(8, b"eight!")
        self.assertEqual(self.latest(token), (200, {"latest": {
            "version_code": 8, "version_name": "0.5", "size": 6, "sha256": hashlib.sha256(b"eight!").hexdigest()}}))
        status, body, headers = self.apk(token)
        self.assertEqual((status, body), (200, b"eight!"))
        self.assertEqual(headers["Content-Length"], "6")
        self.assertEqual(headers["Content-Type"], "application/vnd.android.package-archive")

    def test_without_a_valid_token_neither_the_version_nor_the_apk(self):
        old = self.s.pair()
        self.s.pair()  # a person has one phone, so this unpairs the first
        self.publish(7, b"seven")
        for token in (None, "wrong", old):
            with self.subTest(token):
                self.assertEqual(self.latest(token), (401, {"error": "missing or unknown app token"}))
                status, body, _ = self.apk(token)
                self.assertEqual((status, json.loads(body)), (401, {"error": "missing or unknown app token"}))

    def test_phones_of_any_circle_or_none_get_it(self):
        self.publish(7, b"seven")
        other_circle = self.s.pair(self.s.coach.new_circle("Folake"))
        code = self.s.coach.new_pairing_code(person=self.s.coach.new_person("a caregiver"))
        no_circle = self.s.call("POST", "/pair", {"code": code})[1]["token"]
        for token in (other_circle, no_circle):
            self.assertEqual(self.latest(token)[1]["latest"]["version_code"], 7)
            self.assertEqual(self.apk(token)[:2], (200, b"seven"))


class TrialTests(AppUpdates):
    def setUp(self):
        super().setUp()
        self.admin, self.other = self.s.pair(), self.s.pair(self.s.coach.new_circle("Folake"))

    def versions(self):
        """What the admin's phone and another one are told, checked against the APK each gets."""
        told = []
        for token in (self.admin, self.other):
            latest = self.latest(token)[1]["latest"]
            told.append(latest and latest["version_code"])
            if latest:
                self.assertEqual(hashlib.sha256(self.apk(token)[1]).hexdigest(), latest["sha256"])
        return told

    def test_a_build_on_trial_is_for_the_admin_only(self):
        self.publish(7, b"seven", trial=True)
        self.assertEqual(self.versions(), [7, None])
        self.assertEqual(self.apk(self.other)[0], 404)
        self.publish(8, b"eight")
        self.publish(9, b"nine", trial=True)
        self.assertEqual(self.versions(), [9, 8])

    def test_released_it_goes_to_every_phone_and_newer_trials_stay(self):
        self.publish(7, b"seven")
        for version in (8, 9, 10):
            self.publish(version, str(version).encode(), trial=True)
        AppReleases(self.data / "app").release(9)
        self.assertEqual(self.versions(), [10, 9])
        self.assertEqual(sorted(p.name for p in (self.data / "app").iterdir()),
                         ["10.apk", "7.apk", "9.apk", "latest.json", "trial-10.json"])

    def test_only_a_build_on_trial_can_be_released(self):
        self.publish(7, b"seven", trial=True)
        releases = AppReleases(self.data / "app")
        releases.release(7)
        self.assertEqual(releases.release(7).version_code, 7)  # again, after one that broke off
        for version in (6, 8):
            with self.assertRaisesRegex(NotPublished, "not on trial"):
                releases.release(version)

    def test_a_build_must_be_newer_than_the_one_on_trial(self):
        self.publish(8, b"eight", trial=True)
        with self.assertRaisesRegex(NotPublished, "7 is not higher than the published 8"):
            self.publish(7, b"seven")
        self.assertEqual(self.versions(), [8, None])


class KeyBackupTests(AppUpdates):
    def to_dos(self, token):
        self.s.coach.tick()
        return [r["id"] for r in self.s.call("GET", "/reminders", token=token)[1]["reminders"]]

    def test_the_admin_is_told_once_to_back_up_the_key_after_the_first_build(self):
        admin, other = self.s.pair(), self.s.pair(self.s.coach.new_circle("Folake"))
        self.assertNotIn("back-up-signing-key", self.to_dos(admin))
        self.publish(7)
        self.assertIn("back-up-signing-key", self.to_dos(admin))
        self.assertNotIn("back-up-signing-key", self.to_dos(other))
        self.assertEqual(self.s.call("POST", "/reminders/back-up-signing-key/done", {}, token=admin)[0], 200)
        self.publish(8)
        self.assertNotIn("back-up-signing-key", self.to_dos(admin))

    def about_the_old_key(self, done_utc=None):
        self.s.coach.circle(1).data.add("to_do", id="back-up-app-key", title="Back up the app's signing key", body="", done_utc=done_utc,
                                        due_utc=schema.utc_text(self.s.clock()))

    def test_the_new_keys_to_do_replaces_an_open_one_about_the_old_key(self):
        admin, (old, new) = self.s.pair(), MOVED_KEYS
        self.about_the_old_key()
        self.publish(7, signer=old)
        self.assertEqual(self.to_dos(admin), ["back-up-app-key"])
        self.publish(8, signer=new, trial=True)  # the admin's phone has the new key from here on
        self.assertEqual(self.to_dos(admin), ["back-up-signing-key"])

    def test_who_backed_up_the_old_key_is_told_about_the_new_one(self):
        admin = self.s.pair()
        self.about_the_old_key(done_utc="2026-12-27T00:00:00Z")
        self.publish(8, signer=MOVED_KEYS[1])
        self.assertEqual(self.to_dos(admin), ["back-up-signing-key"])


class PublishTests(AppUpdates):
    def assert_refused(self, why, *args, **kwargs):
        with self.assertRaisesRegex(NotPublished, why):
            self.publish(*args, **kwargs)
        self.assertEqual(self.latest(self.s.pair())[1]["latest"]["version_code"], 7)
        self.assertEqual(self.apk(self.s.pair())[1], b"seven")

    def test_a_version_that_isnt_higher_is_refused(self):
        self.publish(7, b"seven")
        self.assert_refused("7 is not higher than the published 7", 7, b"again")
        self.assert_refused("6 is not higher than the published 7", 6, b"six")

    def test_the_same_build_again_changes_nothing(self):
        self.publish(7, b"seven")
        self.publish(7, b"seven")
        self.publish(8, b"eight", trial=True)
        self.publish(8, b"eight", trial=True)
        self.assertEqual(self.apk(self.s.pair())[1], b"eight")
        self.assertEqual(self.apk(self.s.pair(self.s.coach.new_circle("Folake")))[1], b"seven")
        self.assertFalse((self.data / "incoming.apk").exists())

    def test_versions_compare_as_numbers(self):
        self.publish(9)
        self.publish(10)
        self.assertEqual(self.latest(self.s.pair())[1]["latest"]["version_code"], 10)

    def test_a_build_signed_with_another_key_is_refused(self):
        self.publish(7, b"seven")
        self.assert_refused("another key", 8, b"eight", signer=OTHER_KEY)

    def test_the_apps_key_changed_once_and_never_back(self):
        old, new = MOVED_KEYS
        self.publish(7, b"seven", signer=old)
        self.publish(8, b"eight", signer=new, trial=True)
        for other in (old, KEY):
            with self.assertRaisesRegex(NotPublished, "another key"):
                self.publish(9, b"nine", signer=other)
        self.publish(9, b"nine", signer=new)
        self.assertEqual(self.latest(self.s.pair())[1]["latest"]["version_code"], 9)

    def test_a_damaged_upload_is_refused(self):
        self.publish(7, b"seven")
        self.assert_refused("damaged", 8, b"eig", sha256=hashlib.sha256(b"eight").hexdigest())

    def test_a_refused_upload_isnt_kept(self):
        self.publish(7, b"seven")
        with self.assertRaises(NotPublished):
            self.publish(7)
        self.assertFalse((self.data / "incoming.apk").exists())

    def test_a_phone_still_downloading_the_last_build_can_finish(self):
        for version in (7, 8, 9):
            self.publish(version, str(version).encode())
        # The one before the latest stays, in case a phone has just been told to fetch it; older ones go.
        self.assertEqual(sorted(p.name for p in (self.data / "app").glob("*.apk")), ["8.apk", "9.apk"])

    def test_the_command_publishes_and_says_why_not(self):
        def run(version, *options):
            apk = self.upload(b"eight")
            return subprocess.run(
                [sys.executable, "-m", "coach", "publish-app", str(apk), str(version), "0.5",
                 hashlib.sha256(b"eight").hexdigest(), KEY, *options],
                cwd=SERVER, capture_output=True, text=True, env={**os.environ, "COACH_DB": str(self.s.path)})
        done = run(8)
        self.assertEqual((done.returncode, done.stdout), (0, "Published version 8 (0.5).\n"), done.stderr)
        self.assertEqual(self.latest(self.s.pair())[1]["latest"]["version_code"], 8)
        self.assertIn("for the admin only", run(9, "--trial").stdout)
        self.assertEqual(self.latest(self.s.pair(self.s.coach.new_circle("Folake")))[1]["latest"]["version_code"], 8)
        released = subprocess.run([sys.executable, "-m", "coach", "release-app", "9"], cwd=SERVER, capture_output=True,
                                  text=True, env={**os.environ, "COACH_DB": str(self.s.path)})
        self.assertEqual(released.stdout, "Released version 9 (0.5) to every phone.\n", released.stderr)
        again = run(8)
        self.assertEqual((again.returncode, again.stderr), (1, "Not published: version 8 is not higher than the published 9\n"))


if __name__ == "__main__":
    unittest.main()
