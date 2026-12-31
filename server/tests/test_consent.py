"""Consent (#71): nothing is stored before the owner agrees, no service is asked against their word, and the notice."""
import hashlib
import json
import re
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import coach
from coach.server import ROUTES
from tests.harness import LINGO, Browser, Server, Stream, sample, steps
from tests.test_circles import CircleApi, WRITES, fill
from tests.test_morning_summary import MorningSummary

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
PHOTO = "cGxhdGU="


class Consent(unittest.TestCase):
    agreed = False

    def setUp(self):
        self.s = self.enterContext(Server(start=NOW, agreed=self.agreed))
        self.circle = self.s.coach.new_circle("Rose")
        self.token = self.s.pair(self.circle)

    def call(self, method, path, body=None):
        return self.s.call(method, path, body, token=self.token)

    def ok(self, method, path, body=None):
        status, answer = self.call(method, path, body)
        self.assertEqual(status, 200, answer)
        return answer

    def asked(self):
        return self.ok("GET", "/consent")

    def answers(self, **said):
        """What the phone sends at "I agree": yes to all but those in `said`."""
        return [{"about": q["about"], "version": q["version"], "agreed": said.get(q["about"], True)}
                for q in self.asked()["questions"]]

    def say(self, **said):
        return self.ok("POST", "/consent", {"answers": self.answers(**said), "present": "Amara", "people": self.asked()["people"]})

    def change(self, about, agreed):
        return self.ok("POST", "/consent", {"answers": [a | {"agreed": agreed} for a in self.answers() if a["about"] == about]})

    def said(self, answer=None):
        return {q["about"]: q["answer"] for q in (answer or self.asked())["questions"]}

    def dump(self):
        db = sqlite3.connect(self.s.path)
        try:
            return list(db.iterdump())
        finally:
            db.close()

    def rows(self):
        db = sqlite3.connect(self.s.path)
        try:
            return db.execute("SELECT asked_about, agreed, text_version, answered_at, who_was_present, withdrawn_at FROM consent"
                              " WHERE circle_id = ? ORDER BY id", (self.circle,)).fetchall()
        finally:
            db.close()


class BeforeAgreeingTests(Consent):
    def test_no_route_stores_or_answers_anything(self):
        before = self.dump()
        for method, route, *_ in ROUTES:
            if route in ("/consent", "/setup"):
                continue
            path, body, _ = WRITES.get((method, route), (route, None, None))
            with self.subTest(f"{method} {route}"):
                # An alert is never the owner's own to answer.
                self.assertEqual(self.call(method, path, body)[0], 403 if route == "/alerts/<id>/answer" else 428)
        with Stream(self.s, self.token) as stream:
            self.assertEqual(stream.status, 428)
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.s.model.seen, [])

    def test_a_primary_caregiver_cant_store_anything_either(self):
        amara = self.s.coach.new_person("zz-amara")
        self.s.coach.add_caregiver(self.circle, amara, "Amara", primary=True)
        self.s.coach.allow_caregiver(self.circle, amara)
        code = self.s.coach.new_pairing_code(person=amara)
        token = self.s.call("POST", "/pair", {"code": code})[1]["token"]
        here = f"/circles/{self.circle}"
        self.assertEqual(self.s.call("PUT", f"{here}/settings/walk-times", {"times": ["12:00"]}, token=token)[0], 428)
        self.assertEqual(self.s.call("GET", f"{here}/setup", token=token)[0], 200)
        # Nor answer for the owner.
        self.assertEqual(self.s.call("POST", f"{here}/consent", {"answers": []}, token=token)[0], 403)

    def test_the_scheduler_leaves_them_alone(self):
        before = self.dump()
        self.assertEqual(self.s.coach.tick(), [])
        self.assertEqual(self.dump(), before)
        with self.assertRaises(ValueError):
            self.s.coach.send_test()

    def test_the_questions_name_who_can_see_it(self):
        for name, primary, allowed in (("Amara", True, True), ("Daniel", False, True), ("Eve", False, False)):
            person = self.s.coach.new_person(f"zz-{name}")
            self.s.coach.add_caregiver(self.circle, person, name, primary=primary)
            if allowed:
                self.s.coach.allow_caregiver(self.circle, person)
        answer = self.asked()
        self.assertFalse(answer["agreed"])
        self.assertEqual(answer["people"], [{"name": "Amara", "can_change": True}, {"name": "Daniel", "can_change": False}])
        self.assertEqual([(q["about"], q["required"], q["answer"]) for q in answer["questions"]],
                         [("cloud_and_circle", True, None), ("ai_photos", False, None), ("ai_speech", False, None)])

    def test_an_incomplete_answer_stores_nothing(self):
        full, before = self.answers(), self.dump()
        old = [full[0] | {"version": "0"}, *full[1:]]
        for answers, present, status in ((full, "", 400), (full, None, 400), (full, "x" * 101, 400), (full[:2], "Amara", 400),
                                         (full[1:], "Amara", 400), (self.answers(cloud_and_circle=False), "Amara", 400),
                                         (old, "Amara", 409), ([], "Amara", 400), ("yes", "Amara", 400), ([1], "Amara", 400), ([{"about": [], "agreed": True}], "Amara", 400),
                                         ([full[0] | {"agreed": 1}, *full[1:]], "Amara", 400),
                                         ([*full, {"about": "ads", "agreed": True, "version": "1"}], "Amara", 400)):
            with self.subTest(answers=answers, present=present):
                self.assertEqual(self.call("POST", "/consent", {"answers": answers, "present": present, "people": []})[0], status)
        self.assertEqual(self.dump(), before)


class AgreeingTests(Consent):
    def test_someone_added_while_they_read_sends_them_back_to_the_question(self):
        answers, shown, before = self.answers(), self.asked()["people"], self.rows()
        daniel = self.s.coach.new_person("zz-daniel")
        self.s.coach.add_caregiver(self.circle, daniel, "Daniel")
        self.s.coach.allow_caregiver(self.circle, daniel)
        self.assertEqual(self.call("POST", "/consent", {"answers": answers, "present": "Amara", "people": shown})[0], 409)
        self.assertEqual(self.rows(), before)
        self.say()

    def test_each_answer_is_kept_with_its_date_its_text_and_who_was_there(self):
        versions = {a["about"]: a["version"] for a in self.answers()}
        answer = self.say(ai_speech=False)
        self.assertTrue(answer["agreed"])
        self.assertEqual(self.said(answer), {"cloud_and_circle": True, "ai_photos": True, "ai_speech": False})
        at = "2026-12-08T15:00:00.000Z"
        self.assertEqual(self.rows(), [(about, int(about != "ai_speech"), version, at, "Amara", None)
                                       for about, version in versions.items()])
        fill(CircleApi(self, self.s, self.circle))

    def test_sending_it_again_changes_nothing(self):
        self.say(ai_photos=False)
        before = self.rows()
        self.s.clock.advance(minutes=1)
        self.say(ai_photos=False)
        self.assertEqual(self.rows(), before)

    def test_one_owners_answer_is_not_anothers(self):
        self.say()
        other = self.s.pair(self.s.coach.new_circle("Joe"))
        self.assertEqual(self.s.call("GET", "/today", token=other)[0], 428)

    def test_a_choice_can_be_changed_and_changed_back(self):
        self.say()
        self.s.clock.advance(days=1)
        self.assertEqual(self.said(self.change("ai_photos", False))["ai_photos"], False)
        self.s.clock.advance(days=1)
        self.assertEqual(self.said(self.change("ai_photos", True))["ai_photos"], True)
        photos = [(agreed, at[:10], ended and ended[:10]) for about, agreed, _, at, _, ended in self.rows() if about == "ai_photos"]
        self.assertEqual(photos, [(1, "2026-12-08", "2026-12-09"), (1, "2026-12-10", None)])

    def test_the_required_part_cant_be_switched_off_here(self):
        self.say()
        answers = [a | {"agreed": False} for a in self.answers() if a["about"] == "cloud_and_circle"]
        self.assertEqual(self.call("POST", "/consent", {"answers": answers})[0], 400)
        self.assertTrue(self.asked()["agreed"])

    def test_a_new_kind_of_use_is_off_until_answered_and_asks_once(self):
        self.say()
        with self.s.coach.store.transaction() as db:
            db.execute("DELETE FROM consent WHERE asked_about = 'ai_photos'")  # as if it had just been added
        self.assertTrue(self.asked()["agreed"])
        self.assertIsNone(self.said()["ai_photos"])
        self.assertEqual(self.call("POST", "/meals", {"caption": "rice"})[0], 403)
        self.assertEqual(self.said(self.change("ai_photos", False))["ai_photos"], False)


class RefusedServicesTests(Consent):
    """Each service with a "no"; speech is in `test_say_reading.py`."""
    agreed = True

    def setUp(self):
        super().setUp()
        self.ok("POST", "/meals", {"id": "before", "caption": "egusi"})
        self.change("ai_photos", False)
        self.s.model.seen.clear()

    def test_no_meal_reaches_the_model(self):
        before = self.ok("GET", "/meals")
        for path, body in (("/meals", {"photo": PHOTO}), ("/meals", {"photo": PHOTO, "caption": "rice"}),
                           ("/meals", {"caption": "rice"}), ("/meals/before/estimate", {"note": "more rice", "photo": PHOTO})):
            with self.subTest(path, body=body):
                self.assertEqual(self.call("POST", path, body)[0], 403)
        self.assertEqual(self.s.model.seen, [])
        self.assertEqual(self.ok("GET", "/meals"), before)

    def test_a_yes_to_speech_doesnt_let_photos_through(self):
        self.assertTrue(self.said()["ai_speech"])
        self.assertEqual(self.call("POST", "/meals", {"photo": PHOTO})[0], 403)

    def test_yes_again_lets_the_model_estimate_again(self):
        self.change("ai_photos", True)
        self.ok("POST", "/meals", {"photo": PHOTO})
        self.assertEqual(len(self.s.model.seen), 1)

    def test_another_owners_yes_still_counts(self):
        token = self.s.pair(self.s.coach.new_circle("Joe"))
        self.assertEqual(self.s.call("POST", "/meals", {"caption": "rice"}, token=token)[0], 200)

    def test_every_module_that_calls_out_is_known(self):
        # A new service goes here once its calls check the owner's choice, with a test of the "no" above.
        # openrouter: ai_photos. openai: ai_speech (its "no" is in test_say_reading.py). github: only the admin's own reports, sent on purpose. ntfy: nothing about anyone.
        # push: a message with no content, about an alert, which there is none of before the owner agrees.
        calls_out = {p.stem for p in Path(coach.__file__).parent.glob("*.py")
                     if re.search(r"urllib\.request|http\.client|import socket|smtplib", p.read_text())}
        self.assertEqual(calls_out, {"openrouter", "openai", "github", "ntfy", "push"})
        # And the one place that hands out the model, or a recording, is the one that checks.
        server = (Path(coach.__file__).parent / "server.py").read_text()
        self.assertEqual(len(re.findall(r"_server\.model\b", server)), 1)
        self.assertEqual(len(re.findall(r"\.write_down\(", server)), 2)  # `words_in`, and what it calls


class NothingButTrackingTests(Consent):
    """Both services refused: tracking and reminders carry on, in fixed words."""

    def setUp(self):
        super().setUp()
        self.say(ai_photos=False, ai_speech=False)

    def test_a_meal_is_logged_with_its_calories_typed(self):
        meal = self.ok("POST", "/meals", {"id": "typed", "caption": "jollof rice", "total_kcal": 700})["meal"]
        self.assertEqual((meal["items"], meal["total_kcal"], meal["caption"]),
                         ([{"name": "jollof rice", "kcal": 700}], 700, "jollof rice"))
        self.assertEqual(self.ok("POST", "/meals", {"same_as": "typed"})["meal"]["total_kcal"], 700)
        self.assertEqual(self.ok("PUT", "/meals/typed", {"total_kcal": 650})["meal"]["total_kcal"], 650)
        self.assertEqual(self.ok("GET", "/today")["budget"]["eaten"], 1350)
        self.assertEqual(self.s.model.seen, [])

    def test_no_reminder_offers_a_photo(self):
        self.ok("PUT", "/settings/meal-windows", {"windows": [{"name": "lunch", "start": "14:00", "end": "16:00"}], "zone": "UTC"})
        glucose = [sample("blood_glucose", f"g{i}", NOW - timedelta(hours=5) + timedelta(minutes=5 * i), source=LINGO,
                          mg_dl=100 + 10 * max(0, min(i - 12, 9))) for i in range(24)]
        self.ok("POST", "/samples", {"zone": "UTC", "samples": glucose})
        sent = {n["kind"]: n["body"] for n in self.ok("GET", "/notifications")["notifications"]}
        self.assertEqual(set(sent), {"meal_prompt", "missed_meal"})
        self.assertNotIn("photo", " ".join(sent.values()))

    def test_typed_calories_need_words_and_a_sane_number(self):
        for body in ({"total_kcal": 700}, {"caption": " ", "total_kcal": 700}, {"caption": "rice", "total_kcal": 5001},
                     {"caption": "rice", "total_kcal": "700"}, {"caption": "rice", "total_kcal": 700, "photo": PHOTO}):
            with self.subTest(body):
                self.assertEqual(self.call("POST", "/meals", body)[0], 400)

    def test_everything_else_is_tracked_and_reminders_go_out(self):
        self.ok("POST", "/samples", {"samples": [steps("s", NOW - timedelta(hours=1), 3000)]})
        self.ok("POST", "/weights", {"weight_kg": 80})
        self.assertEqual(self.ok("GET", "/today")["steps"], 3000)
        self.ok("PUT", "/settings/walk-times", {"times": ["15:00"], "zone": "UTC"})
        self.assertEqual([n["kind"] for n in self.s.coach.tick() if n["kind"] == "walk"], ["walk"])


class FixedSummaryTests(MorningSummary):
    def test_with_a_no_the_summary_uses_fixed_words_and_the_model_isnt_asked(self):
        self.s.agree(1, ai_photos=False)
        self.woke_at_0630()
        [(_, title, body, _)] = self.summaries()
        self.assertEqual(title, "Your morning summary")
        self.assertIn("7 h 30 min", body)
        self.assertNotEqual(body, self.s.model.summary)
        self.assertEqual(self.s.model.summaries, [])


class TextTests(Consent):
    # version -> the SHA-256 of the text an owner agreed to. Changed words need a new version, and a new line here; a line
    # never changes: it is the proof of what a stored version said.
    FINGERPRINTS = {
        ("cloud_and_circle", "1"): "82fa7ed0672f41c0d19db4083d1b3e8e3aadbefd75a53954d2ff45ac5a83135a",
        ("cloud_and_circle", "2"): "97b6fd8e0fced4f5c04fc3d34394de508116f1ba14f2656d682f4e922d377498",
        ("cloud_and_circle", "3"): "1ea20368ce3dcf4ab12c739aa0df625f12c6a300c87ba57e3b668141e32777f0",
        ("cloud_and_circle", "4"): "5a599e8a3c9a747190a74bb0f2b9f125b34a31ae470302f213898d5a49e5483c",
        ("ai_photos", "1"): "2ea5ecfb8af49bc4c3e930059d86feb79573171996fffef91e5918fbfb1c0860",
        ("ai_speech", "1"): "16c411f05501de019cde0b38a991481e5693769a7c45415f11c4cf92eff832ee",
    }

    def test_a_versions_text_never_changes(self):
        for q in self.asked()["questions"]:
            text = json.dumps(q["screens"], ensure_ascii=False, sort_keys=True)
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), self.FINGERPRINTS.get((q["about"], q["version"])), q["about"])

    def test_the_app_reads_exactly_this(self):
        # The app's ConsentTest parses the same file, so the two can't drift apart.
        fixture = json.loads((Path(__file__).parent / "fixtures" / "consent.json").read_text())
        amara = self.s.coach.new_person("zz-amara")
        self.s.coach.add_caregiver(self.circle, amara, "Amara", primary=True)
        self.s.coach.allow_caregiver(self.circle, amara)
        asked = self.asked()
        self.assertRegex(asked["circle"], r"^\d+-\d{4}-")
        # An upgraded database made its circle at another time.
        self.assertEqual(asked | {"circle": fixture["circle"]}, fixture)

    def test_the_phone_can_tell_whether_a_new_pairing_is_the_same_owners(self):
        def circle(token):
            return self.s.call("GET", "/consent", token=token)[1]["circle"]
        first = circle(self.s.pair(self.circle))
        self.assertEqual(circle(self.s.pair(self.circle)), first)
        other = self.s.coach.new_circle(self.s.coach.new_person("zz-other"))
        self.assertNotEqual(circle(self.s.pair(other)), first)

    def test_the_questions_name_no_company_place_or_admin(self):
        said = json.dumps(self.asked()["questions"]).lower()
        for name in ("openrouter", "openai", "google", "apple", "germany", "admin"):
            self.assertNotRegex(said, rf"\b{name}\b")
        self.assertIn("first up", said)
        self.assertIn("blood oxygen (spo2)", said)

    def test_the_notice_names_them_and_is_the_same_on_the_web_without_signing_in(self):
        notice = self.asked()["notice"]
        page = Browser(self.s).get("/privacy")
        self.assertEqual(page.status, 200)
        for part in notice:
            for line in (part["heading"], *part["text"], *part["points"]):
                self.assertIn(line, page.text)
        for needed in ("OpenRouter", "OpenAI", "Google or Apple", "admin", "could open the files", "stopped sharing with whom",
                       "phone’s make, model", "phone’s settings", "each kind of reading last arrived",
                       "first up", "after 30 days", "7 days"):
            self.assertIn(needed, page.text)

    def test_the_notice_says_where_this_server_is(self):
        with Server() as public:
            notice = public.call("GET", "/consent", token=public.pair())[1]["notice"]
            [where] = [p["text"][0] for p in notice if p["heading"] == "Where"]
            page = Browser(public).get("/privacy").text
        for text in (where, page):
            self.assertIn("in Germany", text)
            self.assertIn("Hetzner", text)
            self.assertIn("could open the files", text)
            self.assertNotIn("own computer", text)

    def test_a_sign_in_link_leads_to_the_notice(self):
        person = self.s.coach.new_person("zz-amara")
        page = Browser(self.s).get("/in/" + self.s.coach.new_sign_in_link(person))
        self.assertIn('href="/privacy"', page.html)


if __name__ == "__main__":
    unittest.main()
