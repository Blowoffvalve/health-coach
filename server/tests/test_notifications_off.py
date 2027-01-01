"""Notifications are off on the owner's phone (#267): when caregivers see it, where, who dismissed it, and that nobody is sent anything."""
import re
import unittest

from tests.test_circles import REPORT
from tests.test_missed_doses import Missed

LINE, CARD = "Notifications are off on Mum’s phone", "Reminders can’t show on Mum’s phone"
TO_DO = "Notifications are turned off. Ask Mum to open the app. It shows how to turn them on."
IN_ALERT = "so Mum may not have seen the reminder"
IN_SUMMARY = f"{CARD}. Notifications are turned off."


class Off(Missed):
    """Sade calls the owner Mum, Tayo Grandma, Femi Aunty. Weighing in is on, which is enough by itself."""

    def setUp(self):
        super().setUp()
        self.only("weigh_in")
        self.report(False)

    def report(self, can_notify, **changes):
        self.assertEqual(self.ask(self.phone, "POST", "/phone/report", {**REPORT, "notifications": can_notify, **changes})[0], 200)

    def only(self, *modules):
        """Switches these features on, and every other off."""
        there = self.ask(self.phone, "GET", "/settings/modules")[1]
        self.coach.circle(self.circle)._set_modules({m: m in modules for m in there})

    def set(self, path, body):
        status, answer = self.ask(self.phone, "PUT", path, body)
        self.assertEqual(status, 200, answer)

    def sees(self, who="sade"):
        """Which of the sign, the line and the card someone sees, on "Your people" and on the owner's page."""
        name = {"sade": "Mum", "tayo": "Grandma", "femi": "Aunty"}[who]
        found = set()
        for where, path in (("list", "/"), ("page", self.at)):
            page = self.people[who].get(path)
            self.assertEqual(page.status, 200, page.text)
            found |= {f"{where} sign"} if re.search(rf"{name}&nbsp;<svg", page.html) else set()
            found |= {f"{where} line"} if f"Notifications are off on {name}’s phone" in page.text else set()
            found |= {f"{where} card"} if f"Reminders can’t show on {name}’s phone" in page.text else set()
        return found

    def ok(self, who="sade"):
        self.assertEqual(self.people[who].post(f"{self.at}/notifications").path, self.at)

    SIGNS = {"list sign", "list line", "page sign", "page line"}
    ALL = SIGNS | {"page card"}


class WhenTests(Off):
    def test_every_caregiver_sees_it_as_soon_as_the_phone_says_so_and_until_it_says_they_are_on(self):
        for who in self.people:
            self.assertEqual(self.sees(who), self.ALL, who)
        self.report(True)
        for who in self.people:
            self.assertEqual(self.sees(who), set(), who)

    def test_with_every_reminder_off_nothing_shows(self):
        self.only()
        self.assertEqual(self.sees(), set())
        self.only("glucose")
        self.assertEqual(self.sees(), set())

    def test_each_kind_of_reminder_is_enough_but_not_with_nothing_to_remind_of(self):
        def medicine():
            self.at_medicine = self.add()
        for module, fill, empty in (
                ("medication", medicine, lambda: self.sade.post(f"{self.at_medicine}/pause", on="1")),
                ("blood_pressure", lambda: self.measure(True), lambda: self.measure(False)),
                ("meals", lambda: self.set("/settings/meal-windows", {"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}]}),
                 lambda: self.set("/settings/meal-windows", {"windows": []})),
                ("walk", lambda: self.set("/settings/walk-times", {"times": ["16:00"]}), lambda: self.set("/settings/walk-times", {"times": []})),
                ("sleep", lambda: self.set("/settings/sleep", {"bedtime": "22:00", "wake": "06:00"}), None)):
            with self.subTest(module):
                self.only(module)
                self.assertEqual(self.sees(), set())
                fill()
                self.assertEqual(self.sees(), self.ALL)
                self.only()
                self.assertEqual(self.sees(), set())
                self.only(module)
                if empty:
                    empty()
                    self.assertEqual(self.sees(), set())

    def measure(self, on):
        self.sade.post(f"{self.at}/blood-pressure/reminders", **({"on": "1"} if on else {}), time="09:00", second="", **{f"day{d}": "1" for d in range(1, 8)})

    def test_a_medicine_nobody_has_checked_yet_doesnt_count(self):
        self.only("medication")
        self.draft()
        self.assertEqual(self.sees(), set())

    def test_an_app_that_sends_no_report_causes_nothing(self):
        with self.coach.store.transaction() as db:
            db.execute("DELETE FROM phone_report")
        self.ask(self.phone, "POST", "/medicines/sync", {})
        self.assertEqual(self.sees(), set())

    def test_after_2_hours_without_contact_nothing_shows_until_the_phone_is_back(self):
        self.ok()
        self.s.clock.advance(hours=1, minutes=59)
        self.assertEqual((self.sees(), self.sees("tayo")), (self.SIGNS, self.ALL))
        self.s.clock.advance(minutes=1)
        self.assertEqual((self.sees(), self.sees("tayo")), (set(), set()))
        self.assertEqual(self.sade.get(f"{self.at}/notifications").path, self.at)
        # Back in touch in any way: the last report still counts, and so does the OK.
        self.assertEqual(self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": []})[0], 200)
        self.assertEqual((self.sees(), self.sees("tayo")), (self.SIGNS, self.ALL))

    def test_while_the_page_says_the_phone_is_offline_it_doesnt_also_say_this(self):
        self.ask(self.phone, "POST", "/medicines/sync", {})
        for _ in range(25):
            self.s.clock.advance(hours=1)
            self.coach.tick()
        self.assertIn("Mum’s phone has been offline since", self.sade.get(self.at).text)
        self.assertEqual(self.sees(), set())
        # Its report comes first when it is back, and the page says that it is back once it has sent the rest.
        self.report(False)
        self.assertEqual(self.sees(), set())
        self.ask(self.phone, "POST", "/medicines/sync", {})
        self.coach.tick()
        page = self.sade.get(self.at).text
        self.assertIn("Mum’s phone is back online", page)
        self.assertNotIn("has been offline since", page)
        self.assertEqual(self.sees(), self.ALL)

    def test_a_restart_of_the_server_changes_nothing(self):
        self.ok()
        self.coach._circles.clear()
        self.assertEqual((self.sees(), self.sees("tayo")), (self.SIGNS, self.ALL))
        self.s.clock.advance(hours=2)
        self.assertEqual(self.sees("tayo"), set())

    def test_the_owner_doesnt_see_it_and_has_no_page_for_it(self):
        for path in (self.at, "/people/mine"):
            page = self.folake.get(path)
            self.assertEqual(page.status, 200)
            self.assertNotRegex(page.text, "Notifications are|can’t show")
        self.assertEqual(self.folake.get(f"{self.at}/notifications").status, 403)
        self.assertEqual(self.folake.post(f"{self.at}/notifications").status, 403)

    def test_nothing_shows_while_coach_is_turned_off(self):
        self.ask(self.phone, "POST", "/turn-off", {})
        self.assertNotRegex(self.sade.get("/").text, "Notifications are|can’t show")
        self.assertFalse(self.coach.circle(self.circle).notifications_off.shows)

    def test_nobody_is_sent_anything(self):
        messages = lambda: self.coach.store.read("SELECT COUNT(*) FROM notification WHERE recipient_id <> ?", (self.owner,))
        before = messages()
        for on in (True, False):
            self.report(on)
            for _ in range(3):
                self.coach.tick()
                self.s.clock.advance(minutes=20)
        self.assertEqual((messages(), self.pushed()), (before, []))


class CardTests(Off):
    def test_what_it_says_and_what_the_line_opens(self):
        page = self.sade.get(self.at)
        self.assertIn(f"{CARD} {TO_DO} OK", page.text)
        self.assertLess(page.html.index(LINE), page.html.index("The phone hasn’t sent anything yet"))
        self.assertLess(page.html.index(CARD), page.html.index('class="rows"'))
        self.ok()
        for path in ("/", self.at):
            opened = self.sade.get(self.sade.get(path).find(r'href="([^"]*/notifications)"'))
            self.assertIn(f"{CARD} ‹ Mum {TO_DO}", opened.text)
            self.assertNotIn(" OK", opened.text)

    def test_ok_is_for_one_caregiver_and_takes_only_the_card(self):
        self.ok()
        self.ok()  # a double tap
        self.assertEqual(self.sees(), self.SIGNS)
        self.assertEqual((self.sees("tayo"), self.sees("femi")), (self.ALL, self.ALL))
        self.report(False)
        self.assertEqual(self.sees(), self.SIGNS)

    def test_once_they_were_on_it_is_back_for_everyone(self):
        self.ok()
        self.ok("tayo")
        self.report(True)
        self.report(False)
        for who in self.people:
            self.assertEqual(self.sees(who), self.ALL, who)

    def test_ok_on_an_old_page_doesnt_hide_the_next_time(self):
        self.report(True)
        self.ok()
        self.report(False)
        self.assertEqual(self.sees(), self.ALL)

    def test_an_older_report_that_comes_late_changes_nothing(self):
        self.report(False, number=8)
        self.ok()
        self.report(True, number=7)
        self.assertEqual(self.sees(), self.SIGNS)

    def test_the_ok_goes_when_their_access_ends(self):
        self.ok()
        self.ok("tayo")
        self.coach.access.end(self.circle, self.tayo_id, self.tayo_id)
        self.assertEqual(self.coach.store.read("SELECT person_id FROM notifications_off_dismissed"), [(self.sade_id,)])
        self.assertNotEqual(self.tayo.post(f"{self.at}/notifications").status, 200)

    def test_the_oks_go_with_the_circle(self):
        self.ok()
        self.ask(self.phone, "POST", "/turn-off", {})
        self.s.clock.advance(days=30)
        self.coach.tick()
        self.assertEqual(self.coach.store.read("SELECT * FROM notifications_off_dismissed"), [])

    def test_a_name_is_shown_as_it_was_typed(self):
        self.sade.post(f"{self.at}/name", name="<b>Mum</b>")
        for path in ("/", self.at, f"{self.at}/notifications"):
            page = self.sade.get(path)
            self.assertNotIn("<b>Mum", page.html)
            self.assertIn("<b>Mum</b>", page.text)


class MedicineTests(Off):
    def setUp(self):
        super().setUp()
        self.only("medication")

    def test_the_alert_about_missed_medicines_says_so_also_after_ok(self):
        at = self.add()
        self.sade.post(f"{at}/dont-skip", on="1")
        self.ok()
        self.until(21, 5)
        self.report(False)
        said = "It may have been taken without tapping the button. Notifications are turned off on Mum’s phone, so Mum may not have seen the reminder."
        self.assertIn(said, self.page("sade"))
        self.assertIn(said, self.told("sade"))
        self.report(True)
        self.assertIn("It may have been taken without tapping the button.", self.page("sade"))
        self.assertNotIn(IN_ALERT, self.page("sade"))

    def test_the_alert_about_several_says_reminders(self):
        self.miss_two()
        self.report(False)
        self.assertIn("so Mum may not have seen the reminders.", self.page("sade"))

    def test_someone_with_an_alert_has_the_sign_and_the_line_on_their_row(self):
        self.miss_two()
        self.report(False)
        self.assertIn("Mum hasn’t answered 2 reminders", self.told("sade"))
        self.assertLessEqual(self.ALL, self.sees())
        self.assertIn(CARD, self.sade.get(self.sade.get("/").find(r'href="([^"]*/notifications)"')).text)

    def test_the_summary_ends_with_it_until_ok_or_until_they_are_on(self):
        self.add()
        for who in ("sade", "tayo"):
            self.people[who].post("/preferences", quiet_start="", quiet_end="", cadence="daily", zone="UTC")
        self.until(8, 5, days=1)
        self.report(False)
        self.assertRegex(self.told("sade"), f"Mum’s medicines yesterday: 0 of 1 taken.*{IN_SUMMARY} OK")
        self.ok()
        self.assertIn("Mum’s medicines yesterday", self.told("sade"))
        self.assertNotIn(CARD, self.told("sade"))
        self.assertIn("Reminders can’t show on Grandma’s phone. Notifications are turned off.", self.told("tayo"))
        self.report(True)
        self.assertNotIn("can’t show", self.told("tayo"))

    def test_it_causes_no_summary_and_joins_no_other_message(self):
        self.only("weigh_in")
        self.until(9, days=2)
        self.report(False)
        self.assertEqual(self.sees(), self.ALL)
        self.coach.access.end(self.circle, self.tayo_id, self.owner)
        self.assertIn("Tayo no longer sees", self.told("sade").replace(self.coach.store.alias(self.circle, self.tayo_id), "Tayo"))
        self.assertNotIn(CARD, self.told("sade"))


if __name__ == "__main__":
    unittest.main()
