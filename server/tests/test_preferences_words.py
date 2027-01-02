"""What is said about a person's own preferences (#377), without a page, a server or a database."""
import unittest
from datetime import datetime, timezone

from coach import preferences_words as words
from coach.reader import Reader
from coach.schema import CADENCES

OWNER, CAREGIVER = Reader("Folake", is_owner=True), Reader("Mum", is_owner=False)
LAGOS, PARIS, NEW_YORK, TOKYO = "Africa/Lagos", "Europe/Paris", "America/New_York", "Asia/Tokyo"
WINTER, SUMMER = (datetime(2027, month, 5, 17, 10, tzinfo=timezone.utc) for month in (1, 7))


class QuietHours(unittest.TestCase):
    def test_what_they_do_depends_on_whose_data_someone_sees(self):
        caregiver, owner = "In your time, not theirs. Alerts wait until they end, unless you marked one “wake me”.", "The times are where you are now."
        empty, medicines = " Leave both empty for no quiet hours.", " A medicine due in them makes a sound only if whoever added it said it may"
        self.assertEqual(words.quiet_hours(is_caregiver=True, is_owner=False), caregiver + empty)
        self.assertTrue(words.quiet_hours(is_caregiver=False, is_owner=True).startswith(owner + empty + medicines))
        both = words.quiet_hours(is_caregiver=True, is_owner=True)
        self.assertTrue(both.startswith(caregiver + empty + medicines))
        self.assertTrue(both.endswith(" Your other reminders don’t follow them: they come as before."))

    def test_each_medicine_due_in_them_says_whether_it_makes_a_sound(self):
        self.assertEqual(words.due_in_them("Amlodipine 10 mg", ["22:00"], True), "Amlodipine 10 mg, 10 pm: makes a sound")
        self.assertEqual(words.due_in_them("Amlodipine 10 mg", ["06:30", "22:00"], False), "Amlodipine 10 mg, 6:30 am and 10 pm: no sound, only shown")

    def test_whose_quiet_hours_a_medicine_is_due_in(self):
        self.assertEqual(words.is_in_them(OWNER, ["22:00"]), "10 pm is in your quiet hours.")
        self.assertEqual(words.is_in_them(CAREGIVER, ["22:00"]), "10 pm is in Mum’s quiet hours.")

    def test_the_choice_for_one_medicine_and_what_was_chosen(self):
        self.assertEqual(words.make_a_sound(["22:00"]), "Make a sound at 10 pm")
        self.assertEqual(words.makes_a_sound(["22:00"], True), "Yes, at 10 pm")
        self.assertEqual(words.makes_a_sound(["22:00"], False), "No: at 10 pm it’s only shown on the screen")


class Messages(unittest.TestCase):
    def test_text_only_is_said_to_the_owner_and_about_them(self):
        self.assertEqual(words.chose_text_only(OWNER), "You chose text only, so nothing speaks. You can change that under “Text or voice”.")
        self.assertEqual(words.chose_text_only(CAREGIVER), "Mum chose text only, so nothing speaks.")

    def test_every_cadence_of_a_summary_has_words(self):
        self.assertEqual(list(words.SUMMARY), list(CADENCES))

    def test_a_reason_is_a_whole_sentence(self):
        for reason in (words.CANT_BE_RIGHT, words.BOTH_TIMES, words.NO_CITY, words.CITY_NOT_FOUND):
            self.assertTrue(reason.endswith("."), reason)


class OwnTime(unittest.TestCase):
    def test_their_own(self):
        self.assertEqual(words.time_of(LAGOS), "Lagos time")
        self.assertEqual(words.time_now(LAGOS, WINTER), "It’s 6:10 pm now.")
        self.assertEqual(words.is_it(LAGOS, WINTER), "Is it 6:10 pm where you are?")

    def test_what_they_are_asked_on(self):
        self.assertEqual(words.device_is_on(LAGOS, is_phone=True), "Your phone is on Lagos time. Your quiet hours go by it.")
        self.assertEqual(words.device_is_on(LAGOS, is_phone=False), "This browser is on Lagos time. Your quiet hours go by it.")

    def test_who_will_see_it(self):
        rest = " what time it is for you, so they can pick a good moment to call. They don’t see where you are."
        self.assertEqual(words.who_will_see_time(["Mum"]), f"Mum sees{rest}")
        self.assertEqual(words.who_will_see_time(["Mum", "Dad"]), f"Mum and Dad see{rest}")

    def test_someone_who_may_have_moved(self):
        self.assertEqual(words.have_moved(PARIS), "Are you on Paris time now?")
        self.assertEqual(words.both_times(PARIS, NEW_YORK, WINTER), "It’s 6:10 pm there, and 12:10 pm in New York.")
        self.assertEqual(words.both_times(TOKYO, NEW_YORK, WINTER), "It’s 2:10 am there tomorrow, and 12:10 pm in New York.")
        self.assertEqual(words.quiet_hours_go_by(NEW_YORK), "Your quiet hours go by New York time.")
        self.assertEqual((words.use_time(PARIS), words.keep_time(NEW_YORK)), ("Yes, use Paris time", "No, keep New York time"))

    def test_two_cities_with_the_same_time_for_half_the_year(self):
        self.assertEqual(words.both_times(PARIS, LAGOS, WINTER), "It’s 6:10 pm in both now, but not all year.")
        self.assertEqual(words.both_times(PARIS, LAGOS, SUMMER), "It’s 7:10 pm there, and 6:10 pm in Lagos.")

    def test_a_city_to_choose_says_its_time_and_who_else_goes_by_it(self):
        self.assertRegex(words.zone_said(LAGOS, LAGOS, WINTER), "^It’s 6:10 pm there")
        self.assertRegex(words.zone_said(TOKYO, LAGOS, WINTER), "^It’s 2:10 am there tomorrow")
        zone, also = next(iter(words.local_time.ALSO.items()))
        self.assertIn(f". Also {also[0]}", words.zone_said(zone, LAGOS, WINTER))

    def test_an_owner_reads_what_time_it_is_for_a_caregiver(self):
        self.assertEqual(words.time_for("Sade", TOKYO, LAGOS, WINTER), "It’s 2:10 am tomorrow for Sade now")


class WhichAlerts(unittest.TestCase):
    def test_each_says_who_it_is_about_and_when_it_comes(self):
        self.assertEqual(words.alert_choices("Mum"), {
            "high_pressure": ("A very high blood pressure reading", "Above 180, or above 120 for the lower number"),
            "not_up": ("Mum isn’t up yet", "When it’s much later than usual"),
            "phone_offline": ("Mum’s phone is offline", "After 24 hours"),
            "phone_back": ("Mum’s phone is back online", "After 24 hours or more offline"),
            "glucose": ("Low or very high glucose", "Under 70, or over 250 more than once in a day")})

    def test_the_lines_about_one_owner(self):
        self.assertEqual(words.wake_me("Mum"), "Wake me for alerts about Mum")
        self.assertEqual(words.alerts_about("Mum"), "Alerts about Mum")
        self.assertEqual(words.what_we_tell("Mum"), "What we tell you about Mum")
        self.assertEqual(words.chosen_for("Mum"), "For Mum. You can change this later in “My preferences”.")
        self.assertEqual(words.missed_medicines("Mum"), "Alerts about missed medicines are always on, but can’t reach you while Mum’s phone is offline.")
        self.assertEqual(words.alerts_wait("Mum"), "Alerts wait until your quiet hours end, unless you chose “wake me” for Mum.")

    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(words.wake_me("Ma & <Co>"), "Wake me for alerts about Ma & <Co>")


if __name__ == "__main__":
    unittest.main()
