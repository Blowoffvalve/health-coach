"""The OpenRouter client against a local stand-in for OpenRouter's chat completions endpoint."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from coach.model import MealItem, ModelError, Revision
from coach.openrouter import OpenRouter


class StandIn:
    """Answers POST /chat/completions with `reply` (a dict, sent as JSON) and records each request."""

    def __init__(self):
        self.reply = None
        self.status = 200
        self.requests = []

    def __enter__(self):
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stand_in.requests.append((self.path, dict(self.headers), body))
                data = json.dumps(stand_in.reply).encode()
                self.send_response(stand_in.status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                stand_in.requests.append((self.path, dict(self.headers), None))
                data = json.dumps(stand_in.reply).encode()
                self.send_response(stand_in.status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._http.serve_forever, args=(0.05,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self._http.server_address[1]}/api/v1"
        return self

    def __exit__(self, *exc):
        self._http.shutdown()
        self._http.server_close()

    def answers(self, content: str):
        self.reply = {"choices": [{"message": {"role": "assistant", "content": content}}]}


def client(stand_in):
    return OpenRouter(api_key="test-key", model="some/vision-model", base_url=stand_in.url, timeout=5)


class OpenRouterTests(unittest.TestCase):
    def test_estimate_is_read_from_the_models_json(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "egusi soup", "kcal": 650}, {"name": "eba", "kcal": 520.4}]}')
            items = client(o).estimate_meal(b"jpeg", "image/jpeg", "2 wraps of eba")
            self.assertEqual(items, [MealItem("egusi soup", 650), MealItem("eba", 520)])

    def test_what_the_key_spent_this_month(self):
        with StandIn() as o:
            o.reply = {"data": {"label": "sk-or-v1-au7...890", "usage": 91.5, "usage_monthly": 25.5}}
            self.assertEqual(client(o).spent_this_month(), 25.5)
            [(path, headers, _)] = o.requests
            self.assertEqual((path, headers["Authorization"]), ("/api/v1/key", "Bearer test-key"))
            for nonsense in ({"data": {}}, {"data": {"usage_monthly": "25"}}, []):
                o.reply = nonsense
                with self.assertRaises(ModelError):
                    client(o).spent_this_month()

    def test_json_wrapped_in_a_code_fence_is_still_read(self):
        with StandIn() as o:
            o.answers('```json\n{"items": [{"name": "jollof rice", "kcal": 700}]}\n```')
            self.assertEqual(client(o).estimate_meal(b"jpeg", "image/jpeg", None), [MealItem("jollof rice", 700)])

    def test_request_is_restricted_to_zero_data_retention_providers(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "rice", "kcal": 300}]}')
            client(o).estimate_meal(b"jpeg", "image/jpeg", "a caption")
            path, headers, body = o.requests[0]
            self.assertEqual(path, "/api/v1/chat/completions")
            self.assertEqual(headers["Authorization"], "Bearer test-key")
            self.assertEqual(body["model"], "some/vision-model")
            self.assertEqual(body["provider"]["zdr"], True)
            self.assertEqual(body["provider"]["data_collection"], "deny")

    def test_photo_and_caption_are_sent(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "rice", "kcal": 300}]}')
            client(o).estimate_meal(b"\x01\x02", "image/png", "2 wraps of semo")
            sent = json.dumps(o.requests[0][2])
            self.assertIn("data:image/png;base64,AQI=", sent)
            self.assertIn("2 wraps of semo", sent)

    def test_a_description_without_a_photo_is_sent_as_text_alone(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "egusi soup", "kcal": 650}]}')
            items = client(o).estimate_meal(None, None, "a bowl of egusi with 2 wraps of eba")
            self.assertEqual(items, [MealItem("egusi soup", 650)])
            user = o.requests[0][2]["messages"][1]
            self.assertEqual(user["content"], [{"type": "text", "text": "No photo, only the user's description of "
                                                "what they ate: a bowl of egusi with 2 wraps of eba"}])

    def test_a_correction_is_sent_with_the_photo_the_last_estimate_and_the_notes(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "efo riro", "kcal": 500}]}')
            items = client(o).estimate_meal(b"\x01\x02", "image/png", "lunch", Revision(
                (MealItem("egusi soup", 650),), ("it's efo riro", "half a bowl")))
            self.assertEqual(items, [MealItem("efo riro", 500)])
            text, image = o.requests[0][2]["messages"][1]["content"]
            self.assertEqual(image["image_url"]["url"], "data:image/png;base64,AQI=")
            self.assertEqual(text["text"], 'Caption from the user: lunch\n\n'
                             'Your last estimate: {"items": [{"name": "egusi soup", "kcal": 650}]}\n'
                             "The user's corrections, oldest first:\n- it's efo riro\n- half a bowl")

    def test_a_correction_without_photo_or_caption_rests_on_the_last_estimate(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "efo riro", "kcal": 500}]}')
            client(o).estimate_meal(None, None, None, Revision((MealItem("egusi soup", 650),), ("it's efo riro",)))
            content = o.requests[0][2]["messages"][1]["content"]
            self.assertEqual(len(content), 1)
            self.assertTrue(content[0]["text"].startswith("The photo is no longer available. No caption.\n\nYour last estimate:"))

    def test_a_correction_names_what_the_user_took_off(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "efo riro", "kcal": 500}]}')
            client(o).estimate_meal(b"\x01", "image/png", None, Revision(
                (MealItem("egusi soup", 650),), ("it's efo riro",), (MealItem("fried plantain", 300), MealItem("suya", 400))))
            text = o.requests[0][2]["messages"][1]["content"][0]["text"]
            self.assertIn("The user took these off your estimate, they didn't eat them:\n- fried plantain\n- suya\n", text)

    def test_the_model_is_told_about_marks_only_when_the_photo_has_them(self):
        with StandIn() as o:
            o.answers('{"items": [{"name": "suya", "kcal": 400}]}')
            client(o).estimate_meal(b"\x01", "image/png", "about half", marked=True)
            client(o).estimate_meal(b"\x01", "image/png", "about half")
            marked, plain = (r[2]["messages"][1]["content"][0]["text"] for r in o.requests)
            self.assertEqual(marked, "Caption from the user: about half\n"
                                     "The user marked what they ate on this photo, in bright magenta.")
            self.assertEqual(plain, "Caption from the user: about half")

    def test_a_share_of_a_container_is_worked_out_from_the_whole(self):
        # The model's own "kcal" is ignored: it multiplies badly.
        with StandIn() as o:
            o.answers('{"items": [{"name": "lasagna, 1/4 of the tray", "whole_kcal": 2400, "share": 0.25, "kcal": 870},'
                      ' {"name": "salad", "kcal": 90}]}')
            self.assertEqual(client(o).estimate_meal(b"jpeg", "image/jpeg", "shared by 4 of us"),
                             [MealItem("lasagna, 1/4 of the tray", 600), MealItem("salad", 90)])

    def test_an_unusable_share_raises_model_error(self):
        for bad in ('"whole_kcal": 2400, "share": 25', '"whole_kcal": 2400, "share": 0', '"whole_kcal": 2400',
                    '"whole_kcal": "lots", "share": 0.5', '"share": 0.5, "kcal": 600', '"whole_kcal": 2400, "share": true'):
            with self.subTest(bad=bad), StandIn() as o:
                o.answers('{"items": [{"name": "lasagna", %s}]}' % bad)
                with self.assertRaises(ModelError):
                    client(o).estimate_meal(b"jpeg", "image/jpeg", None)

    def test_unusable_replies_raise_model_error(self):
        replies = ["I can't see any food here.", '{"items": []}', '{"items": [{"name": "rice"}]}',
                   '{"items": [{"name": "rice", "kcal": -5}]}', '{"items": "lots"}']
        for content in replies:
            with self.subTest(content=content), StandIn() as o:
                o.answers(content)
                with self.assertRaises(ModelError):
                    client(o).estimate_meal(b"jpeg", "image/jpeg", None)

    def test_an_http_error_raises_model_error(self):
        with StandIn() as o:
            o.status, o.reply = 404, {"error": {"message": "No endpoints found matching your data policy"}}
            with self.assertRaises(ModelError) as caught:
                client(o).estimate_meal(b"jpeg", "image/jpeg", None)
            self.assertIn("data policy", str(caught.exception))

    def test_an_unreachable_server_raises_model_error(self):
        with self.assertRaises(ModelError):
            OpenRouter(api_key="k", model="m", base_url="http://127.0.0.1:9/api/v1", timeout=2).estimate_meal(
                b"jpeg", "image/jpeg", None)



class SummaryTests(unittest.TestCase):
    FACTS = {"date": "2026-12-08", "sleep": {"asleep_minutes": 450, "from": "23:00", "to": "06:30"}, "flags": []}

    def test_the_summary_is_read_from_the_models_json_and_the_facts_are_sent_zero_retention(self):
        with StandIn() as o:
            o.answers('```json\n{"summary": " Seven and a half hours of sleep. "}\n```')
            self.assertEqual(client(o).write_summary(self.FACTS), "Seven and a half hours of sleep.")
            _, _, body = o.requests[0]
            self.assertEqual((body["provider"]["zdr"], body["provider"]["data_collection"]), (True, "deny"))
            self.assertEqual(json.loads(body["messages"][1]["content"]), self.FACTS)

    def test_what_the_phone_says_is_read_from_the_models_json_and_only_the_medicine_is_sent_zero_retention(self):
        with StandIn() as o:
            o.answers('{"sentences": ["Time for Amlodipine, one tablet."]}')
            self.assertEqual(client(o).write_reminders("Amlodipine", "one tablet", "evening"), ["Time for Amlodipine, one tablet."])
            _, _, body = o.requests[0]
            self.assertEqual((body["provider"]["zdr"], body["provider"]["data_collection"]), (True, "deny"))
            self.assertEqual(json.loads(body["messages"][1]["content"]), {"name": "Amlodipine", "how_many": "one tablet", "part_of_day": "evening"})
            for bad in ("no json", '{"sentences": "x"}', '{"sentences": [1]}', "{}"):
                o.answers(bad)
                with self.assertRaises(ModelError):
                    client(o).write_reminders("Amlodipine", "one tablet", "evening")

    def test_unusable_summaries_raise_model_error(self):
        for content in ["Here is your summary.", '{"summary": ""}', '{"summary": 5}', '{"text": "hi"}']:
            with self.subTest(content=content), StandIn() as o:
                o.answers(content)
                with self.assertRaises(ModelError):
                    client(o).write_summary(self.FACTS)


if __name__ == "__main__":
    unittest.main()
