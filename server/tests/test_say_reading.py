"""Saying a blood pressure reading aloud (#158): what is heard, what is stored, the owner's yes to voice, and the cost."""
import base64
import contextlib
import io
import json
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from coach.errors import ApiError
from coach.model import ModelError
from coach.openai import OpenAI
from coach.speech import USD_A_MINUTE, cost, reading_in
from tests.harness import wav
from tests.test_blood_pressure import Pressure

SAID = {"audio": base64.b64encode(wav()).decode()}


class ReadingInTests(unittest.TestCase):
    def test_the_ways_people_say_a_reading(self):
        for said, reading in (
                ("One thirty-five over eighty-two.", (135, 82)), ("135 over 82", (135, 82)), ("135/82", (135, 82)), ("135 / 82.", (135, 82)),
                ("one hundred and thirty-five over eighty-two", (135, 82)), ("a hundred thirty five over eighty two", (135, 82)),
                ("1 35 over 82", (135, 82)), ("1:35 over 82", (135, 82)), ("one three five over eight two", (135, 82)),
                ("one oh five over seventy", (105, 70)), ("a hundred and five over seventy", (105, 70)), ("one hundred over sixty", (100, 60)),
                ("one eighty over one ten", (180, 110)), ("two ten over one hundred and twenty", (210, 120)), ("one twenty over eighty", (120, 80)),
                ("118 by 76", (118, 76)), ("135, 82", (135, 82)), ("135 82", (135, 82)), ("135-82", (135, 82)), ("One-nineteen over seventy-nine", (119, 79)),
                ("My blood pressure is 135 over 82, thank you.", (135, 82)), ("Oh, it's a high one: hmm", None),
                ("The upper number is 135 and the lower number is 82.", (135, 82)), ("Systolic 135, diastolic 82", (135, 82))):
            with self.subTest(said):
                self.assertEqual(reading_in(said), reading)

    def test_it_never_guesses(self):
        for said in ("", "Thank you.", "over", "135", "135 over", "over 82", "one thirty something over eighty-two", "about 135 over 82",
                     "135 over 82, no, 85", "135 over 82 or 83", "135 over 82, pulse 70", "at 9 it was 135 over 82", "82 over 135", "135 over 135",
                     "999 over 82", "135 over 5", "13582", "1135 over 82", "135.5 over 82", "1.35 over 82", "one thirty, five over eighty-two",
                     "eighty and two over sixty", "thirty hundred over eighty", "135 over 82 over 70", "minus 135 over 82", "not 135 over 82",
                     "135 bananas 82", "one two over one", "twenty thirty five over eighty", "1³5 over 82", "hundred over eighty"):
            with self.subTest(said):
                self.assertIsNone(reading_in(said))


class CostTests(unittest.TestCase):
    def test_by_the_second_begun(self):
        self.assertAlmostEqual(cost(wav(3)), 3 / 60 * USD_A_MINUTE)
        self.assertAlmostEqual(cost(wav(3.1)), 4 / 60 * USD_A_MINUTE)

    def test_only_a_short_recording_is_taken(self):
        for bad in (b"", b"RIFF", b"\xff\xd8\xff a photo", wav(0), wav(31)):
            with self.assertRaises(ApiError) as refused:
                cost(bad)
            self.assertEqual(refused.exception.status, 400)


class SayTests(Pressure):
    """The owner's phone; it is 15:00, and she said yes to everything."""

    def hear(self, said=None, expected=200):
        if said is not None:
            self.s.speech.said = said
        status, body = self.ask(self.phone, "POST", "/blood-pressure/say", SAID)
        self.assertEqual(status, expected, body)
        return body

    def confirm_it(self, heard, expected=200):
        status, body = self.ask(self.phone, "POST", "/blood-pressure/said", heard)
        self.assertEqual(status, expected, body)
        return body

    def voice(self, agreed):
        self.s.agree(self.circle, ai_speech=agreed)

    def owner_page(self):
        """The list as the app shows it."""
        return self.folake.get("/people/mine/blood-pressure/readings")

    def cost(self):
        return self.coach.store.speech_cost("2026-12")

    def test_it_is_read_back_and_stored_only_after_a_yes(self):
        answer = self.hear()
        self.assertEqual(answer, {"heard": {"systolic": 135, "diastolic": 82, "at": "2026-12-08T15:00:00.000Z"},
                                  "say": "I heard 135 over 82. Is that right?"})
        self.assertEqual(self.s.speech.recordings, [wav()])
        self.assertEqual(self.readings(), [])
        self.s.clock.advance(minutes=2)
        for _ in range(2):  # sent again after a lost answer
            self.assertEqual(self.confirm_it(answer["heard"]), {"very_high": False})
        self.assertEqual(self.readings(), ["135/82"])
        # When it was said, not when it was confirmed.
        self.assertIn("135/82 Today, 3 pm. Mum said it", self.sade.get(f"{self.here}/readings").text)
        self.assertIn("You said it", self.owner_page().text)

    def test_someone_who_chose_text_only_reads_it(self):
        self.folake.post("/people/mine/preferences", voice="0")
        answer = self.hear()
        self.assertEqual((answer["heard"]["systolic"], answer["say"]), (135, None))

    def test_what_isn_t_clear_is_no_reading(self):
        for said in ("", "one thirty something over eighty", "82 over 135"):
            self.assertEqual(self.hear(said), {"heard": None, "say": None})
        self.assertEqual(self.readings(), [])

    def test_after_a_no_nothing_is_recorded_or_sent(self):
        self.assertEqual(self.ask(self.phone, "GET", "/blood-pressure/say")[1], {"can": True})
        self.voice(False)
        self.assertEqual(self.ask(self.phone, "GET", "/blood-pressure/say")[1], {"can": False})
        self.hear(expected=403)
        self.assertEqual((self.s.speech.recordings, self.cost()), ([], 0))
        self.voice(True)
        self.hear()
        self.voice(False)  # asked again before every one
        self.hear(expected=403)
        self.assertEqual(len(self.s.speech.recordings), 1)

    def test_the_button_is_there_only_with_a_yes_and_in_the_owner_s_app(self):
        self.assertIn("Say a reading", self.owner_page().text)
        self.assertIn("Type in a reading", self.owner_page().text)
        for who in (self.sade, self.browser(self.coach.circle(self.circle).data.owner_id)):
            self.assertNotIn("Say a reading", who.get(f"{self.here}/readings").text)
        self.voice(False)
        self.assertNotIn("Say a reading", self.owner_page().text)
        self.assertIn("Type in a reading", self.owner_page().text)

    def test_without_a_key_on_the_server_they_type(self):
        self.coach.speech = None
        self.assertNotIn("Say a reading", self.owner_page().text)
        self.assertEqual(self.ask(self.phone, "GET", "/blood-pressure/say")[1], {"can": False})
        self.hear(expected=503)

    def test_an_app_from_before_it_gets_the_form(self):
        self.assertIn("Copy both numbers", self.folake.get(f"{self.here}/readings/say").text)

    def test_the_recording_and_the_words_are_neither_kept_nor_logged(self):
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.hear("my zebra says 135 over 82")
            self.s.speech.fail = True
            self.hear(expected=502)
        self.assertNotIn("zebra", log.getvalue() + "".join(self.dump_all()))
        self.assertNotIn("135", log.getvalue())
        self.assertNotIn(SAID["audio"][:40], "".join(self.dump_all()))

    def dump_all(self):
        with self.coach.store.transaction() as db:
            return list(db.iterdump())

    def test_a_very_high_one_shows_what_to_do_and_tells_the_caregivers(self):
        self.assertEqual(self.confirm_it(self.hear("one eighty-six over one twelve")["heard"]), {"very_high": True})
        self.assertIn("186/112 is a very high reading", self.folake.get(f"{self.here}/very-high").text)
        self.assertIn("very high", self.tayo.get(f"{self.at}/very-high").text)

    def test_what_can_t_be_right_isn_t_stored(self):
        at = self.s.clock.now
        for bad in ({}, {"systolic": 82, "diastolic": 135}, {"systolic": "135", "diastolic": 82}, {"systolic": True, "diastolic": 82},
                    {"at": "x"}, {"at": (at + timedelta(hours=1)).isoformat()}, {"at": "2026-12-08T15:00:00"}):
            sent = {"systolic": 135, "diastolic": 82, "at": at.isoformat(), **bad} if bad else {}
            self.confirm_it(sent, 400)
        self.assertEqual(self.readings(), [])

    def test_a_bad_recording_is_refused_and_costs_nothing(self):
        for bad in ({}, {"audio": "%"}, {"audio": base64.b64encode(b"x").decode()}):
            self.assertEqual(self.ask(self.phone, "POST", "/blood-pressure/say", bad)[0], 400)
        self.assertEqual((self.s.speech.recordings, self.cost()), ([], 0))

    def test_with_blood_pressure_off_there_is_none(self):
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertEqual(self.ask(self.phone, "GET", "/blood-pressure/say")[1], {"can": False})
        self.hear(expected=409)
        self.confirm_it({"systolic": 135, "diastolic": 82, "at": self.s.clock.now.isoformat()}, 409)
        self.assertEqual(self.s.speech.recordings, [])

    def test_it_can_be_removed_like_a_typed_one(self):
        self.confirm_it(self.hear()["heard"])
        self.assertIn("Mum said it", self.sade.get(f"{self.here}/readings/1/remove").text)
        self.sade.post(f"{self.here}/readings/1/remove")
        self.assertEqual(self.readings(), [])

    def test_what_it_costs_is_counted_with_the_rest_by_the_month(self):
        self.s.model.spent = 2.0
        self.hear()
        self.s.speech.fail = True  # one without an answer may be paid for too
        self.hear(expected=502)
        both = 2 * cost(wav())
        self.coach.check_spending()
        self.assertAlmostEqual(self.coach.costs.ai, 2 + both)
        self.coach.store.add_speech_cost("2026-12", 48)
        self.coach.check_spending()
        self.assertTrue(self.coach.costs.near_ceiling)
        self.s.clock.advance(days=24)  # January
        self.coach.check_spending()
        self.assertAlmostEqual(self.coach.costs.ai, 2)


class OpenAITests(unittest.TestCase):
    """The client against a local stand-in for OpenAI."""

    def setUp(self):
        test = self
        self.status, self.reply, self.requests = 200, b'{"text": "135 over 82", "usage": {"type": "tokens"}}', []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                test.requests.append((self.path, self.headers, self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(test.status)
                self.send_header("Content-Length", str(len(test.reply)))
                self.end_headers()
                self.wfile.write(test.reply)

            def log_message(self, *args):
                pass

        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=http.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        self.client = OpenAI("test-key", f"http://127.0.0.1:{http.server_address[1]}/v1", timeout=5)

    def test_it_sends_the_recording_and_nothing_that_says_whose_it_is_or_what_to_expect(self):
        self.assertEqual(self.client.write_down(wav(1)), "135 over 82")
        [(path, headers, body)] = self.requests
        self.assertEqual((path, headers["Authorization"]), ("/v1/audio/transcriptions", "Bearer test-key"))
        self.assertIn(wav(1), body)
        rest = body.replace(wav(1), b"").decode()
        self.assertIn('name="model"\r\n\r\ngpt-transcribe\r\n', rest)
        self.assertEqual(rest.count("Content-Disposition"), 4)
        for field in ("prompt", "keywords", "user"):
            self.assertNotIn(field, rest)

    def test_a_failure_is_a_model_error_that_says_nothing_of_what_was_said(self):
        for status, reply in ((500, b"zebra"), (401, b'{"error": {"message": "zebra"}}'), (200, b"zebra"), (200, b'{"txt": "zebra"}'),
                              (200, json.dumps({"text": ["zebra"]}).encode()), (200, b'["zebra"]')):
            self.status, self.reply = status, reply
            with self.subTest(reply), self.assertRaises(ModelError) as failed:
                self.client.write_down(wav(1))
            self.assertNotIn("zebra", str(failed.exception))


if __name__ == "__main__":
    unittest.main()
