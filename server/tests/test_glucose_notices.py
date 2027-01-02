"""That caregivers can choose to be told about glucose (#327): the approved wireframes `gn-ask`, `gn-list`, `gn-high` and `gn-push`."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import sample
from tests.test_missed_doses import Missed
from tests.test_setup_pages import LINGO, Pages

SENSOR = "com.example.sensor"


def at(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


class Notices(Missed):
    """Folake has Glucose on; Sade wants to know, Tayo and Femi haven't chosen. It is Tuesday 8 December 2026, 15:00 there (UTC)."""

    def setUp(self):
        super().setUp()
        self.turn_glucose("1")
        self.choose(self.sade, glucose="1")

    def turn_glucose(self, on):
        self.sade.post(f"{self.at}/features", module="glucose", on=on)

    def choose(self, who, **wants):
        self.assertEqual(who.post(f"{self.at}/alerts", asked="glucose", **wants).status, 200)

    def quiet(self, who, start, end, **more):
        who.post("/preferences", voice="1", cadence="daily", quiet_start=start, quiet_end=end, zone="UTC", **more)

    def read(self, since, *values, every=5, source=LINGO):
        """Readings from `since` on, `every` so many minutes, arriving now."""
        self.upload([sample("blood_glucose", f"g{since}{n}{source}", since + timedelta(minutes=every * n), offset=0, source=source, mg_dl=v)
                     for n, v in enumerate(values)])

    def upload(self, samples):
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": samples})
        self.assertEqual(status, 200, body)

    def go_to(self, hour, minute=0, day=8):
        self.s.clock.now = at(hour, minute, day)

    def ok(self, who):
        """Taps OK on the first card."""
        page = who.get("/")
        return who.post("/read", id=page.find(r'action="/read"><input type="hidden" name="id" value="(\d+)"'))

    def cards(self, who="sade"):
        return self.told(who).count("glucose was")


class LowTests(Notices):
    def test_the_card_names_the_reading_when_it_was_taken_and_when_it_arrived(self):
        self.go_to(14, 35)
        self.read(at(11, 15), 72, 64, 66, 75)
        self.assertEqual(self.pushed(), ["sade"])
        page = self.sade.get("/")
        for said in ("Mum’s glucose was under 70", "It was 64 mg/dL at 11:20 am today.", "The reading arrived at 2:35 pm.", "See the glucose chart", "No alerts."):
            self.assertIn(said, page.text)
        self.assertNotIn("check", page.text)
        self.assertIn(f'href="{self.at}/glucose"', page.html)
        self.assertEqual(self.sade.get(f"{self.at}/glucose").status, 200)

    def test_only_who_chose_it_is_told(self):
        self.read(at(11), 64, 64)
        self.assertEqual([self.cards(who) for who in self.people], [1, 0, 0])

    def test_ok_takes_it_away_for_that_caregiver_only_and_for_good(self):
        self.choose(self.tayo, glucose="1")
        self.read(at(11), 64, 64)
        self.ok(self.sade)
        self.coach.tick()
        self.assertEqual([self.cards("sade"), self.cards("tayo")], [0, 1])
        self.pushed()
        self.assertEqual([who for _, who in self.pushes(9, days=1)], [])

    def test_someone_who_already_said_ok_gets_no_message(self):
        self.quiet(self.sade, "14:00", "16:00")
        self.read(at(11), 64, 64)
        self.ok(self.sade)
        self.assertEqual(self.pushes(17), [])

    def test_one_odd_reading_and_70_are_no_low(self):
        self.read(at(11), 64, 70, 70, 90)
        self.assertEqual(self.cards(), 0)

    def test_just_under_70_is_one_as_for_the_owner_and_reads_so(self):
        self.read(at(11), 80, 69.6, 69.9, 80)
        self.assertIn("It was 69.6 mg/dL at 11:05 am today.", self.told("sade"))

    def test_a_reading_sent_again_still_arrived_when_it_first_did(self):
        self.go_to(11, 30)
        self.read(at(11), 64, 66)
        self.go_to(14)
        self.read(at(11), 64, 66)
        self.assertIn("The reading arrived at 11:30 am.", self.told("sade"))
        # Also under a new id, as after the app that measures wrote it again.
        self.upload([sample("blood_glucose", "new", at(11), offset=0, source=LINGO, mg_dl=64)])
        self.assertIn("The reading arrived at 11:30 am.", self.told("sade"))
        # A corrected one is another reading.
        self.read(at(11), 60, 66)
        self.assertIn("It was 60 mg/dL at 11 am today. The reading arrived at 2 pm.", self.told("sade"))

    def test_one_that_goes_on_or_flickers_is_told_once_and_a_later_one_again(self):
        self.read(at(13), 64, 66, 72, 68, 67)
        self.assertEqual(self.pushed(), ["sade"])
        self.go_to(16)
        self.read(at(13, 30), 75, 61, 62, 71)
        self.assertEqual(self.pushed(), [])
        # Until OK, the card goes on with it.
        self.assertIn("It was 61 mg/dL at 1:35 pm today.", self.told("sade"))
        self.go_to(18)
        self.read(at(17), 66, 65)
        self.assertEqual((self.pushed(), self.cards()), (["sade"], 2))

    def test_an_older_one_isn_t_told(self):
        self.read(at(8, day=7), 64, 64)
        self.assertEqual(self.cards(), 0)

    def test_on_a_later_day_it_names_the_days(self):
        self.go_to(0, 30, 9)
        self.read(at(23, 20), 64, 66)
        self.assertIn("It was 64 mg/dL at 11:20 pm yesterday. The reading arrived at 12:30 am today.", self.told("sade"))

    def test_someone_in_another_time_zone_reads_whose_times_they_are(self):
        self.sade.post("/time", answer="other", zone="America/New_York", asked="1")
        self.sade.post("/time/pick", zone="America/New_York")
        self.read(at(11), 64, 64)
        self.assertIn("Days and times are where Mum is.", self.told("sade"))


class LyingOnTheSensorTests(Notices):
    """A fast drop at 2 am that is over within the hour."""

    def drop(self, *then):
        self.read(at(1, 55, 9), 95, 60, 58, 62, *(then or (90,)))

    def slept(self, start, end):
        self.upload([sample("sleep", f"s{start}", start, end, offset=0, stages=[])])

    def test_it_is_never_told_once_their_sleep_is_known(self):
        self.go_to(5, 0, 9)
        self.drop()
        self.assertEqual(self.cards(), 0)
        self.go_to(8, 0, 9)
        self.slept(at(23), at(7, 0, 9))
        self.assertEqual(self.pushes(20), [])
        self.assertEqual(self.cards(), 0)

    def test_nor_in_their_set_sleep_times(self):
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00"})
        self.go_to(5, 0, 9)
        self.drop()
        self.assertEqual(self.pushes(20), [])

    def test_without_a_sign_that_they_slept_it_is_told_at_noon(self):
        self.go_to(5, 0, 9)
        self.drop()
        self.assertEqual(self.pushes(13), [("12:00", ["sade"])])

    def test_one_that_lasts_over_an_hour_is_told_at_once(self):
        self.go_to(5, 0, 9)
        self.drop(*[60] * 12)
        self.assertEqual(self.pushed(), ["sade"])

    def test_a_slow_one_in_the_night_is_told_at_once(self):
        self.go_to(5, 0, 9)
        self.read(at(1, 0, 9), 85, 80, 76, 73, 71, 68, 66, 67, 72)
        self.assertEqual(self.pushed(), ["sade"])


class SleepArrivesLaterTests(Notices):
    """A fast, short low at 7:30 am. Sade's quiet hours are until 11:00."""
    slept = LyingOnTheSensorTests.slept

    def setUp(self):
        super().setUp()
        self.quiet(self.sade, "22:00", "11:00")
        self.go_to(8, 30, 9)

    def drop(self):
        self.read(at(7, 25, 9), 95, 60, 58, 62, 90)
        self.assertEqual(self.cards(), 1)
        self.go_to(10, 0, 9)

    def test_asleep_then_the_card_and_the_message_are_taken_back(self):
        self.drop()
        self.slept(at(23), at(9, 0, 9))
        self.assertEqual((self.cards(), self.pushes(13)), (0, []))

    def test_also_with_set_sleep_times_that_ended_before_it(self):
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "22:00", "wake": "07:00"})
        self.drop()
        self.slept(at(23), at(9, 0, 9))
        self.assertEqual((self.cards(), self.pushes(13)), (0, []))

    def test_already_up_then_both_stay(self):
        self.drop()
        self.slept(at(23), at(7, 0, 9))
        self.assertEqual((self.cards(), self.pushes(13)), (1, [("11:00", ["sade"])]))

    def test_a_real_one_soon_after_keeps_the_card(self):
        self.read(at(7, 25, 9), 95, 60, 58, 62, 90, 84, 79, 74, 71, 66, 65, 72)
        self.go_to(10, 0, 9)
        self.slept(at(23), at(7, 45, 9))
        self.assertEqual(self.cards(), 1)
        self.assertIn("It was 65 mg/dL at 8:15 am today.", self.told("sade"))

    def test_if_it_goes_on_after_all_it_is_told(self):
        self.drop()
        self.slept(at(23), at(9, 0, 9))
        self.assertEqual(self.cards(), 0)
        self.read(at(7, 45, 9), *[63] * 12)
        self.assertEqual((self.cards(), self.pushes(13)), (1, [("11:00", ["sade"])]))


class ReadingsGoneTests(Notices):
    """The phone deletes or corrects readings after the card was made. Sade's quiet hours are until 17:00; it is 15:00."""

    def setUp(self):
        super().setUp()
        self.quiet(self.sade, "14:00", "17:00")

    def delete(self, since, *which, source=LINGO):
        status, body = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": [], "deleted": [f"g{since}{n}{source}" for n in which]})
        self.assertEqual(status, 200, body)

    def taken_back(self):
        self.assertEqual((self.cards(), self.pushes(18)), (0, []))

    def kept(self, *said):
        for line in said:
            self.assertIn(line, self.told("sade"))
        self.assertEqual((self.cards(), self.pushes(18)), (1, [("17:00", ["sade"])]))

    def test_a_low_that_is_deleted(self):
        self.read(at(11), 64, 64)
        self.assertEqual(self.cards(), 1)
        self.delete(at(11), 0, 1)
        self.taken_back()

    def test_a_low_that_is_corrected(self):
        self.read(at(11), 64, 64)
        self.read(at(11), 90, 90)
        self.taken_back()

    def test_a_low_of_which_enough_is_left_names_what_is(self):
        self.read(at(11), 61, 64, 66)
        self.delete(at(11), 0)
        self.kept("It was 64 mg/dL at 11:05 am today.")

    def test_very_high_readings_that_are_deleted(self):
        self.read(at(11), 255, 262, source=SENSOR)
        self.assertEqual(self.cards(), 1)
        self.delete(at(11), 0, 1, source=SENSOR)
        self.taken_back()

    def test_very_high_readings_that_are_corrected(self):
        self.read(at(11), 255, 262, source=SENSOR)
        self.read(at(11), 155, 162, source=SENSOR)
        self.taken_back()

    def test_one_very_high_reading_left_is_not_more_than_once(self):
        self.read(at(11), 255, 262, source=SENSOR)
        self.read(at(11), 255, 162, source=SENSOR)
        self.taken_back()

    def test_enough_very_high_readings_left_name_the_latest_of_those(self):
        self.read(at(11), 255, 258, 262, source=SENSOR)
        self.delete(at(11), 2, source=SENSOR)
        self.kept("It was over 250 twice in the last day. The latest was 258 mg/dL at 11:05 am today.")

    def test_what_another_card_told_of_the_day_before_doesn_t_keep_one(self):
        self.read(at(11), 255, 258, source=SENSOR)
        self.ok(self.sade)
        self.go_to(12, 0, 9)
        self.read(at(11, 30, 9), 262, 263, source=SENSOR)
        self.assertEqual(self.cards(), 1)
        self.delete(at(11, 30, 9), 0, 1, source=SENSOR)
        self.assertEqual((self.cards(), self.pushes(18)), (0, []))

    def test_getting_old_takes_nothing_back(self):
        self.read(at(11), 64, 64, source=SENSOR)
        self.read(at(12), 255, 262, source=SENSOR)
        for day in (10, 14, 15, 16, 20):
            self.go_to(15, 0, day)
            self.coach.tick()
            self.assertEqual(self.cards(), 2, day)

    def test_nor_does_another_sensor_with_more_readings(self):
        self.read(at(11), 64, 64, source=SENSOR)
        self.read(at(8), *[100] * 20)
        self.assertEqual(self.cards(), 1)

    def test_an_older_one_is_taken_back_too(self):
        self.read(at(11), 64, 64)
        self.go_to(15, 0, 11)
        self.coach.tick()
        self.assertEqual(self.cards(), 1)
        self.delete(at(11), 0, 1)
        self.assertEqual(self.cards(), 0)


class VeryHighTests(Notices):
    def test_just_over_250_counts_as_for_the_owner_and_reads_so(self):
        self.read(at(14), 250.2, 250.2, 250.2, source=SENSOR)
        self.assertIn("It was over 250 3 times in the last day. The latest was 250.2 mg/dL at 2:10 pm today.", self.told("sade"))

    def test_told_after_the_second_reading_in_a_day_with_the_latest(self):
        self.read(at(9), 255, source=SENSOR)
        self.assertEqual(self.cards(), 0)
        self.go_to(14, 30)
        self.read(at(14, 10), 262, source=SENSOR)
        self.assertEqual(self.pushed(), ["sade"])
        text = self.told("sade")
        for said in ("Mum’s glucose was over 250 more than once", "It was over 250 twice in the last day.",
                     "The latest was 262 mg/dL at 2:10 pm today.", "That reading arrived at 2:30 pm."):
            self.assertIn(said, text)

    def test_one_card_for_the_day_that_goes_on_with_the_latest(self):
        self.read(at(14), 255, 262, source=SENSOR)
        self.pushed()
        self.go_to(20)
        self.read(at(19, 55), 271, source=SENSOR)
        self.assertEqual((self.pushed(), self.cards()), ([], 1))
        self.assertIn("It was over 250 3 times in the last day. The latest was 271 mg/dL at 7:55 pm today.", self.told("sade"))
        self.ok(self.sade)
        self.go_to(1, 0, 9)
        self.read(at(0, 30, 9), 280, source=SENSOR)
        self.assertEqual((self.pushed(), self.cards()), ([], 0))
        self.go_to(16, 0, 9)
        self.read(at(15, 30, 9), 281, source=SENSOR)
        self.assertEqual((self.pushed(), self.cards()), (["sade"], 1))

    def test_two_more_than_a_day_apart_or_at_250_are_none(self):
        self.read(at(11, day=7), 255, source=SENSOR)
        self.read(at(14), 251, 250, source=SENSOR)
        self.assertEqual(self.cards(), 0)

    def test_read_two_days_later_it_doesn_t_say_the_last_day(self):
        self.read(at(14), 255, 262, source=SENSOR)
        self.go_to(15, 0, 10)
        self.assertIn("It was over 250 twice within a day. The latest was 262 mg/dL at 2:05 pm on Tuesday.", self.told("sade"))


class QuietHoursTests(Notices):
    """Sade's are from 22:00 to 7:00. The reading comes at 2 am."""

    def setUp(self):
        super().setUp()
        self.go_to(2, 0, 9)
        self.ask(self.phone, "GET", "/today")

    def low(self, minutes_ago):
        # Slow, so it isn't from lying on the sensor.
        self.read(self.s.clock.now - timedelta(minutes=minutes_ago + 20), 76, 73, 68, 66, 64)

    def test_it_waits_for_them_to_end(self):
        self.quiet(self.sade, "22:00", "07:00")
        self.low(5)
        self.assertEqual(self.pushes(9), [("07:00", ["sade"])])

    def test_wake_me_lets_one_through_that_is_less_than_an_hour_old(self):
        self.quiet(self.sade, "22:00", "07:00", **{f"wake{self.circle}": "1"})
        self.low(55)
        self.assertEqual(self.pushed(), ["sade"])

    def test_but_an_older_one_waits_whatever_it_came_from(self):
        self.quiet(self.sade, "22:00", "07:00", **{f"wake{self.circle}": "1"})
        self.low(60)
        self.assertEqual(self.pushes(9), [("07:00", ["sade"])])

    def test_one_that_waits_comes_when_a_fresh_reading_shows_it_goes_on(self):
        self.quiet(self.sade, "22:00", "07:00", **{f"wake{self.circle}": "1"})
        self.low(70)
        self.assertEqual(self.pushed(), [])
        self.read(at(0, 55, 9), *[67] * 13)
        self.assertEqual((self.pushed(), self.cards()), (["sade"], 1))


class OffTests(Notices):
    def test_turning_it_off_takes_the_card_and_the_message_away(self):
        self.read(at(11), 64, 64)
        self.choose(self.sade)
        self.assertEqual((self.cards(), self.pushed()), (0, []))
        # What they were told of isn't told again.
        self.choose(self.sade, glucose="1")
        self.assertEqual((self.cards(), self.pushed()), (0, []))

    def test_with_glucose_off_there_is_none(self):
        self.read(at(11), 64, 64)
        self.turn_glucose("0")
        self.assertEqual(self.pushed(), [])
        self.coach.tick()
        self.assertEqual(self.cards(), 0)

    def test_it_goes_with_their_access_and_when_coach_is_turned_off(self):
        self.choose(self.tayo, glucose="1")
        self.read(at(11), 64, 64)
        self.coach.access.end(self.circle, self.sade_id, self.owner)
        self.assertNotIn("glucose", self.told("sade"))
        self.coach.circle(self.circle).turning_off.turn_off()
        self.assertNotIn("glucose", self.told("tayo"))

    def test_the_owner_s_app_and_the_list_of_alerts_know_nothing_of_it(self):
        self.choose(self.femi, glucose="1")
        self.read(at(11), 64, 64)
        self.assertEqual(self.s.call("GET", "/alerts", token=self.femi_phone)[1]["alerts"], [])


class ChoiceTests(Pages):
    def page(self):
        return self.sade.get(f"{self.at}/alerts")

    def test_offered_only_while_glucose_is_on_and_off_until_they_tick_it(self):
        self.confirm(self.say("high_blood_pressure"), "blood_pressure")
        self.assertNotIn("lucose", self.page().text)
        self.sade.post(f"{self.at}/features", module="glucose", on="1")
        page = self.page()
        self.assertEqual(self.offered(page) - self.ticked(page), {"glucose"})
        for said in ("Low or very high glucose Under 70, or over 250 more than once in a day",
                     "About glucose Readings can come hours late. Don’t rely on this to catch a low.",
                     "In your quiet hours Alerts wait until your quiet hours end, unless you chose “wake me” for Mum.",
                     "Don’t wait with very high blood pressure Tell me straight away, also in my quiet hours",
                     "With “wake me”, glucose comes straight away only if the reading is less than an hour old."):
            self.assertIn(said, page.text)
        self.assertEqual(page.find(r'name="asked" value="([^"]*)"'), "pressure glucose")
        self.sade.post(f"{self.at}/alerts", asked="pressure glucose", glucose="1", high_pressure_wakes="1")
        self.assertEqual(self.ticked(self.page()), {"glucose", "high_pressure_wakes"})

    def test_a_page_from_before_glucose_was_on_leaves_the_choice(self):
        self.sade.post(f"{self.at}/alerts", asked="glucose", glucose="1")
        self.sade.post(f"{self.at}/alerts", asked="pressure")
        self.assertTrue(self.coach.store.caregiver(self.circle, self.sade_id).glucose)


if __name__ == "__main__":
    unittest.main()
