"""Missed doses: which caregivers are alerted and when, who is checking, how it ends, and digests (#56)."""
import re
import threading
from datetime import timedelta

from coach.push import Gone, PushError
from tests.harness import Stream
from tests.test_medicines import Medicines

FCM = "https://fcm.googleapis.com/fcm/send/"


class Missed(Medicines):
    """Sade and Tayo get alerts in their browsers; Femi is a third caregiver, as Tayo is, with a circle of his own."""

    def setUp(self):
        super().setUp()
        # So that a dose counts as missed an hour after it was due.
        self.coach.circle(self.circle).medication.set_reminders({"highest": "sound", "sound_after": 30})
        self.femi_circle = self.coach.new_circle("Femi", confirmed=True)
        self.femi_id = self.caregiver(self.owner_of(self.femi_circle), owner_alias="Aunty")
        self.femi = self.browser(self.femi_id)
        self.femi_phone = self.token(self.femi_id)
        self.people = {"sade": self.sade, "tayo": self.tayo, "femi": self.femi}
        for name, browser in self.people.items():
            self.assertEqual(browser.post("/get-alerts", endpoint=FCM + name, zone="UTC").status, 200)

    def pushed(self):
        """Whose browsers were sent an alert since last asked."""
        self.coach.send_pushes()
        names = [e.removeprefix(FCM) for e in self.s.web_push.sent]
        self.s.web_push.sent.clear()
        return sorted(names)

    def pushes(self, hour, minute=0, days=0):
        """As `until`; answers [(HH:MM, who was sent an alert)]."""
        to = self.s.clock.now.replace(hour=hour, minute=minute)
        to += timedelta(days=days)
        went = []
        while self.s.clock.now < to:
            self.step()
            self.coach.tick()
            if who := self.pushed():
                went.append((f"{self.s.clock.now:%H:%M}", who))
        return went

    def reply(self, who, answer):
        """Taps a button on the alert's page."""
        page = self.people[who].get(f"{self.at}/missed")
        form = page.find(rf'<form[^>]*>((?:<input[^>]*>)*<input type="hidden" name="answer" value="{answer}">.*?)</form>')
        fields = dict(re.findall(r'name="(\w+)" value="([^"]*)"', form))
        return self.people[who].post(f"{self.at}/missed", **fields)

    def page(self, who):
        return self.people[who].get(f"{self.at}/missed").text

    def told(self, who):
        return self.people[who].get("/").text

    def miss_two(self):
        """Folake misses two evenings in a row: it is 21:00 on the second, and the alert has just gone."""
        self.add()
        self.assertEqual(self.pushes(21, 0, days=1), [("21:00", ["sade"])])


class WhoIsToldTests(Missed):
    def test_two_in_a_row_go_to_the_primary_caregiver_then_to_everyone_after_an_hour(self):
        self.miss_two()
        self.assertEqual(self.pushes(23), [("22:00", ["femi", "tayo"])])
        self.assertEqual(self.pushes(12, days=1), [])

    def test_one_missed_goes_to_nobody_unless_the_medicine_is_marked(self):
        at = self.add()
        self.assertEqual(self.pushes(23), [])
        self.sade.post(f"{at}/dont-skip", on="1")
        self.assertEqual(self.pushes(23, 30), [("23:10", ["sade"])])

    def test_three_of_any_within_a_week(self):
        for name, day in (("A", "2"), ("B", "3"), ("C", "4")):
            self.add(name, days=day)
        self.assertEqual(self.pushes(20, days=2), [])
        self.assertEqual(self.pushes(21, 30), [("21:00", ["sade"])])

    def test_with_no_primary_caregiver_everyone_is_told_at_once(self):
        self.add()
        self.coach.access.end(self.circle, self.sade_id, self.owner)
        self.assertEqual(self.pushes(21, 30, days=1), [("21:00", ["femi", "tayo"])])

    def test_nobody_is_told_when_the_doses_were_taken(self):
        self.add()
        for _ in range(3):
            self.until(20, 15, days=0 if self.s.clock.now.hour < 20 else 1)
            self.took()
        self.assertEqual(self.pushes(23), [])
        self.assertIn("The last 7 days: 3 of 3 taken", self.sade.get(self.list).text)

    def test_a_paused_medicine_is_never_missed(self):
        at = self.add()
        self.pushes(21, 30)
        self.sade.post(f"{at}/pause", on="1")
        self.assertEqual(self.pushes(23, days=4), [])

    def test_pausing_or_removing_one_while_it_waits_for_an_answer_alerts_nobody(self):
        for end in ({"path": "/pause", "on": "1"}, {"path": "/remove"}):
            at = self.add(end["path"])
            self.sade.post(f"{at}/dont-skip", on="1")
            self.until(20, 5, days=0 if self.s.clock.now.hour < 20 else 1)
            self.sade.post(at + end["path"], **{k: v for k, v in end.items() if k != "path"})
            self.assertEqual(self.pushes(23), [], end)

    def test_an_alert_nobody_acted_on_doesnt_silence_the_next(self):
        self.miss_two()
        self.pushes(23)
        self.assertEqual(self.pushes(23, days=2), [("21:00", ["femi", "sade", "tayo"])])
        self.reply("sade", "check")
        self.sade.post(f"{self.list}/1/dont-skip", on="1")
        self.assertIn("4 reminders", self.page("sade"))

    def test_a_server_that_was_down_gives_them_time_to_answer(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.until(20)
        self.s.clock.now = self.s.clock.now.replace(hour=21, minute=6)
        self.assertEqual(self.pushes(22), [("21:40", ["sade"])])

    def test_quiet_hours_hold_it_unless_marked_wake_me(self):
        for who, more in (("tayo", {}), ("femi", {f"wake{self.circle}": "1"})):
            page = self.people[who].post("/preferences", quiet_start="21:30", quiet_end="07:00", cadence="weekly", zone="UTC", **more)
            self.assertEqual(page.status, 200)
        self.miss_two()
        self.assertEqual(self.pushes(9, days=1), [("22:00", ["femi"]), ("07:00", ["tayo"])])

    def test_quiet_hours_are_on_the_caregivers_own_clock(self):
        # 21:00 in Lagos and in the owner's day is 16:00 in New York.
        self.sade.post("/time/pick", zone="America/New_York")
        self.sade.post("/preferences", quiet_start="20:00", quiet_end="23:00", cadence="weekly")
        self.miss_two()

    def test_what_waited_isnt_sent_once_someone_is_checking_or_it_ended(self):
        self.tayo.post("/preferences", quiet_start="21:30", quiet_end="22:30", cadence="weekly", zone="UTC")
        self.miss_two()
        self.pushes(22, 5)
        self.reply("femi", "check")
        self.assertEqual(self.pushes(22, 55), [])

    def test_someone_who_left_hears_nothing_and_keeps_nothing_about_it(self):
        self.miss_two()
        self.pushes(22, 5)
        self.coach.access.end(self.circle, self.tayo_id, self.owner)
        self.assertNotIn("Amlodipine", self.told("tayo"))
        self.assertEqual(self.tayo.get(f"{self.at}/missed").status, 404)
        self.reply("femi", "check")
        self.assertEqual(self.pushes(23, 30), [("23:10", ["femi", "sade"])])

    def test_a_caregiver_with_their_own_circle_hears_it_in_their_app_without_what_it_is_about(self):
        self.miss_two()
        self.pushes(22, 5)
        with Stream(self.s, self.femi_phone) as stream:
            (alert,) = [m for m in stream.backlog() if m["kind"] == "alert"]
        self.assertEqual((alert["title"], alert["body"]), ("There’s an alert for you", "Open the coach to see it."))
        (shown,) = self.s.call("GET", "/alerts", token=self.femi_phone)[1]["alerts"]
        self.assertEqual((shown["title"], shown["count"]), ("Aunty hasn’t answered 2 reminders for Amlodipine 5 mg", 2))
        # The owner's own phone says nothing about alerts.
        self.assertEqual(self.s.call("GET", "/alerts", token=self.phone)[1], {"alerts": []})
        with Stream(self.s, self.phone) as stream:
            self.assertNotIn("alert", {m["kind"] for m in stream.backlog()})


class CheckingTests(Missed):
    def test_the_page_says_what_is_known_and_first_on_your_people(self):
        self.miss_two()
        page = self.page("sade")
        self.assertIn("Mum hasn’t answered 2 reminders for Amlodipine 5 mg", page)
        self.assertIn("Amlodipine 5 mg, yesterday at 8 pm and today at 8 pm", page)
        self.assertIn("It may have been taken without tapping the button", page)
        self.assertIn("Mum hasn’t answered 2 reminders", self.told("sade").split("Your people")[2][:80])

    def test_two_who_tap_at_once_leave_one_checking_and_both_see_who(self):
        self.miss_two()
        self.pushes(22, 5)
        tokens = [self.token(self.sade_id), self.femi_phone]
        ready, answers = threading.Barrier(2), {}

        def tap(token):
            ready.wait()
            answers[token] = self.ask(token, "POST", "/alerts/1/answer", {"answer": "check"})

        threads = [threading.Thread(target=tap, args=(t,)) for t in tokens]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([status for status, _ in answers.values()], [200, 200])
        checking = [body["alert"]["checking"] for _, body in answers.values()]
        self.assertEqual(sorted(c["you"] for c in checking), [False, True])
        self.assertEqual(checking[0]["name"], checking[1]["name"])
        self.assertIn("is checking on Grandma", self.page("tayo"))

    def test_the_others_see_who_and_since_when_and_cant_answer_for_them(self):
        self.miss_two()
        self.reply("sade", "check")
        self.assertIn("You’re checking on this. The others can see that", self.page("sade"))
        page = self.page("tayo")
        self.assertIn("zz-alias is checking on Grandma", page)
        self.assertIn("is checking, since 9 pm", page)
        self.assertNotIn("<button", self.tayo.get(f"{self.at}/missed").html)
        self.assertIn("zz-alias is checking on Grandma", self.tayo.post(f"{self.at}/missed", answer="taken", alert="1", count="2").text)
        self.assertEqual(self.today()["doses"][-1]["answer"], None)

    def test_checking_pauses_it_for_an_hour_then_everyone_is_told(self):
        self.miss_two()
        self.pushes(21, 30)
        self.reply("sade", "check")
        self.assertEqual(self.pushes(22, 20), [])
        self.assertEqual(self.pushes(23), [("22:30", ["femi", "sade", "tayo"])])
        self.assertIn("Nobody is checking yet", self.page("tayo"))

    def test_i_cant_after_all_tells_the_others_at_once(self):
        self.miss_two()
        self.reply("sade", "check")
        self.reply("sade", "cant")
        self.assertEqual(self.pushed(), ["femi", "tayo"])
        self.assertIn("Nobody is checking yet", self.page("tayo"))

    def test_they_took_it_marks_the_doses_and_ends_it(self):
        self.miss_two()
        self.pushes(22, 5)
        self.reply("sade", "check")
        self.reply("sade", "taken")
        self.assertIn("The last 7 days: 2 of 2 taken", self.sade.get(self.list).text)
        self.assertIn("zz-alias checked on Grandma: the medicine was taken.", self.told("tayo"))
        self.assertNotIn("checked on", self.told("sade"))
        self.assertIn("No alerts about", self.page("tayo"))
        self.assertEqual(self.pushes(19, days=1), [])

    def test_they_didnt_take_it_ends_it_and_the_doses_stay_missed(self):
        self.miss_two()
        self.reply("sade", "check")
        self.reply("sade", "not_taken")
        text = self.sade.get(self.list).text
        self.assertIn("The last 7 days: 0 of 2 taken", text)
        self.assertIn("Not taken: Amlodipine 5 mg, yesterday at 8 pm and today at 8 pm", text)
        # Told already: the next one missed is the first of a new row.
        self.assertEqual(self.pushes(23, days=1), [])
        self.assertEqual(self.pushes(21, 30, days=1), [("21:00", ["sade"])])

    def test_the_owner_answering_after_all_ends_it(self):
        self.miss_two()
        for dose in ("1-202612082000", "1-202612092000"):
            self.assertIn("reminders" if dose.endswith("082000") else "a reminder", self.page("sade"))
            self.ask(self.phone, "POST", f"/doses/{dose}/taken", {})
        self.assertIn("Mum has answered: the medicine was taken", self.told("sade"))
        self.assertEqual(self.pushes(23), [])

    def test_more_missed_doses_join_it_and_nobody_answers_for_ones_they_didnt_see(self):
        self.add(times=("08:00", "20:00"))
        self.assertEqual(self.pushes(9, 30, days=1), [("09:00", ["sade"])])
        old = {"answer": "taken", "alert": "1", "count": "2"}
        # Another medicine's evening dose, marked "don't skip".
        self.sade.post(f"{self.add('Warfarin', times=('09:30',))}/dont-skip", on="1")
        self.sade.post(f"{self.at}/medicines/1/pause", on="1")
        self.pushes(10, 0)
        self.pushes(11, 0, days=1)
        page = self.sade.post(f"{self.at}/missed", **old)
        self.assertEqual((page.status, "There’s more to check on now" in page.text), (409, True))
        self.assertIn("3 reminders for medicines", page.text)
        self.assertIn("0 of 3 taken", self.sade.get(self.list).text)

    def test_no_page_says_who_was_told_and_did_nothing(self):
        self.miss_two()
        self.pushes(23)
        for who in self.people:
            self.assertNotIn("zz-", self.page(who) + self.told(who))

    def test_the_owner_has_no_page_for_it(self):
        self.miss_two()
        self.assertEqual(self.folake.get("/people/mine/missed").status, 403)


class PushTests(Missed):
    def test_one_the_service_didnt_take_is_tried_again_and_a_browser_that_is_gone_isnt(self):
        self.s.web_push.fail = PushError("the push service said 503")
        self.miss_two_quietly()
        self.s.web_push.fail = None
        self.assertEqual(self.pushed(), ["sade"])
        self.assertEqual(self.pushed(), [])
        self.s.web_push.fail = Gone("the push service said 410")
        self.pushes(22, 5)
        self.s.web_push.fail = None
        self.assertEqual(self.pushed(), [])

    def test_each_of_someones_browsers_gets_it_once_also_when_one_had_to_wait(self):
        self.sade.post("/get-alerts", endpoint=FCM + "sades-tablet", zone="UTC")
        self.s.web_push.fail_for = {FCM + "sades-tablet"}
        self.add()
        self.until(21, days=1)
        self.assertEqual((self.pushed(), self.pushed()), (["sade"], []))
        self.s.web_push.fail_for = set()
        self.assertEqual((self.pushed(), self.pushed()), (["sades-tablet"], []))

    def miss_two_quietly(self):
        self.add()
        self.until(21, days=1)
        self.assertEqual(self.pushed(), [])

    def test_one_thats_been_dealt_with_isnt_sent_late(self):
        self.s.web_push.fail = PushError("down")
        self.miss_two_quietly()
        self.s.web_push.fail = None
        self.reply("sade", "check")
        self.assertEqual(self.pushed(), [])

    def test_signing_out_ends_alerts_there_and_signing_in_again_keeps_them(self):
        self.sade.post("/in/" + self.coach.new_sign_in_link(self.sade_id))
        self.miss_two()
        self.tayo.post("/sign-out")
        self.assertEqual(self.pushes(22, 5), [("22:00", ["femi"])])


class DigestTests(Missed):
    def digests(self, who):
        return re.findall(r"(\w+’s medicines,? [^:]*: .*?)(?= OK )", self.told(who))

    def test_each_caregiver_gets_one_as_often_as_they_choose(self):
        self.tayo.post("/preferences", quiet_start="", quiet_end="", cadence="few_days", zone="UTC")
        self.femi.post("/preferences", quiet_start="", quiet_end="", cadence="weekly", zone="UTC")
        self.add()
        self.until(20, 5)
        self.took()
        self.until(7, 30, days=1)
        self.assertEqual(self.digests("sade"), [])
        self.until(8, 5)
        self.assertEqual(self.digests("sade"), ["Mum’s medicines yesterday: 1 of 1 taken."])
        self.assertEqual((self.digests("tayo"), self.digests("femi")), ([], []))
        self.until(8, 5, days=2)
        # The latest takes the place of the one before.
        self.assertEqual(self.digests("sade"), ["Mum’s medicines yesterday: 0 of 1 taken. Not answered: Amlodipine 5 mg, yesterday at 8 pm."])
        self.assertEqual(self.digests("tayo"),
                         ["Grandma’s medicines, Tuesday to yesterday: 1 of 3 taken. Not answered: Amlodipine 5 mg, Wednesday at 8 pm and yesterday at 8 pm."])
        self.assertEqual(self.digests("femi"), [])
        self.until(8, 5, days=4)
        self.assertEqual(len(self.digests("femi")), 1)

    def test_its_days_are_named_as_on_the_day_it_is_read(self):
        self.tayo.post("/preferences", quiet_start="", quiet_end="", cadence="few_days", zone="UTC")
        self.add()
        self.until(8, 5, days=3)
        self.assertIn("medicines, Tuesday to yesterday: 0 of 3 taken", self.told("tayo"))
        self.until(8, 5, days=1)
        self.assertIn("medicines, Tuesday to Thursday: 0 of 3 taken", self.told("tayo"))

    def test_nothing_is_sent_when_there_was_nothing_to_take(self):
        self.until(9, days=2)
        self.assertEqual(self.digests("sade"), [])

    def test_a_digest_never_goes_through_the_push_services(self):
        self.add(left=3)
        self.assertEqual(self.pushes(12, days=1), [])


if __name__ == "__main__":
    import unittest
    unittest.main()
