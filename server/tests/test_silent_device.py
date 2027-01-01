"""A watch or band that stops sending (#166): when its owner is reminded, what ends or puts off the reminder, and what caregivers see."""
import unittest
from datetime import timedelta

from tests.harness import FITBIT, PHONE, sample, steps
from tests.test_blood_pressure import SAMSUNG
from tests.test_measuring import Measuring
from tests.test_medicines import Medicines

TITLE = "Your watch isn't sending readings"
LATER, TOMORROW, CLOSE = "Remind me later", "Remind me tomorrow", "Close"


class Silent(Measuring):
    """Folake's Galaxy Watch sends its last reading on Tuesday 8 December at 9 pm. Her phone stays in touch: it goes on sending the steps it
    counts itself. Blood pressure is on, but nobody asked to be reminded of it."""
    shows = ["device"]

    def setUp(self):
        super().setUp()
        self.phone_is_on = True
        self.sync()
        self.wait(21, 0)
        self.wear()

    def sync(self, *skipped):
        status, body = self.s.call("POST", "/medicines/sync", {"shows": self.shows, "skipped": [
            {"reminder": i, "skipped": on} for i, on in skipped]}, token=self.phone)
        self.assertEqual(status, 200, body)
        return body["measuring"]

    def wear(self, ago=timedelta(), device="watch", source=SAMSUNG):
        """A reading that ended so long ago."""
        at = self.s.clock.now - ago - timedelta(minutes=1)
        self.send(sample("heart_rate", f"h{at}{source}", at, at + timedelta(minutes=1), source=source, offset=0,
                         series=[{"time": at.isoformat(), "bpm": 70}]) | ({"device_type": device} if device else {}))

    def send(self, *records):
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": list(records)})
        self.assertEqual(status, 200, body)

    def wait(self, hour, minute=0, days=0):
        """Moves the clock there, with the scheduler running every 10 minutes, or every hour when nothing is due, and the phone sending each time. Answers the notifications
        about the watch, as (when, title)."""
        to, sent = self.s.clock.now.replace(hour=hour, minute=minute) + timedelta(days=days), []
        while self.s.clock.now < to:
            now = self.s.clock.now
            every = 60 if now.hour < 7 or now.hour >= 20 or 15 <= now.hour < 18 else 10
            self.s.clock.now = min(to, now + timedelta(minutes=every - now.minute % every))
            before = self.notified()
            if self.phone_is_on:
                self.send(steps(f"p{self.s.clock.now}", self.s.clock.now - timedelta(minutes=5), 3, minutes=5, source=PHONE, offset=0))
            self.coach.tick()
            sent += [(f"{self.s.clock.now:%d %H:%M}", title) for title in self.notified()[len(before):]]
        return sent

    def notified(self):
        return [title for (title,) in self.coach.circle(self.circle)._sent("title", "kind = 'device'")]

    def there(self):
        """The one reminder the phone shows, None if there is none."""
        found = self.sync()["reminders"]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def tap(self, skipped=True):
        self.sync((self.there()["id"], skipped))

    def quiet(self, start, end):
        self.folake.post("/people/mine/preferences", voice="1", quiet_start=start, quiet_end=end)


class ReminderTests(Silent):
    def test_12_hours_after_the_last_reading_it_is_on_the_home_screen(self):
        self.wait(8, 50, days=1)
        self.assertIsNone(self.there())
        self.wait(9, 0)
        there = self.there()
        self.assertEqual((there["title"], there["state"], there["step"], there["sound"]), (TITLE, "open", 1, None))
        self.assertEqual(there["detail"], "The last one was at 9 pm yesterday. Put the watch on and check that it's charged. "
                                          "If that doesn't help, open Samsung Health.")
        self.assertEqual((there["button"], there["app"], there["later"]), ("Open Samsung Health", "samsung_health", LATER))

    def test_then_a_silent_notification_and_one_sound_in_the_evening(self):
        self.assertEqual(self.wait(18, 50, days=1), [("09 09:10", TITLE)])
        self.assertEqual((self.there()["step"], self.there()["sound"]), (2, None))
        self.assertEqual(self.wait(19), [("09 19:00", TITLE)])
        self.assertEqual(self.there()["step"], 3)
        self.assertTrue(self.there()["sound"])
        self.assertEqual(self.wait(23, 50), [])

    def test_once_a_day_for_3_days_and_then_no_more(self):
        self.assertEqual([at for at, _ in self.wait(23, 0, days=6)],
                         [f"{d:02} {t}" for d in (9, 10, 11) for t in ("09:10", "19:00")])
        self.assertIsNone(self.there())

    def test_after_readings_came_a_new_silence_starts_again(self):
        self.wait(23, 0, days=4)
        self.wear()
        self.assertEqual([at for at, _ in self.wait(23, 0, days=1)], ["13 11:10", "13 19:00"])

    def test_readings_take_it_away(self):
        self.wait(9, 30, days=1)
        version = self.coach.circle(self.circle).medication.version
        self.wear()
        self.assertIsNone(self.there())
        self.assertGreater(self.coach.circle(self.circle).medication.version, version)

    def test_readings_that_are_old_themselves_dont(self):
        # The watch still isn't sending: this one was late.
        self.wait(10, 0, days=1)
        self.wear(ago=timedelta(hours=12, minutes=30))
        self.assertIn("The last one was at 9:30 pm yesterday", self.there()["detail"])
        self.assertEqual([at for at, _ in self.wait(23, 0, days=4)], ["09 19:00"] + [f"{d} {t}" for d in (10, 11) for t in ("09:10", "19:00")])

    def test_it_waits_until_quiet_hours_are_over(self):
        self.quiet("22:00", "10:30")
        self.assertEqual([at for at, _ in self.wait(23, 50, days=1)], ["09 10:40", "09 19:00"])

    def test_no_sound_in_quiet_hours(self):
        self.quiet("18:00", "08:00")
        self.assertEqual([at for at, _ in self.wait(23, 50, days=1)], ["09 09:10"])

    def test_it_needs_no_feature(self):
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertEqual([at for at, _ in self.wait(23, 0, days=1)], ["09 09:10", "09 19:00"])

    def test_it_is_shown_in_full_also_with_names_hidden(self):
        self.wait(9, 0, days=1)
        self.assertTrue(self.there()["plain"])

    def test_it_shares_the_one_sound_with_blood_pressure(self):
        self.remind("13:00")
        self.wait(18, 50, days=1)
        before = self.coach.circle(self.circle)._sent("id", "kind IN ('measure', 'device')")
        self.wait(23, 0)
        self.assertEqual(len(self.coach.circle(self.circle)._sent("id", "kind IN ('measure', 'device')")), len(before) + 1)


class DeviceTests(Silent):
    def shown_for(self, device, source):
        self.wait(22, 0)
        self.wear(device=device, source=source)
        self.wait(10, 10, days=1)
        there = self.there()
        return there["title"], there["button"], there["app"]

    def test_a_fitbit_band(self):
        self.assertEqual(self.shown_for("band", FITBIT), ("Your band isn't sending readings", "Open Google Health", "google_health"))

    def test_one_that_doesnt_say_what_it_is(self):
        self.assertEqual(self.shown_for(None, FITBIT), ("Your watch or band isn't sending readings", "Open Google Health", "google_health"))

    def test_an_app_the_coach_doesnt_know_has_no_button(self):
        self.assertEqual(self.shown_for("watch", "com.example.watch"), (TITLE, None, None))
        self.assertNotIn("open", self.there()["detail"])

    def test_with_two_none_while_either_sends(self):
        self.wait(23, 0)
        self.wear(device="band", source=FITBIT)
        self.wait(10, 50, days=1)
        self.assertIsNone(self.there())
        self.wait(11, 0)
        self.assertEqual(self.there()["button"], "Open Google Health")


class NobodysTests(Measuring):
    def test_someone_without_a_watch_or_band_never_gets_any_of_it(self):
        self.assertEqual(Silent.sync(self)["reminders"], [])
        for _ in range(4):
            Silent.send(self, steps(f"p{self.s.clock.now}", self.s.clock.now, 500, source=PHONE, offset=0),
                        steps(f"s{self.s.clock.now}", self.s.clock.now, 500, source=SAMSUNG, offset=0) | {"device_type": "phone"})
            self.s.clock.advance(hours=13)
            Silent.send(self)
            self.coach.tick()
            self.assertEqual(Silent.sync(self)["reminders"], [])
            self.assertNotIn("isn’t sending readings", self.sade.get(self.at).text)

    shows = ["device"]


class PhoneTests(Silent):
    def test_with_the_phone_off_for_two_days_nothing_about_the_watch_appears(self):
        self.phone_is_on = False
        self.assertEqual(self.wait(21, 0, days=2), [])
        self.assertNotIn("isn’t sending readings", self.sade.get(self.at).text)
        # On again: what the watch kept takes a while to come.
        self.phone_is_on = True
        self.assertEqual(self.wait(22, 0), [])
        self.assertIsNone(self.there())
        self.assertNotIn("isn’t sending readings", self.sade.get(self.at).text)
        self.wear()
        self.assertEqual(self.wait(8, 0, days=1), [])

    def test_a_phone_that_syncs_its_reminders_before_its_readings_is_also_just_back(self):
        self.phone_is_on = False
        self.wait(21, 0, days=2)
        self.sync()
        self.phone_is_on = True
        self.assertEqual(self.wait(22, 0), [])
        self.assertIsNone(self.there())
        self.assertNotIn("isn’t sending readings", self.sade.get(self.at).text)

    def test_a_restart_of_the_server_doesnt_cut_that_short(self):
        self.phone_is_on = False
        self.wait(12, 0, days=2)
        self.phone_is_on = True
        self.wait(12, 30)
        self.coach._circles.clear()
        self.sync()
        self.assertEqual([at for at, _ in self.wait(23, 0)], ["10 14:20", "10 19:00"])

    def test_flying_west_it_doesnt_come_back_at_midnight(self):
        self.wait(9, 20, days=1)
        self.quiet("22:00", "08:00")
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "Pacific/Honolulu", "samples": []})
        self.assertEqual(status, 200, body)
        self.assertIsNone(self.there())  # the evening before, there
        self.s.clock.advance(hours=1)
        self.assertIsNone(self.there())

    def test_a_watch_that_stays_silent_once_the_phone_is_back_is_told(self):
        self.phone_is_on = False
        self.wait(12, 0, days=2)
        self.phone_is_on = True
        self.assertEqual([at for at, _ in self.wait(23, 0)], ["10 14:20", "10 19:00"])

    def test_the_phone_going_off_later_takes_no_more_places(self):
        self.wait(9, 0, days=1)
        self.phone_is_on = False
        self.assertEqual([at for at, _ in self.wait(23, 0)], ["09 09:10"])

    def test_after_coach_was_off_the_12_hours_start_again(self):
        circle = self.coach.circle(self.circle)
        with self.coach.store.transaction() as db:
            db.execute("INSERT INTO time_off VALUES (?, '2026-12-08T21:30:00.000Z', '2026-12-09T20:00:00.000Z', 0)", (self.circle,))
        self.assertEqual(self.wait(7, 50, days=2), [])
        self.assertIsNone(circle.silent_device.outage())
        self.assertEqual([at for at, _ in self.wait(23, 0)], ["10 08:10", "10 19:00"])


class OlderAppTests(Silent):
    shows = []

    def test_an_app_that_cant_show_it_gets_none_and_no_places_are_taken(self):
        self.assertEqual(self.wait(23, 0, days=1), [])
        self.assertIsNone(self.there())


class PutOffTests(Silent):
    def setUp(self):
        super().setUp()
        self.wait(9, 20, days=1)

    def test_later_comes_back_in_the_evening_with_the_one_sound(self):
        self.assertEqual(self.there()["later"], LATER)
        self.tap()
        there = self.there()
        self.assertEqual((there["state"], there["title"], there["detail"], there["button"]),
                         ("skipped", "We'll remind you this evening", "If your watch sends readings before then, we won't.", None))
        self.assertEqual(self.wait(10, 30), [])
        self.assertIsNone(self.there())
        self.assertEqual(self.wait(18, 50), [])
        self.assertIsNone(self.there())
        self.assertEqual(self.wait(19), [("09 19:00", TITLE)])
        self.assertEqual((self.there()["state"], self.there()["step"], self.there()["later"]), ("open", 3, TOMORROW))
        self.assertTrue(self.there()["sound"])

    def test_what_it_will_say_comes_with_it_for_a_phone_without_a_connection(self):
        there = self.there()
        self.assertEqual(there["if_tapped"], {"title": "We'll remind you this evening", "detail": "If your watch sends readings before then, we won't."})
        self.tap()
        self.assertEqual(self.there()["if_tapped"], {"title": there["title"], "detail": there["detail"]})

    def test_without_a_connection_the_mornings_goes_when_it_would_promise_an_evening_that_is_there(self):
        self.assertEqual(self.there()["until"], "2026-12-09T19:00:00.000Z")
        self.wait(19, 0)
        self.assertEqual(self.there()["until"], "2026-12-10T00:00:00.000Z")

    def test_undo(self):
        self.tap()
        self.tap(False)
        self.assertEqual((self.there()["state"], self.there()["later"]), ("open", LATER))

    def test_readings_before_the_evening_end_it(self):
        self.tap()
        self.wait(15, 0)
        self.wear()
        self.assertEqual(self.wait(23, 0), [])

    def test_in_the_evening_it_is_put_off_until_tomorrow(self):
        self.wait(19, 10)
        self.assertEqual(self.there()["later"], TOMORROW)
        self.tap()
        self.assertEqual((self.there()["state"], self.there()["title"]), ("skipped", "We'll remind you tomorrow"))
        self.assertEqual([at for at, _ in self.wait(12, 0, days=1)], ["10 09:10"])
        self.assertEqual(self.there()["later"], LATER)

    def test_a_reminder_put_off_both_times(self):
        self.tap()
        self.wait(19, 10)
        self.tap()
        self.assertEqual(self.there()["title"], "We'll remind you tomorrow")
        self.assertEqual(self.wait(23, 50), [])

    def test_on_the_last_evening_it_closes(self):
        self.wait(9, 20, days=2)
        self.assertEqual(self.there()["later"], LATER)
        self.wait(19, 10)
        self.assertEqual(self.there()["later"], CLOSE)
        self.tap()
        self.assertEqual((self.there()["state"], self.there()["title"]), ("skipped", "Closed"))
        self.assertEqual(self.wait(23, 0, days=2), [])

    def test_a_morning_answer_that_arrives_in_the_evening_doesnt_put_off_tomorrow(self):
        morning = self.there()["id"]
        self.wait(19, 10)
        self.sync((morning, True))
        self.assertEqual(self.there()["state"], "open")

    def test_when_the_evening_is_quiet_it_is_tomorrow_from_the_start(self):
        self.quiet("18:00", "08:00")
        self.assertEqual(self.there()["later"], TOMORROW)
        self.tap()
        self.assertEqual(self.there()["title"], "We'll remind you tomorrow")
        self.assertEqual(self.wait(23, 50), [])


class EveningTests(Silent):
    def test_one_that_first_comes_in_the_evening_is_put_off_until_tomorrow_from_the_start(self):
        self.wait(7, 30, days=1)
        self.wear()
        self.assertEqual(self.wait(19, 30), [])
        there = self.there()
        self.assertEqual((there["step"], there["later"]), (1, TOMORROW))
        self.assertEqual([at for at, _ in self.wait(23, 0)], ["09 19:40", "09 20:00"])


class CaregiverTests(Silent):
    draft, check, add = Medicines.draft, Medicines.check, Medicines.add

    def setUp(self):
        super().setUp()
        self.list = f"{self.at}/medicines"

    def test_from_24_hours_a_line_at_the_top_of_the_owners_page(self):
        self.wait(20, 50, days=1)
        self.assertNotIn("isn’t sending readings", self.sade.get(self.at).text)
        self.wait(21, 10)
        self.assertIn("Mum’s watch isn’t sending readings The last one was yesterday at 9 pm.", self.sade.get(self.at).text)
        self.wait(12, 0, days=1)
        page = self.sade.get(self.at)
        self.assertIn("The last one was on Tuesday at 9 pm. Mum may not be wearing it, or it may need charging.", page.text)
        self.assertLess(page.html.index("isn’t sending readings"), page.html.index('class="rows"'))
        self.assertIn("Aunty’s watch isn’t sending readings", self.tayo.get(self.at).text)
        self.assertNotIn("isn’t sending readings", self.folake.get(self.at).text)
        self.wear()
        self.assertNotIn("isn’t sending readings", self.sade.get(self.at).text)

    def test_it_joins_a_summary_that_is_made_anyway(self):
        self.sade.post(f"{self.at}/features", module="medication", on="1")
        self.sade.post("/preferences", quiet_start="", quiet_end="", cadence="daily", zone="UTC")
        self.add()
        self.wait(7, 50, days=2)
        self.sync()
        self.wait(8, 10)
        self.assertRegex(self.sade.get("/").text, "Mum’s medicines .*Mum’s watch isn’t sending readings. The last one was on Tuesday at 9 pm.")

    def test_it_makes_no_summary_by_itself(self):
        self.wait(8, 10, days=3)
        self.assertNotIn("isn’t sending readings", self.sade.get("/").text)

    def test_nobody_else_is_messaged(self):
        self.wait(12, 0, days=3)
        with self.coach.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM notification WHERE recipient_id <> ?", (self.owner,)).fetchone(), (0,))
        self.assertEqual(self.s.web_push.sent, [])


if __name__ == "__main__":
    unittest.main()
