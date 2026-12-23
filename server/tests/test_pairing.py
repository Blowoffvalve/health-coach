import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.harness import Server, Stream


class PairingTests(unittest.TestCase):
    def test_code_shown_on_server_buys_a_token_that_opens_the_api(self):
        with Server() as s:
            code = s.coach.new_pairing_code()
            status, body = s.call("POST", "/pair", {"code": code})
            self.assertEqual(status, 200)
            status, _ = s.call("GET", "/today?zone=UTC", token=body["token"])
            self.assertEqual(status, 200)

    def test_requests_without_a_valid_token_are_rejected(self):
        with Server() as s:
            s.pair()
            self.assertEqual(s.call("GET", "/today?zone=UTC")[0], 401)
            self.assertEqual(s.call("GET", "/today?zone=UTC", token="made-up")[0], 401)
            self.assertEqual(s.call("POST", "/samples", {"zone": "UTC", "samples": []}, token="made-up")[0], 401)

    def test_a_code_works_once(self):
        with Server() as s:
            code = s.coach.new_pairing_code()
            self.assertEqual(s.call("POST", "/pair", {"code": code})[0], 200)
            status, body = s.call("POST", "/pair", {"code": code})
            self.assertEqual(status, 403)
            self.assertNotIn("token", body)

    def test_a_code_expires_after_ten_minutes(self):
        with Server() as s:
            code = s.coach.new_pairing_code()
            s.clock.advance(minutes=10, seconds=1)
            self.assertEqual(s.call("POST", "/pair", {"code": code})[0], 403)

    def test_a_wrong_code_gets_no_token(self):
        with Server() as s:
            s.coach.new_pairing_code()
            self.assertEqual(s.call("POST", "/pair", {"code": "00000000x"})[0], 403)


class ReadOnlyTokenTests(unittest.TestCase):
    """A read-only token (`python -m coach pair-code --read-only`): for looking at the data from elsewhere than the
    phone, without being able to change it."""

    def read_only_token(self, s):
        status, body = s.call("POST", "/pair", {"code": s.coach.new_pairing_code(read_only=True)})
        self.assertEqual(status, 200)
        return body["token"]

    def test_it_reads_what_the_app_reads(self):
        with Server() as s:
            token = self.read_only_token(s)
            for path in ("/today?zone=UTC", "/settings/meal-windows", "/meals?zone=UTC", "/notifications?zone=UTC",
                         "/status", "/rises?zone=UTC"):
                with self.subTest(path):
                    self.assertEqual(s.call("GET", path, token=token)[0], 200)

    def test_it_changes_nothing(self):
        with Server() as s:
            token = self.read_only_token(s)
            refused = [("POST", "/samples", {"zone": "UTC", "samples": []}),
                       ("PUT", "/settings/meal-windows", {"windows": []}),
                       ("POST", "/notifications/test", {}),
                       ("PUT", "/settings/walk-times", {"times": []})]
            for method, path, body in refused:
                with self.subTest(path):
                    status, answer = s.call(method, path, body, token=token)
                    self.assertEqual((status, answer), (403, {"error": "this token can only read"}))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=self.read_only_token(s))[1]["windows"], None)
            self.assertEqual(s.call("GET", "/status", token=token)[1]["last_upload"], None)

    def test_it_cant_take_the_phones_notifications(self):
        # The stream marks what it sends as delivered: a second reader would take messages meant for the phone.
        with Server() as s:
            with Stream(s, self.read_only_token(s)) as stream:
                self.assertEqual(stream.status, 403)

    def test_the_phones_token_still_does_everything(self):
        with Server() as s:
            token = s.pair()
            self.read_only_token(s)
            self.assertEqual(s.call("PUT", "/settings/meal-windows", {"windows": []}, token=token)[0], 200)

    def test_tokens_paired_before_read_only_ones_existed_keep_full_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "coach.db"
            old = sqlite3.connect(db)
            old.executescript("CREATE TABLE pairing_code (code_hash TEXT PRIMARY KEY, expires_at TEXT NOT NULL);"
                              "CREATE TABLE app_token (token_hash TEXT PRIMARY KEY, created_at TEXT NOT NULL);")
            old.close()
            with Server(db=db) as s:
                token = s.pair()
                self.assertEqual(s.call("PUT", "/settings/meal-windows", {"windows": []}, token=token)[0], 200)
