import http.client
import sqlite3
import tempfile
import threading
import tracemalloc
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from coach import limits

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


class ProxyTests(unittest.TestCase):
    """On the public server every request arrives from the proxy beside it, which says who really sent it."""

    def guess(self, s, came_from):
        request = urllib.request.Request(s.base + "/pair", b'{"code": "00000000x"}', {"X-Forwarded-For": came_from})
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def test_one_callers_wrong_codes_dont_block_another(self):
        with Server() as s:
            self.assertEqual([self.guess(s, "203.0.113.7") for _ in range(6)], [403] * 5 + [429])
            self.assertEqual(self.guess(s, "203.0.113.8"), 403)

    def test_only_what_the_proxy_itself_added_counts(self):
        with Server() as s:
            self.assertEqual([self.guess(s, f"198.51.100.{n}, 203.0.113.7") for n in range(6)], [403] * 5 + [429])

    def test_one_ipv6_network_is_one_caller(self):
        # A home or a server gets a whole /64, so it could otherwise use a new address for every guess.
        with Server() as s:
            self.assertEqual([self.guess(s, f"2001:db8:1:2::{n}") for n in range(1, 7)], [403] * 5 + [429])
            self.assertEqual(self.guess(s, "2001:db8:1:3::1"), 403)


class LargeBodyTests(unittest.TestCase):
    """On the public server anyone can send anything: only a paired phone's uploads are kept in memory."""

    def post(self, s, path, size, token=""):
        connection = http.client.HTTPConnection(s.base.removeprefix("http://"), timeout=5)
        self.addCleanup(connection.close)
        connection.request("POST", path, b" " * size, {"Authorization": f"Bearer {token}"})
        return connection.getresponse().status

    def test_a_strangers_upload_is_refused_without_being_kept(self):
        with Server() as s:
            tracemalloc.start()
            self.addCleanup(tracemalloc.stop)
            sent = 8 * 1024 * 1024
            body = b" " * sent
            tracemalloc.reset_peak()
            before = tracemalloc.get_traced_memory()[0]
            connection = http.client.HTTPConnection(s.base.removeprefix("http://"), timeout=5)
            self.addCleanup(connection.close)
            connection.request("POST", "/meals", body)
            self.assertEqual(connection.getresponse().status, 401)
            self.assertLess(tracemalloc.get_traced_memory()[1] - before, sent / 2)

    def test_a_pairing_request_has_no_reason_to_be_large(self):
        with Server() as s:
            self.assertEqual(self.post(s, "/pair", 100_000), 413)

    def test_a_paired_phones_large_upload_still_arrives(self):
        with Server() as s:
            self.assertEqual(self.post(s, "/samples", 1_000_000, s.pair()), 400)  # read, and it isn't JSON


class GuessingTests(unittest.TestCase):
    """Wrong pairing codes are refused before guessing becomes practical."""

    def setUp(self):
        self.s = self.enterContext(Server())

    def guess(self, code="wrong", caller="10.0.0.1"):
        return self.s.coach.handle("POST", "/pair", {}, b'{"code": "%s"}' % code.encode(), caller)

    def test_after_five_wrong_codes_even_the_right_one_is_refused_until_ten_minutes_pass(self):
        for _ in range(5):
            self.assertEqual(self.s.call("POST", "/pair", {"code": "wrong"})[0], 403)
            self.s.clock.advance(minutes=1)
        code = self.s.coach.new_pairing_code()
        self.assertEqual(self.s.call("POST", "/pair", {"code": code}),
                         (429, {"error": "too many wrong codes; try again in 5 min"}))
        self.s.clock.advance(minutes=5)
        self.assertEqual(self.s.call("POST", "/pair", {"code": code})[0], 200)

    def test_one_caller_doesnt_stop_another_from_pairing(self):
        while self.guess()[0] == 403:
            pass
        self.assertEqual(self.guess(self.s.coach.new_pairing_code(), "10.0.0.2")[0], 200)

    def test_guessing_from_many_addresses_is_stopped_too(self):
        statuses = [self.guess(caller=f"10.0.1.{n}")[0] for n in range(limits.OVERALL + 1)]
        self.assertEqual((statuses.count(403), statuses[-1]), (limits.OVERALL, 429))

    def test_guesses_sent_together_count_like_guesses_in_turn(self):
        statuses = []
        threads = [threading.Thread(target=lambda: statuses.append(self.guess()[0])) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((statuses.count(403), statuses.count(429)), (5, 15))

    def test_right_codes_dont_count(self):
        for _ in range(limits.PER_CALLER + 1):
            self.assertEqual(self.guess(self.s.coach.new_pairing_code())[0], 200)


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
            with Server(db=db, agreed=True) as s:
                token = s.pair()
                self.assertEqual(s.call("PUT", "/settings/meal-windows", {"windows": []}, token=token)[0], 200)
