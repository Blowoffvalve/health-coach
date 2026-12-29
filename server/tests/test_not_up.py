"""The alert that the owner isn't up yet, by itself and beside one about missed doses (#137)."""
import re
import time
import unittest
from datetime import timedelta

from tests.harness import PHONE, Stream, sample, steps
from tests.test_missed_doses import Missed

DISEASES = r"(?i)stroke|fall|fell|heart attack|emergency|danger|urgent|wrong|worr|unwell|collapse|dead|diabet|hypo"


class NotUp(Missed):
    """Folake's set wake time is 7 am, so with nothing else known the alert goes at 9. It is Wednesday 9 December 2026, midnight. Her
    phone sends something every 10 minutes."""

    def setUp(self):
        super().setUp()
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": "UTC"})
        self.silent = False
        self.s.clock.now = self.s.clock.now.replace(hour=0) + timedelta(days=1)

    def step(self):
        self.s.clock.advance(minutes=10 - self.s.clock.now.minute % 10)
        if not self.silent:
            self.send()

    def send(self, *samples):
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": list(samples)})
        self.assertEqual(status, 200, body)

    def walk(self, count=300):
        self.send(steps(f"w{self.s.clock.now}", self.s.clock.now - timedelta(minutes=15), count, source=PHONE, offset=0))

    def heart(self, ago=timedelta(minutes=30)):
        at = self.s.clock.now - ago
        self.send(sample("heart_rate", f"h{at}", at, at + timedelta(minutes=1), offset=0, series=[{"time": at.isoformat(), "bpm": 60}]))

    def unlock(self):
        self.ask(self.phone, "POST", "/phone/unlocks", {"time": self.s.clock.now.isoformat(), "zone": "UTC"})

    def tap(self, who, kind, answer):
        """A button on one of the cards on "Your people"."""
        page = self.people[who].get("/")
        form = page.find(rf'<form method="post" action="{self.at}/{kind}">((?:<input[^>]*>)*<input type="hidden" name="answer" value="{answer}">.*?)</form>')
        return self.people[who].post(f"{self.at}/{kind}", **dict(re.findall(r'name="(\w+)" value="([^"]*)"', form)))

    def cards(self, who):
        return re.findall(r'<div class="card"><h2>(.*?)</h2>', self.people[who].get("/").html)

    def answers(self):
        with self.coach.store.transaction() as db:
            return [a for (a,) in db.execute("SELECT answer FROM dose WHERE circle_id = ? ORDER BY due_utc", (self.circle,))]


UP, DOSE = "Mum isn’t up yet, as far as we can tell", "Mum hasn’t answered 2 reminders for Amlodipine 5 mg"


class WhenTests(NotUp):
    def test_it_goes_2_hours_after_the_usual_time_to_the_primary_caregiver_then_to_everyone(self):
        self.assertEqual(self.pushes(12), [("09:00", ["sade"]), ("10:00", ["femi", "tayo"])])

    def test_someone_up_before_their_set_wake_time_causes_none(self):
        self.pushes(5, 20)
        self.unlock()
        self.assertEqual(self.pushes(23, 50), [])

    def test_a_look_at_the_phone_in_the_night_doesnt_hold_it_back(self):
        self.pushes(2, 10)
        self.unlock()
        self.assertEqual(self.pushes(9, 30), [("09:00", ["sade"])])

    def test_steps_or_the_end_of_the_night_hold_it_back(self):
        self.pushes(8, 30)
        self.walk()
        self.assertEqual(self.pushes(12), [])
        self.pushes(8, 0, days=1)
        end = self.s.clock.now - timedelta(minutes=30)
        self.send(sample("sleep", "night", end - timedelta(hours=8), end, offset=0, stages=[]))
        self.assertEqual(self.pushes(12), [])

    def test_the_hours_can_be_changed_and_never_is_never(self):
        self.assertEqual(self.sade.post(f"{self.at}/first-up/alert", hours="4", me="1").status, 200)
        self.assertEqual(self.pushes(11, 30), [("11:00", ["sade"])])
        self.sade.post(f"{self.at}/first-up/alert", hours="0", me="1")
        self.assertEqual(self.pushes(23, days=2), [])
        self.assertEqual(self.cards("sade"), [])

    def test_a_time_after_midnight_still_belongs_to_the_day_before(self):
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "06:00", "wake": "15:00", "zone": "UTC"})
        self.sade.post(f"{self.at}/first-up/alert", hours="10", me="1")
        self.pushes(23, 50)
        self.assertEqual(self.pushes(1, 30, days=1), [("01:00", ["sade"])])
        self.assertIn("since 12 pm on Wednesday", self.told("sade"))

    def test_another_day_without_a_sign_is_told_again(self):
        self.pushes(12)
        self.assertEqual(self.pushes(12, days=1), [("09:00", ["femi", "sade", "tayo"])])

    def test_each_caregiver_can_switch_it_off_for_themselves(self):
        self.sade.post(f"{self.at}/first-up/alert", hours="2", me="0")
        self.femi.post(f"{self.at}/first-up/alert", me="0")
        self.assertEqual(self.pushes(12), [("09:00", ["tayo"])])
        self.assertEqual((self.cards("sade"), self.cards("tayo")), ([], ["Grandma isn’t up yet, as far as we can tell"]))

    def test_it_waits_through_quiet_hours(self):
        self.sade.post("/preferences", quiet_start="22:00", quiet_end="09:30", cadence="weekly", zone="UTC")
        self.assertEqual(self.pushes(9, 50), [("09:30", ["sade"])])

    def test_it_works_with_the_medicines_module_off(self):
        self.sade.post(f"{self.at}/features", module="medication", on="0")
        self.assertEqual(self.pushes(9, 30), [("09:00", ["sade"])])
        self.assertEqual(self.cards("sade"), [UP])
        self.tap("sade", "not-up", "up")
        self.assertEqual(self.cards("sade"), [])

    def test_not_on_the_day_the_phone_was_paired(self):
        self.pushes(8)
        self.phone = self.token(self.owner)
        self.assertEqual(self.pushes(12), [])
        self.assertEqual(self.pushes(9, 30, days=1), [("09:00", ["sade"])])


    def test_not_on_the_day_they_land_somewhere_else(self):
        self.pushes(7, 10)
        self.unlock()
        self.pushes(23, 50)
        # 9 am the next day in Tokyo.
        self.ask(self.phone, "POST", "/samples", {"zone": "Asia/Tokyo", "samples": []})
        self.coach.tick()
        self.assertEqual((f"{self.s.clock.now.astimezone(self.coach.circle(self.circle).zone):%H}", self.pushed()), ("08", []))
        for _ in range(12):
            self.s.clock.advance(minutes=10)
            self.ask(self.phone, "POST", "/samples", {"zone": "Asia/Tokyo", "samples": []})
            self.assertEqual(self.pushed(), [])


class SilentPhoneTests(NotUp):
    def setUp(self):
        super().setUp()
        # The server's first owner runs it.
        self.admins = self.token(self.owner_of(1))

    def admin_told(self):
        return [r["title"] for r in self.s.call("GET", "/reminders", token=self.admins)[1]["reminders"] if "stopped" in r["title"]]

    def test_the_admin_is_told_once_and_no_caregiver(self):
        self.pushes(6)
        self.silent = True
        self.assertEqual(self.pushes(23), [])
        self.assertEqual(self.admin_told(), ["Folake's phone has stopped sending"])
        self.assertEqual([self.cards(who) for who in self.people], [[], [], []])
        self.assertIsNotNone(self.coach.circle(self.circle).silent_since())

    def test_once_it_is_back_without_a_sign_the_alert_goes(self):
        self.pushes(6)
        self.silent = True
        self.pushes(11)
        self.silent = False
        self.assertEqual(self.pushes(11, 50), [("11:30", ["sade"])])
        self.assertEqual(self.admin_told(), [])

    def test_a_phone_thats_connected_is_in_touch_though_it_sends_nothing(self):
        self.pushes(6)
        self.silent = True
        with Stream(self.s, self.phone) as _:
            went = []
            while self.s.clock.now.hour < 9:
                self.step()
                self.wait_for_the_stream()
                self.coach.tick()
                went += self.pushed()
        self.assertEqual((went, self.admin_told()), (["sade"], []))

    def wait_for_the_stream(self):
        """Until the server's thread for it has looked at the clock, which it does at least every second."""
        circle, until = self.coach.circle(self.circle), time.monotonic() + 5
        with self.coach.new:
            self.coach.new.notify_all()
        while circle._touched_at != self.s.clock.now:
            self.assertLess(time.monotonic(), until)
            time.sleep(0.005)

    def test_one_that_went_silent_shortly_before_tells_no_caregiver(self):
        self.pushes(7, 10)
        self.silent = True
        self.assertEqual(self.pushes(9), [])
        self.assertEqual(self.admin_told(), [])
        self.pushes(9, 20)
        self.assertEqual(self.admin_told(), ["Folake's phone has stopped sending"])

    def test_one_that_is_just_back_has_time_to_send_what_it_had(self):
        self.pushes(6)
        self.silent = True
        self.pushes(11)
        self.send()
        self.coach.tick()
        self.assertEqual(self.pushed(), [])
        at = self.s.clock.now.replace(hour=7, minute=30)
        self.send(steps("late", at, 300, source=PHONE, offset=0))
        self.silent = False
        self.assertEqual(self.pushes(15), [])


class WordsTests(NotUp):
    def test_the_page_says_what_is_known(self):
        self.pushes(9)
        page = self.sade.get(f"{self.at}/not-up").text
        self.assertIn(UP, page)
        self.assertIn("It’s 9 am for Mum, whose wake time is set to 7 am.", page)
        self.assertIn("Phone Not used since 4 am Steps None since 4 am", page)
        self.assertIn("A call will tell you more than this page can.", page)
        self.assertNotIn("atch", page)  # there is none
        self.assertIn("No phone use or steps since 4 am.", self.told("sade"))
        self.assertIn(UP, self.sade.get(self.at).text)

    def test_a_worn_watch_says_they_may_be_resting_at_the_same_time(self):
        self.pushes(8, 50)
        self.heart()
        self.assertEqual(self.pushes(9, 10), [("09:00", ["sade"])])
        self.assertIn("A watch or band suggests Mum is still resting.", self.told("sade"))

    def test_a_watch_that_isnt_worn_cant_tell(self):
        self.heart(timedelta(days=2))
        self.pushes(9)
        self.assertIn("isn’t being worn, so it can’t say if Mum is asleep", self.told("sade"))

    def test_a_few_steps_are_said(self):
        self.pushes(8)
        self.walk(40)
        self.pushes(9)
        self.assertIn("No phone use since 4 am, and only 40 steps.", self.told("sade"))

    def test_the_usual_time_is_that_weekdays(self):
        for weeks in range(1, 5):
            at = self.s.clock.now - timedelta(days=7 * weeks) + timedelta(hours=8, minutes=1)
            self.send(steps(f"u{weeks}", at, 300, source=PHONE, offset=0))
        self.assertEqual(self.pushes(10, 30), [("10:10", ["sade"])])
        self.assertIn("who is usually up at about 8 am on a Wednesday", self.told("sade"))

    def test_nothing_names_a_disease_or_claims_danger(self):
        self.add()
        self.pushes(8, 50)
        self.heart()
        self.pushes(9)
        shown = [self.told("sade"), self.sade.get(f"{self.at}/not-up").text]
        self.heart(timedelta(hours=5))
        self.tap("sade", "not-up", "check")
        shown += [self.told("sade"), self.told("tayo"), self.sade.get(f"{self.at}/first-up/alert").text, self.sade.get(f"{self.at}/not-up").text]
        self.tap("sade", "not-up", "up")
        for text in shown + [self.told("tayo")]:
            self.assertNotRegex(text, DISEASES)

    def test_the_message_itself_carries_nothing(self):
        self.pushes(9)
        with self.coach.store.transaction() as db:
            self.assertEqual(db.execute("SELECT DISTINCT title, body FROM notification WHERE kind = 'alert'").fetchall(), [("There’s an alert for you", "")])


class EndTests(NotUp):
    def test_the_first_sign_ends_it_and_says_so(self):
        for sign in (self.unlock, self.walk):
            self.pushes(9, 30, days=0 if self.s.clock.now.hour < 9 else 1)
            self.assertEqual(self.cards("sade"), [UP])
            sign()
            self.assertEqual(self.cards("sade"), [])
            self.assertRegex(self.told("sade"), f"Mum was first up at 9:[0-9]+ am on {self.s.clock.now:%A}")
        self.assertEqual(self.pushes(23), [])

    def test_mum_is_up_now_ends_it_for_the_day_and_tells_the_others(self):
        self.pushes(10)
        self.tap("tayo", "not-up", "up")
        self.assertIn("said on Wednesday that Mum was up.", self.told("sade"))
        self.assertEqual(self.pushes(23), [])
        self.assertEqual(self.pushes(9, days=1), [("09:00", ["sade"])])
        # Beside the new alert, the old outcome would read as if it were about now.
        self.assertNotIn("said on Wednesday", self.told("sade"))

    def test_checking_pauses_it_and_the_others_see_who(self):
        self.pushes(9)
        self.tap("sade", "not-up", "check")
        self.assertIn("You’re checking on this. The others can see that.", self.told("sade"))
        self.assertIn("is checking, since 9 am. You’ll be told how it went.", self.told("tayo"))
        self.assertEqual(self.pushes(9, 50), [])
        self.assertEqual(self.pushes(10, 30), [("10:00", ["femi", "sade", "tayo"])])

    def test_turning_off_coach_ends_it(self):
        self.pushes(9)
        self.ask(self.phone, "POST", "/turn-off")
        self.assertEqual(self.cards("sade"), [])


class BothTests(NotUp):
    """Two evenings weren't answered, and then there is no sign of her in the morning."""

    def setUp(self):
        super().setUp()
        self.pushes(8)
        self.walk()
        self.add()
        self.pushes(9)
        self.walk()
        self.pushes(9, days=1)
        self.walk()
        self.assertEqual(self.pushes(21, 10), [("21:00", ["sade"])])

    def both(self):
        """Until both are open, the next morning at 9."""
        self.assertEqual(self.pushes(9, days=1), [("22:00", ["femi", "tayo"]), ("09:00", ["sade"])])
        self.assertEqual(self.cards("sade"), [UP, DOSE])

    def test_an_open_one_about_missed_doses_never_holds_it_back(self):
        self.both()
        self.assertEqual(self.pushes(12), [("10:00", ["femi", "tayo"])])

    def test_two_caregivers_can_take_one_each(self):
        self.both()
        self.tap("sade", "not-up", "check")
        self.assertIn("I’ll check on the medicine", self.told("sade"))
        self.tap("tayo", "missed", "check")
        text = self.told("sade")
        self.assertIn("You’re checking on this", text)
        self.assertIn("is checking, since 9 am", text)

    def test_mum_is_up_now_never_answers_a_missed_dose(self):
        self.both()
        self.tap("sade", "not-up", "up")
        self.assertEqual(self.cards("sade"), [DOSE])
        self.assertEqual(self.answers()[-2:], [None, None])

    def test_answering_for_the_medicine_leaves_the_other_open(self):
        self.both()
        self.tap("sade", "missed", "taken")
        self.assertEqual(self.cards("sade"), [UP])
        self.assertEqual(self.answers()[-2:], ["taken", "taken"])
        self.assertEqual(self.pushes(10, 30), [("10:00", ["femi", "tayo"])])

    def test_checking_on_one_pauses_only_that_one(self):
        self.both()
        self.tap("sade", "missed", "check")
        self.assertEqual(self.pushes(9, 50), [])
        # The one about her being up goes on to everyone, and an hour after "I'll check" so does the other.
        self.assertEqual(self.pushes(10, 30), [("10:00", ["femi", "femi", "sade", "tayo", "tayo"])])

    def test_what_waits_for_quiet_hours_about_one_isnt_dropped_with_the_other(self):
        self.femi.post("/preferences", quiet_start="21:30", quiet_end="10:30", cadence="weekly", zone="UTC")
        self.pushes(9, days=1)
        self.tap("sade", "not-up", "up")
        self.assertEqual(self.pushes(11), [("10:30", ["femi"])])

    def test_answering_a_reminder_shows_she_is_up_and_leaves_the_missed_doses(self):
        self.both()
        status, body = self.ask(self.phone, "POST", "/doses/1-202612102000/taken", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(self.cards("sade")), 1)
        self.assertIn("hasn’t answered", self.cards("sade")[0])

    def test_neither_kind_takes_the_others_answers(self):
        self.both()
        token = self.token(self.sade_id)
        alerts = {a["kind"]: a["id"] for a in self.s.call("GET", "/alerts", token=token)[1]["alerts"]}
        for kind, answer in (("missed_dose", "up"), ("not_up", "taken")):
            self.assertEqual(self.ask(token, "POST", f"/alerts/{alerts[kind]}/answer", {"answer": answer, "count": 2})[0], 400)
        self.assertEqual(self.answers()[-2:], [None, None])


class SettingsTests(NotUp):
    def test_only_the_owner_and_primary_caregivers_change_the_hours(self):
        self.assertNotIn("<select", self.tayo.get(f"{self.at}/first-up/alert").html)
        self.tayo.post(f"{self.at}/first-up/alert", hours="0", me="1")
        self.assertEqual(self.record()[0][0], "sleep")
        self.sade.post(f"{self.at}/first-up/alert", hours="3", me="1")
        self.assertEqual(self.record()[0], ("not_up", {"hours": 2}, {"hours": 3}))
        self.assertIn("changed Mum’s “not up yet” alert 3 hours, was 2 hours.", self.sade.get(f"{self.at}/changes").text)
        self.assertEqual(self.folake.post("/people/mine/first-up/alert", hours="0").status, 200)
        self.assertIn("never, was 3 hours", self.sade.get(f"{self.at}/changes").text)

    def test_what_isnt_a_choice_is_refused(self):
        for hours in ("13", "", "-1", "x"):
            self.assertEqual(self.sade.post(f"{self.at}/first-up/alert", hours=hours, me="1").status, 400)

    def test_the_owner_isnt_asked_whether_to_tell_themselves(self):
        page = self.folake.get("/people/mine/first-up/alert")
        self.assertIn("If you aren’t up as usual", page.text)
        self.assertNotIn("Just for you", page.text)


if __name__ == "__main__":
    unittest.main()
