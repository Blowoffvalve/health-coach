"""Alerts to caregivers' browsers: turning them on, on an iPhone too, and what is sent to the push services (#56, #57)."""
import base64
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from coach.push import Gone, PushError, WebPush, is_allowed
from tests.harness import Browser, Server
from tests.test_web_sign_in import IPHONE, NOW, Web

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils
except ImportError:
    ec = None

FCM = "https://fcm.googleapis.com/fcm/send/abc"


class TurnOnTests(Web):
    def setUp(self):
        super().setUp()
        self.browser.post(self.link())

    def test_a_caregiver_turns_them_on_from_your_people(self):
        self.assertIn("/get-alerts", self.browser.get("/").html)
        page = self.browser.get("/get-alerts")
        self.assertIn('data-key="test-key"', page.html)
        self.assertIn("It never shows a name, medicine or reading", page.text)
        self.assertIn("Alerts are on", self.browser.post("/get-alerts", endpoint=FCM, zone="America/New_York").text)
        self.assertNotIn("/get-alerts", self.browser.get("/").html)
        # Where the browser is changes nothing: they are asked (#93).
        self.assertEqual(self.coach.store.preferences(self.amara).time_zone, "UTC")

    def test_the_server_only_ever_sends_to_the_approved_push_services(self):
        self.assertTrue(is_allowed("https://web.push.apple.com/QGuQ"))
        for endpoint in ("", "http://fcm.googleapis.com/x", "https://fcm.googleapis.com.evil.example/x", "https://evil.example/fcm.googleapis.com",
                         "https://fcm.googleapis.com@evil.example/x", "https://fcm.googleapis.com:8080/x", "http://127.0.0.1:8765/admin",
                         "https://updates.push.services.mozilla.com/wpush/v2/x", "https://[", FCM + "\n", FCM + "x" * 1000):
            self.assertFalse(is_allowed(endpoint), endpoint)
            self.assertEqual(self.browser.post("/get-alerts", endpoint=endpoint, zone="UTC").status, 400, endpoint)

    def test_only_someone_who_cares_for_somebody_can(self):
        self.assertEqual(Browser(self.s).get("/get-alerts").status, 401)
        owner = Browser(self.s)
        owner.post(self.link(self.coach.circle(self.circle).data.owner_id))
        for path in ("/get-alerts", "/preferences"):
            self.assertEqual(owner.get(path).status, 404)

    def test_an_iphones_home_screen_opens_signed_in(self):
        phone = Browser(self.s, IPHONE)
        phone.post(self.link())
        page = phone.get("/get-alerts")
        self.assertIn("Add to Home Screen", page.text)
        # The page on the Home Screen has none of Safari's cookies.
        manifest = json.loads(Browser(self.s, IPHONE).get(page.find('rel="manifest" href="([^"]+)"')).html)
        self.assertEqual(manifest["display"], "standalone")
        app = Browser(self.s, IPHONE)
        self.assertIn("Sign in", app.get(manifest["start_url"]).text)
        app.post(manifest["start_url"])
        # It opens at the same address ever after, also once the link is gone.
        self.assertIn("Your people", app.get(manifest["start_url"]).text)
        self.s.clock.advance(days=3)
        self.coach.tick()
        self.assertIn("Your people", app.get(manifest["start_url"]).text)
        self.assertEqual(json.loads(app.get("/app.webmanifest?in=../../evil").html)["start_url"], "/")

    def test_the_words_come_from_the_page_and_nothing_else(self):
        script = Browser(self.s).get("/push.js")
        self.assertIn("text/javascript", script.headers["Content-Type"])
        self.assertIn("There’s an alert for you", script.html)
        self.assertNotIn("e.data", script.html)

    def test_preferences_are_checked(self):
        good = {"quiet_start": "22:00", "quiet_end": "07:00", "cadence": "daily", "zone": "UTC"}
        for wrong in ({"quiet_start": ""}, {"quiet_end": "22:00"}, {"quiet_start": "25:00"}, {"cadence": "hourly"}):
            self.assertEqual(self.browser.post("/preferences", **{**good, **wrong}).status, 400, wrong)
        self.browser.post("/preferences", **{**good, "zone": "../etc/passwd"})
        prefers = self.coach.store.preferences(self.amara)
        self.assertEqual((prefers.quiet_start, prefers.time_zone), ("22:00", "UTC"))
        self.assertIn('name="quiet_start" value="22:00"', self.browser.get("/preferences").html)


class WithoutHttpsTests(unittest.TestCase):
    def test_a_server_that_cant_send_them_says_so(self):
        with Server(start=NOW, rules=[], web_push=None) as s:
            person = s.coach.new_person("zz")
            s.coach.add_caregiver(1, person, "Amara")
            s.coach.allow_caregiver(1, person)
            browser = Browser(s)
            browser.post("/in/" + s.coach.new_sign_in_link(person))
            self.assertIn("This server can’t send alerts", browser.get("/get-alerts").text)
            s.coach.send_pushes()


@unittest.skipIf(ec is None, "cryptography isn't installed")
class WebPushTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.got, self.status = [], 201
        test = self

        class Service(BaseHTTPRequestHandler):
            def do_POST(self):
                test.got.append((self.headers, self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(test.status)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Service)
        threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.address = f"http://127.0.0.1:{self.http.server_address[1]}"
        self.push = WebPush(self.folder / "key.pem", "https://coach.example")

    def test_it_is_signed_by_the_key_browsers_signed_up_with_and_has_no_content(self):
        self.push.send(self.address + "/abc")
        [(headers, body)] = self.got
        self.assertEqual(body, b"")
        token, key = (part.split("=", 1)[1] for part in headers["Authorization"].removeprefix("vapid ").split(", "))
        self.assertEqual(key, self.push.public_key)
        decode = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        head, claims, signature = token.split(".")
        signature = decode(signature)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode(key)).verify(
            utils.encode_dss_signature(int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")),
            f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
        claims = json.loads(decode(claims))
        self.assertEqual((claims["aud"], claims["sub"]), (self.address, "https://coach.example"))

    def test_the_key_stays_the_same_and_only_the_server_can_read_it(self):
        self.assertEqual(WebPush(self.folder / "key.pem", "https://coach.example").public_key, self.push.public_key)
        self.assertEqual((self.folder / "key.pem").stat().st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["key.pem"])

    def test_a_browser_that_is_gone_is_told_from_a_service_that_is_down(self):
        for self.status, error in ((410, Gone), (404, Gone), (500, PushError), (429, PushError)):
            with self.assertRaises(error) as raised:
                self.push.send(self.address)
            self.assertEqual(isinstance(raised.exception, Gone), error is Gone)
            self.assertNotIn("127.0.0.1", str(raised.exception))
        with self.assertRaises(PushError):
            self.push.send("http://127.0.0.1:1/x")


if __name__ == "__main__":
    unittest.main()
