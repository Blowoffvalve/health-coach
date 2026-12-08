import unittest

from tests.harness import Server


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
