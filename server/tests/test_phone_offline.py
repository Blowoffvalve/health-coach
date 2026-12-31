"""Caregivers while the owner's phone is offline (#179): when they are told, who reaches out, and that it is back."""
import re
import unittest
from datetime import timedelta

from tests.harness import Stream
from tests.test_missed_doses import FCM, Missed

SHOWS = "/alerts?shows=phone_offline,phone_back"


class Offline(Missed):
    """Folake's phone was last in touch on Tuesday at 3 pm. The three caregivers are in UTC, as she is."""

    def setUp(self):
        super().setUp()
        self.sync()

    def sync(self, *answers):
        status, body = self.s.call("POST", "/medicines/sync", {"answers": list(answers)}, token=self.phone)
        self.assertEqual(status, 200, body)

    def step(self):
        """Every 10 minutes: what the tests look at takes hours."""
        self.s.clock.advance(minutes=10 - self.s.clock.now.minute % 10)

    def mum(self, who):
        return self.people[who].get(self.at)

    def tap(self, who, answer):
        """A button on the owner's page."""
        form = self.mum(who).find(rf'<form method="post" action="{self.at}/phone-offline">((?:<input[^>]*>)*<input type="hidden" name="answer" value="{answer}">.*?)</form>')
        return self.people[who].post(f"{self.at}/phone-offline", **dict(re.findall(r'name="(\w+)" value="([^"]*)"', form)))

    def choose(self, who, *wants):
        self.people[who].post(f"{self.at}/alerts", asked="", **dict.fromkeys(wants, "1"))

    def back(self):
        self.sync()
        self.coach.tick()
        return self.pushed()


ALL = ["femi", "sade", "tayo"]


class WhenTests(Offline):
    def test_23_hours_send_nothing(self):
        self.assertEqual(self.pushes(14, days=1), [])
        self.assertEqual(self.back(), [])
        self.assertEqual(self.pushes(16), [])
        self.assertNotIn("offline", self.mum("sade").text)

    def test_25_hours_send_one_message_at_24_and_one_when_it_is_back(self):
        self.assertEqual(self.pushes(16, days=1), [("15:00", ALL)])
        self.assertEqual(self.back(), ALL)
        self.assertEqual(self.pushes(14, days=1), [])

    def test_each_only_to_those_who_left_it_on(self):
        self.choose("sade", "phone_offline")
        self.choose("tayo", "phone_back")
        self.choose("femi")
        self.assertEqual(self.pushes(16, days=1), [("15:00", ["sade"])])
        self.assertEqual(self.back(), ["tayo"])

    def test_a_connection_alone_is_in_touch(self):
        self.pushes(10, days=1)
        with Stream(self.s, self.phone) as stream:
            stream.backlog()
            for _ in range(100):
                if self.coach.circle(self.circle).heard_at() == self.s.clock.now:
                    break
                stream.next()
        self.assertEqual(self.pushes(9, days=1), [])
        self.assertEqual(self.pushes(11), [("10:00", ALL)])

    def test_a_second_silence_is_told_again(self):
        self.pushes(16, days=1)
        self.back()
        self.assertEqual(self.pushes(17, days=1), [("16:00", ALL)])

    def test_nothing_is_told_again_when_the_server_restarts(self):
        self.pushes(16, days=1)
        self.coach._circles.clear()
        self.assertEqual(self.pushes(20), [])

    def test_a_server_that_was_down_gives_the_phone_time_to_be_heard(self):
        self.s.clock.advance(hours=30)
        self.coach._circles.clear()
        self.coach.tick()
        self.assertEqual(self.pushed(), [])
        self.s.clock.advance(minutes=5)
        self.assertEqual(self.back(), [])
        self.assertEqual(self.pushes(23), [])

    def test_quiet_hours_hold_it_and_neither_goes_if_the_phone_is_back_first(self):
        self.tayo.post("/preferences", quiet_start="14:00", quiet_end="17:00", cadence="weekly", zone="UTC")
        self.femi.post("/preferences", quiet_start="14:00", quiet_end="15:30", cadence="weekly", zone="UTC")
        self.assertEqual(self.pushes(16, days=1), [("15:00", ["sade"]), ("15:30", ["femi"])])
        self.assertEqual(self.back(), ["femi", "sade"])
        self.assertEqual(self.pushes(18), [])
        self.assertNotIn("back online", self.told("tayo"))

    def test_quiet_hours_hold_that_it_is_back_too(self):
        self.tayo.post("/preferences", quiet_start="16:00", quiet_end="17:00", cadence="weekly", zone="UTC")
        self.pushes(16, 10, days=1)
        self.assertEqual(self.back(), ["femi", "sade"])
        self.assertEqual(self.pushes(18), [("17:00", ["tayo"])])

    def test_one_that_waited_goes_also_once_someone_is_reaching_out(self):
        self.tayo.post("/preferences", quiet_start="14:00", quiet_end="15:30", cadence="weekly", zone="UTC")
        self.pushes(15, 10, days=1)
        self.tap("sade", "check")
        self.assertEqual(self.pushes(16), [("15:30", ["tayo"])])

    def test_neither_goes_once_coach_is_turned_off(self):
        self.pushes(16, days=1)
        self.ask(self.phone, "POST", "/turn-off", {})
        self.pushed()
        self.assertEqual(self.pushes(16, days=2), [])
        self.ask(self.phone, "POST", "/turn-on", {})
        self.pushed()
        self.assertEqual(self.pushes(20), [])
        self.assertNotIn("back online", self.told("sade"))

    def test_an_owner_whose_phone_was_never_paired_isnt_offline(self):
        self.coach.new_circle("Kemi", confirmed=True)
        self.pushes(16, days=2)
        with self.coach.store.transaction() as db:
            self.assertEqual(db.execute("SELECT DISTINCT circle_id FROM alert").fetchall(), [(self.circle,)])


class DoseTests(Offline):
    """A dose at 8 pm of a medicine marked "don't skip", which counts as missed an hour later."""

    def setUp(self):
        super().setUp()
        self.sade.post(f"{self.add()}/dont-skip", on="1")
        self.sync()

    def test_one_answered_while_offline_for_5_hours_alerts_nobody(self):
        self.until(20)
        self.assertEqual(self.pushes(1, days=1), [])
        self.sync({"dose": "1-202612082000", "taken": True, "at": "2026-12-08T20:05:00Z", "step": 1})
        self.assertEqual(self.pushes(12), [])

    def test_one_that_wasnt_is_missed_once_the_phone_is_back(self):
        self.assertEqual(self.pushes(1, days=1), [])
        self.assertEqual(self.back(), ["sade"])
        self.assertIn("Mum hasn’t answered a reminder for Amlodipine 5 mg", self.page("sade"))

    def test_a_digest_waits_for_the_phone_and_then_has_those_doses(self):
        self.pushes(9, days=2)
        self.assertNotIn(" taken.", self.told("sade").replace("medicines were taken.", ""))
        self.back()
        self.coach.tick()
        self.assertIn("0 of 1 taken", self.told("sade"))


class ReachingOutTests(Offline):
    def setUp(self):
        super().setUp()
        self.pushes(15, 10, days=1)

    def test_the_page_says_since_when_and_that_nothing_new_arrives(self):
        text = self.mum("sade").text
        self.assertIn("Mum’s phone has been offline since 3 pm yesterday", text)
        self.assertIn("It may be switched off, or have no internet.", text)
        self.assertIn("Until it’s back online, nothing new arrives here, and we can’t tell whether medicines were taken.", text)
        self.assertIn("Nobody is reaching out yet. I’ll reach out to Mum", text)
        self.assertIn("Choose your alerts What we tell you about Mum", text)
        self.assertIn("Mum’s phone has been offline", self.told("sade"))

    def test_it_still_says_when_the_phone_last_sent_data(self):
        self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": []})
        self.pushes(16, days=1)
        self.assertIn("Mum’s phone last sent data", self.mum("sade").text)

    def test_the_others_see_who_and_dont_get_the_buttons(self):
        page = self.tap("sade", "check")
        self.assertEqual(page.path, self.at)
        self.assertIn("You’re reaching out to Mum. The others can see that. Mum is all right I can’t after all", page.text)
        self.assertIn("zz-alias is reaching out to Grandma, since 3:10 pm. You’ll be told how it went.", self.mum("tayo").text)
        self.assertNotIn("phone-offline", self.mum("tayo").html)
        self.tayo.post(f"{self.at}/phone-offline", answer="fine", alert="1")
        self.assertIn("zz-alias is reaching out", self.mum("tayo").text)

    def test_only_who_said_so_is_reminded_after_an_hour_and_after_two_anyone_can(self):
        self.tap("sade", "check")
        self.assertEqual(self.pushes(17), [("16:10", ["sade"])])
        self.assertIn("zz-alias is reaching out", self.mum("tayo").text)
        self.assertEqual(self.pushes(14, days=1), [])
        self.assertIn("Nobody is reaching out yet", self.mum("tayo").text)
        # Someone else's word starts afresh.
        self.tap("tayo", "check")
        self.assertEqual(self.pushes(17), [("15:00", ["tayo"])])

    def test_a_reminder_in_their_quiet_hours_waits_and_goes_only_while_it_is_true(self):
        for end, went in (("16:40", [("16:40", ["sade"])]), ("18:00", [])):
            with self.subTest(end):
                self.s.clock.now = self.s.clock.now.replace(hour=15, minute=10)
                self.sade.post("/preferences", quiet_start="16:00", quiet_end=end, cadence="weekly", zone="UTC")
                self.tap("sade", "check")
                self.assertEqual(self.pushes(17, 30), went)
                self.sync()
                self.coach.tick()
                self.pushed()
                self.s.clock.now = self.s.clock.now.replace(hour=15, minute=0)
                self.sync()
                self.pushes(15, 10, days=1)

    def test_all_right_ends_it_and_the_page_still_says_that_the_phone_is_offline(self):
        self.tap("sade", "check")
        self.tap("sade", "fine")
        self.assertEqual(self.pushes(12, days=2), [])
        for who, name in (("sade", "Mum"), ("tayo", "Grandma")):
            text = self.mum(who).text
            self.assertIn(f"{name}’s phone has been offline since", text)
            self.assertNotRegex(text, "reaching|I’ll reach")
        self.assertIn("zz-alias reached out to Grandma, and says they’re all right.", self.told("tayo"))
        self.assertNotIn("reached out", self.told("sade"))
        self.assertEqual(self.back(), ALL)
        self.assertNotIn("has been offline", self.mum("sade").text)

    def test_i_cant_after_all_tells_the_others(self):
        self.tap("sade", "check")
        self.tap("sade", "cant")
        self.assertEqual(self.pushed(), ["femi", "tayo"])
        self.assertIn("Nobody is reaching out yet", self.mum("tayo").text)

    def test_someone_who_isnt_told_reads_that_it_is_offline_and_isnt_asked(self):
        self.choose("tayo")
        text = self.mum("tayo").text
        self.assertIn("Grandma’s phone has been offline since", text)
        self.assertNotRegex(text, "reaching|I’ll reach")
        self.assertNotIn("offline", self.told("tayo"))
        self.assertNotIn("No alerts", self.told("tayo"))

    def test_the_owner_doesnt_read_it(self):
        self.assertNotIn("offline", self.folake.get(self.at).text)
        self.assertEqual(self.folake.get("/people/mine/phone-offline").status, 403)


class BackTests(Offline):
    def setUp(self):
        super().setUp()
        self.pushes(16, 40, days=1)
        self.back()

    def test_the_page_says_from_when_to_when_until_they_say_ok(self):
        self.assertIn("Mum’s phone is back online It was offline from 3 pm yesterday to 4:40 pm today. What it kept is arriving now. OK", self.mum("sade").text)
        self.assertIn("Mum’s phone is back online. It was offline from 3 pm yesterday to 4:40 pm today.", self.told("sade"))
        self.until(9, days=1)
        page = self.mum("sade")
        self.assertIn("from 3 pm on Tuesday to 4:40 pm yesterday. OK", page.text)
        notice, circle = (page.find(rf'action="/read">(?:<input[^>]*>)*?<input type="hidden" name="{name}" value="(\d+)"') for name in ("id", "circle"))
        self.assertEqual(self.sade.post("/read", id=notice, circle=circle).path, self.at)
        self.assertNotIn("back online", self.mum("sade").text + self.told("sade"))
        self.assertIn("back online", self.mum("tayo").text)

    def test_a_caregiver_with_the_app_gets_a_card_there(self):
        [card] = self.s.call("GET", SHOWS, token=self.femi_phone)[1]["alerts"]
        self.assertEqual((card["kind"], card["title"], card["lines"][0]),
                         ("phone_back", "Aunty’s phone is back online", "It was offline from 3 pm yesterday to 4:40 pm today."))
        self.assertEqual(self.s.call("GET", "/alerts", token=self.femi_phone)[1], {"alerts": []})
        self.assertEqual(self.ask(self.femi_phone, "POST", f"/alerts/{card['id']}/answer", {"answer": "seen"}), (200, {"alert": None}))
        self.assertEqual(self.s.call("GET", SHOWS, token=self.femi_phone)[1], {"alerts": []})


class AppTests(Offline):
    def test_an_app_that_knows_the_kind_can_answer_it_and_an_older_one_isnt_shown_it(self):
        self.pushes(16, days=1)
        [card] = self.s.call("GET", SHOWS, token=self.femi_phone)[1]["alerts"]
        self.assertEqual((card["kind"], card["title"]), ("phone_offline", "Aunty’s phone has been offline since 3 pm yesterday"))
        self.assertEqual(self.s.call("GET", "/alerts", token=self.femi_phone)[1], {"alerts": []})
        status, body = self.ask(self.femi_phone, "POST", f"/alerts/{card['id']}/answer", {"answer": "check"})
        self.assertEqual((status, body["alert"]["checking"]["you"]), (200, True))
        self.assertEqual(self.ask(self.femi_phone, "POST", f"/alerts/{card['id']}/answer", {"answer": "taken"})[0], 400)


if __name__ == "__main__":
    unittest.main()
