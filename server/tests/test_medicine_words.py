"""What is said about medicines and their reminders (#375), without a page, a server or a database."""
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone

from coach import medicine_words as words
from coach.medication import Medicine, NewTimes
from coach.medicines import LOCK_SCREEN, SOUND, SPOKEN_ALARM, Schedule
from coach.reader import Reader

OWNER, CAREGIVER = Reader("Folake", is_owner=True), Reader("Mum", is_owner=False)
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)  # a Tuesday
TODAY, TOMORROW, FRIDAY = date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 11)
PILL = Medicine(1, "Amlodipine", "5 mg", "", 1, "tablet", Schedule(("20:00",)), is_confirmed=True, dont_skip=False, is_paused=False, left=None,
                days_left=None, counted_at=None, refill_days=7, refill_told=None, planned_until=None, planned_local=None, needs_count=False,
                quiet_sound=None)
COUNTED = replace(PILL, left=10, days_left=10.2)
SYRUP = replace(PILL, name="Syrup", strength="", unit="", amount=2)


class ListWords(unittest.TestCase):
    def test_whose_they_are_depends_on_who_reads_it(self):
        self.assertEqual([words.whose(r) for r in (OWNER, CAREGIVER)], ["My medicines", "Mum’s medicines"])

    def test_one_is_when_how_many_and_how_long_it_lasts(self):
        self.assertEqual(words.in_list(COUNTED), "Every day at 8 pm · 1 tablet · About 10 days left")
        self.assertEqual(words.in_list(PILL), "Every day at 8 pm · 1 tablet · Add how many there are to get refill warnings")
        self.assertEqual(words.in_list(replace(COUNTED, is_paused=True)), "Every day at 8 pm · 1 tablet · Paused")
        self.assertEqual(words.left(replace(COUNTED, needs_count=True)), "Count what’s left: coach was off for a while")
        self.assertEqual(words.left(replace(COUNTED, days_left=0.5)), "Less than a day left")

    def test_the_last_week(self):
        self.assertEqual(words.last_week(5, 7), "The last 7 days: 5 of 7 taken")


class CheckingWords(unittest.TestCase):
    def test_a_line_says_when_it_isnt_filled_in(self):
        self.assertEqual(words.line("Strength", "5 mg"), "Strength: 5 mg")
        self.assertEqual(words.line("When", ""), "When: not filled in")

    def test_how_many_lines_are_left(self):
        self.assertEqual([words.lines_to_check(n) for n in (1, 2)], ["1 line left to check.", "2 lines left to check."])

    def test_times_in_quiet_hours(self):
        self.assertEqual(words.in_quiet_hours(OWNER, ["07:00", "22:30"]), "7 am and 10:30 pm is in your quiet hours.")
        self.assertEqual(words.in_quiet_hours(CAREGIVER, ["22:30"]), "10:30 pm is in Mum’s quiet hours.")
        self.assertEqual(words.make_sound(["22:30"]), "Make a sound at 10:30 pm")


class OneMedicineWords(unittest.TestCase):
    def test_what_is_taken_and_when_it_runs_out(self):
        self.assertEqual(words.about(PILL), "1 tablet. Every day at 8 pm.")
        self.assertEqual(words.runs_out(COUNTED, NOW), "10 tablets left, if none were missed. Runs out around Friday 18 December.")
        self.assertEqual(words.runs_out(replace(COUNTED, is_paused=True), NOW),
                         "10 tablets left, if none were missed. The count has stopped while it’s paused.")

    def test_new_times_that_havent_started(self):
        self.assertEqual(words.starts(PILL, NOW), "")
        later = replace(PILL, schedule=Schedule(("08:00",), starts=(("08:00", "2026-12-11"),)))
        self.assertEqual(words.starts(later, NOW), "These times start on Friday 11 December.")
        still = replace(PILL, schedule=Schedule(("08:00",), starts=(("08:00", "2026-12-09"),), ends=(("20:00", "2026-12-08"),)))
        self.assertEqual(words.starts(still, NOW), "Today it’s still at 8 pm. These times start tomorrow.")

    def test_the_switches_say_what_they_do_now(self):
        marked = replace(PILL, dont_skip=True)
        self.assertEqual(words.dont_skip(OWNER, marked), "On: the people you share with are told after 1 isn’t answered")
        self.assertEqual(words.dont_skip(CAREGIVER, marked), "On: you’re told after 1 isn’t answered")
        self.assertEqual(words.dont_skip(CAREGIVER, PILL), "Off: you’re told after 2 reminders in a row aren’t answered")
        self.assertEqual(words.sound_in_quiet_hours(PILL, ["22:00"]), "No: at 10 pm it’s only shown on the screen")
        self.assertEqual(words.sound_in_quiet_hours(replace(PILL, quiet_sound=True), ["22:00"]), "Yes, at 10 pm")
        self.assertEqual([words.paused(m) for m in (PILL, replace(PILL, is_paused=True))], ["No", "Yes: no reminders, and the count has stopped"])
        self.assertEqual([words.first_warning(replace(PILL, refill_days=n)) for n in (1, 7)], ["1 day", "7 days"])


class NewTimesWords(unittest.TestCase):
    def start(self, first, had=0, all_taken=False, stays=()):
        return words.new_times_start(first, ["08:00", "20:00"], TODAY, list(stays), had, all_taken)

    def test_what_happens_today(self):
        self.assertEqual(self.start(TODAY), "The new times start today, at 8 am and 8 pm.")
        self.assertEqual(self.start(TODAY, had=1), "The new times start today, at 8 am and 8 pm.")
        self.assertEqual(self.start(TOMORROW, stays=["21:00"]), "Today’s dose stays at 9 pm. The new times start tomorrow, at 8 am and 8 pm.")

    def test_what_today_had_already(self):
        so = "so the new times start tomorrow, at 8 am and 8 pm."
        self.assertEqual(self.start(TOMORROW, had=1), f"Today’s dose has been, {so}")
        self.assertEqual(self.start(TOMORROW, had=2), f"Today’s doses have been, {so}")
        self.assertEqual(self.start(TOMORROW, had=1, all_taken=True), f"Today’s dose was taken, {so}")
        self.assertEqual(self.start(TOMORROW, had=2, all_taken=True), f"Today’s doses were taken, {so}")

    def test_the_first_day_to_choose(self):
        self.assertEqual([words.first_day(f"{d}", TODAY) for d in (TODAY, TOMORROW, FRIDAY)], ["Today", "Tomorrow", "Friday 11 December"])

    def test_how_long_it_lasts_is_said_only_if_that_changes(self):
        new = NewTimes(Schedule(("08:00", "20:00")), (), None, "", 5.1)
        self.assertEqual(words.will_last(COUNTED, new), "What’s left will last about 5 days, not about 10 days.")
        self.assertEqual(words.will_last(COUNTED, replace(new, days_left=10.9)), "")
        self.assertEqual(words.will_last(PILL, replace(new, days_left=None)), "")
        self.assertEqual(words.will_last(replace(COUNTED, needs_count=True), new), "")


class CountingWords(unittest.TestCase):
    def test_what_to_count_depends_on_its_unit(self):
        self.assertEqual([words.how_many_left(m) for m in (PILL, SYRUP)], ["How many tablets are left?", "How much medicine is left?"])
        self.assertEqual([words.how_many_bought(m) for m in (PILL, SYRUP)], ["How many tablets did you buy?", "How much medicine did you buy?"])
        self.assertEqual([words.left_of(m) for m in (PILL, SYRUP)], ["Amlodipine 5 mg, tablets left", "Syrup, how much is left"])

    def test_what_counting_and_buying_do_depends_on_an_earlier_count(self):
        self.assertEqual(words.counting(COUNTED), "Count everything there is. This replaces the old count.")
        self.assertEqual(words.counting(PILL), "Count everything there is, and you’ll be warned 7 days before it runs out.")
        self.assertEqual(words.buying(COUNTED), "Only the new ones. They’re added to what was left.")
        self.assertEqual(words.buying(PILL), "Nobody has counted what was there before, so count everything afterwards.")

    def test_after_coach_was_off(self):
        self.assertEqual([words.count_again(r) for r in (OWNER, CAREGIVER)], ["How many do you have left?", "How many are left?"])
        self.assertIn("what you took while", words.why_count_again(OWNER))
        self.assertIn("what Mum took while", words.why_count_again(CAREGIVER))

    def test_running_out(self):
        low = replace(PILL, left=3, days_left=3.2)
        self.assertEqual(words.runs_out_to_do(low), "Amlodipine runs out in about 3 days")
        self.assertEqual(words.runs_out_told(CAREGIVER, low), "Mum’s Amlodipine 5 mg runs out in about 3 days.")
        self.assertEqual(words.runs_out_told(Reader("mama", is_owner=False), replace(low, left=0)), "mama’s Amlodipine 5 mg may have run out.")


class ReminderWords(unittest.TestCase):
    def test_who_reads_it(self):
        self.assertEqual([words.whose_reminders(r) for r in (OWNER, CAREGIVER)], ["My reminders", "Mum’s reminders"])
        self.assertEqual([words.how_they_reach(r) for r in (OWNER, CAREGIVER)], ["How they reach you", "How they reach Mum"])
        self.assertEqual([words.how_far(r)[-1] for r in (OWNER, CAREGIVER)], [(SPOKEN_ALARM, "Also speak out loud", "If you haven’t answered"),
                                                                              (SPOKEN_ALARM, "Also speak out loud", "If nobody has answered")])
        self.assertEqual([words.when_sound(r) for r in (OWNER, CAREGIVER)],
                         ["When should my phone make a sound?", "When should Mum’s phone make a sound?"])
        self.assertEqual([words.looks_rarely(r) for r in (OWNER, CAREGIVER)],
                         ["If you don’t look at the phone often, choose “Straight away”.", "If Mum doesn’t look at the phone often, choose “Straight away”."])
        self.assertEqual(words.text_only(OWNER), "You chose text only, so nothing speaks. You can change that under “Text or voice”.")
        self.assertEqual(words.text_only(CAREGIVER), "Mum chose text only, so nothing speaks.")

    def test_when_one_counts_as_not_answered(self):
        self.assertEqual([words.when_not_answered(h) for h in (LOCK_SCREEN, SOUND, SPOKEN_ALARM)],
                         [f"How long after {since} does it count as not answered?" for since in ("it’s due", "the sound", "it last speaks")])
        self.assertEqual(words.not_answered_after(70), "Now that is 70 minutes after it’s due.")
        self.assertEqual([words.wait(n) for n in (0, 20)], ["Straight away", "20 minutes"])

    def test_one_due_in_quiet_hours(self):
        self.assertEqual(words.sound_then(PILL, ["22:00"]), "Amlodipine 5 mg, 10 pm: no sound, only shown")
        self.assertEqual(words.sound_then(replace(PILL, quiet_sound=True), ["22:00"]), "Amlodipine 5 mg, 10 pm: makes a sound")


class Reasons(unittest.TestCase):
    def test_a_limit_is_named_in_the_reason(self):
        self.assertEqual(words.too_many(40), "There can be at most 40 medicines.")
        self.assertEqual(words.wrong_amount(1000), "How many must be more than 0, at most 1000.")
        self.assertEqual(words.wrong_times(6), "Give at most 6 times, such as 08:00.")
        self.assertEqual(words.wrong_days(60), "Give a number of days from 1 to 60.")

    def test_a_name_is_as_it_was_typed(self):
        """Escaping it is for whoever puts it in HTML."""
        self.assertEqual(words.removing(replace(SYRUP, name="a <b> & c")), "Take a <b> & c off the list?")


if __name__ == "__main__":
    unittest.main()
