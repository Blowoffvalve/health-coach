"""What is said about blood pressure (#376), without a page, a server or a database."""
import unittest
from datetime import date, datetime, timedelta, timezone

from coach import blood_pressure_words as words
from coach.blood_pressure import GUIDELINE, VERY_HIGH, AboveTarget, Day, Reading, Target, problem_with
from coach.changes import from_app
from coach.measuring import Watch
from coach.reader import Reader

OWNER, CAREGIVER = Reader("Folake", is_owner=True), Reader("Mum", is_owner=False)
BOTH = OWNER, CAREGIVER
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)  # a Tuesday
TODAY = NOW.date()
READING, TARGET = Reading(NOW, 138, 84), Target(130, 80)
DAYS = [Day(date(2026, 12, 6), 138.4, 84), Day(date(2026, 12, 7)), Day(TODAY, 129, 77.6)]


class ChartWords(unittest.TestCase):
    def test_whose_it_is_depends_on_who_reads_it(self):
        self.assertEqual([words.whose(r) for r in BOTH], ["My blood pressure", "Mum’s blood pressure"])

    def test_the_heading_compares_the_days_with_the_target(self):
        self.assertEqual([words.days_above(AboveTarget(*a)) for a in ((5, 6), (1, 1), (0, 6), (0, 1))],
                         ["Above the target on 5 of 6 days", "Above the target on 1 of 1 day", "Not above the target on any of 6 days",
                          "Not above the target on any of 1 day"])

    def test_what_is_drawn(self):
        drawn = ("The last 7 days, each day’s average. Circles: systolic, the upper number. Squares: diastolic, the lower number. ")
        self.assertEqual(words.chart_shows(7, TARGET), drawn + "Dashed lines: the target, 130/80.")
        self.assertEqual(words.chart_shows(7, None), drawn + "Nobody has set a target yet.")
        self.assertEqual(words.none_lately(7), "No readings in the last 7 days.")

    def test_a_screen_reader_hears_the_days_in_whole_numbers(self):
        self.assertEqual(words.chart_said(DAYS), "Sunday 138 over 84, Tuesday 129 over 78")
        self.assertEqual(words.small_chart_said(DAYS, TARGET), "The target is 130/80. Sunday 138 over 84; Monday no reading; Tuesday 129 over 78")
        self.assertEqual(words.small_chart_said(DAYS[:1], None), "Sunday 138 over 84")

    def test_the_guideline_leaves_it_to_the_doctor(self):
        self.assertEqual([words.guideline(r, GUIDELINE) for r in BOTH],
                         ["Below 130/80 for most adults with high blood pressure. Ask your doctor what’s right for you.",
                          "Below 130/80 for most adults with high blood pressure. Ask Mum’s doctor what’s right for them."])

    def test_only_who_may_change_things_reads_that_they_can(self):
        self.assertEqual([words.readings_has(may) for may in (True, False)], ["See them all, type one in, or set reminders", "See them all"])


class OverviewWords(unittest.TestCase):
    def test_the_newest_reading_without_a_chart(self):
        self.assertEqual([words.latest(READING, "29 November, 3 pm", t) for t in (None, TARGET, Target(140, 90))],
                         ["138/84. 29 November, 3 pm.", "138/84. 29 November, 3 pm. Above the target", "138/84. 29 November, 3 pm. Not above the target"])

    def test_the_day_of_the_newest_over_the_small_chart(self):
        self.assertEqual(words.small_chart_shows(TODAY, TODAY, TARGET), "Today. Dashed line: the target, 130/80")
        self.assertEqual(words.small_chart_shows(date(2026, 12, 6), TODAY, None), "On Sunday")

    def test_why_it_is_worth_mentioning(self):
        self.assertEqual(words.worth_mentioning(AboveTarget(5, 7), 7), "Blood pressure was above the target on 5 of the last 7 days.")
        self.assertEqual(words.worth_mentioning(AboveTarget(3, 4), 7),
                         "In the last 7 days, blood pressure was above the target on 3 of the 4 days it was measured.")


class ReadingWords(unittest.TestCase):
    def test_how_each_was_taken(self):
        self.assertEqual([words.typed_in_by(None), words.typed_in_by("Sade")], ["Typed in by you", "Typed in by Sade"])
        self.assertEqual([words.said_by(r) for r in BOTH], ["You said it", "Mum said it"])
        self.assertEqual([from_app(a) for a in ("com.sec.android.app.shealth", "com.example")], ["From Samsung Health", "From another app"])

    def test_one_in_the_list_and_by_itself(self):
        self.assertEqual(words.in_list("Today, 3 pm", "Typed in by you"), "Today, 3 pm. Typed in by you")
        self.assertEqual(words.one(READING, "Today, 3 pm", "Typed in by you"), "138/84. Today, 3 pm. Typed in by you.")

    def test_checking_one_names_both_numbers_and_whose_time_it_is(self):
        self.assertEqual([words.upper(138), words.lower(84)], ["Systolic (the upper number): 138", "Diastolic (the lower number): 84"])
        self.assertEqual(words.whose_time(CAREGIVER), "This is the time where Mum is")
        self.assertEqual(words.heard(135, 82), "I heard 135 over 82. Is that right?")

    def test_why_one_is_refused(self):
        self.assertEqual([problem_with(*n) for n in ((None, 84), (84, 138), (999, 84), (138, 84))],
                         ["Type both numbers, in digits only.", "The upper number has to be larger than the lower one.",
                          "One of these can’t be a blood pressure. Check them on the cuff’s screen.", None])

    def test_a_name_is_as_it_was_typed(self):
        """Also in lower case at the start of a sentence. Escaping it is for whoever puts it in HTML."""
        name = Reader("ma & <Co>", is_owner=False)
        self.assertEqual(words.said_by(name), "ma & <Co> said it")
        self.assertEqual(words.whose(name), "ma & <Co>’s blood pressure")
        self.assertEqual(words.any_of_this(name), "Is any of this happening to ma & <Co> now?")


class TargetWords(unittest.TestCase):
    def test_whose_target_and_whose_doctor(self):
        self.assertEqual([words.which_target(r) for r in BOTH], ["What should your target be?", "What should Mum’s target be?"])
        self.assertEqual([words.doctors_target(r) for r in BOTH], ["If your doctor gave a different target, use that one.",
                                                                   "If Mum’s doctor gave a different target, use that one."])

    def test_what_it_does(self):
        self.assertIn("measured on at least 3 days in a week", words.what_target_does(3))

    def test_why_one_is_refused(self):
        self.assertEqual(words.wrong_upper_target(90, 180), "The upper number must be from 90 to 180.")
        self.assertEqual(words.wrong_lower_target(50, 110), "The lower number must be from 50 to 110.")


class VeryHighWords(unittest.TestCase):
    def test_what_to_do(self):
        self.assertEqual(words.very_high(Reading(NOW, 186, 112)), "186/112 is a very high reading")
        self.assertEqual([words.any_of_this(r) for r in BOTH], ["Is any of this happening to you now?", "Is any of this happening to Mum now?"])
        self.assertEqual([words.measure_again(r) for r in BOTH],
                         [f"Sit still for at least a minute, then measure again. If it’s still this high, call {whose} doctor as soon as you can."
                          for whose in ("your", "Mum’s")])

    def test_who_else_knows(self):
        self.assertEqual([words.alerted(OWNER, told) for told in ([], ["Sade"], ["Sade", "Tayo"])],
                         ["Nobody else has been alerted.", "Sade has been alerted.", "Sade and Tayo have been alerted."])
        self.assertEqual([words.alerted(CAREGIVER, told) for told in ([], ["Tayo"])],
                         ["Nobody else has been alerted.", "The others who see Mum’s data and chose this alert have been told."])

    def test_from_where_on_caregivers_are_alerted(self):
        self.assertEqual(words.very_high_is(VERY_HIGH), "Above 180, or above 120 for the lower number")


class ReminderWords(unittest.TestCase):
    def test_who_is_reminded(self):
        self.assertEqual([words.remind(r) for r in BOTH], ["Remind me to measure blood pressure", "Remind Mum to measure blood pressure"])

    def test_the_reminder_says_how_to_measure(self):
        self.assertIn("use your watch. This goes away when the reading arrives.", words.how_to_measure(has_watch=True))
        self.assertEqual(words.how_to_measure(has_watch=False), "Sit still for 5 minutes, then use your cuff.")

    def test_when_it_comes_next(self):
        later = [NOW + timedelta(hours=h) for h in (4, 18, 66)]
        self.assertEqual([words.next_time(at, NOW) for at in later], ["Next: today, 7 pm", "Next: tomorrow, 9 am", "Next: Friday, 9 am"])
        self.assertEqual([words.put_off_to(at.date(), TODAY) for at in later[1:]], ["We'll remind you tomorrow", "We'll remind you on Friday"])
        self.assertEqual(words.comes_at(later[1]), "At 9 am")

    def test_why_two_times_are_refused(self):
        self.assertEqual(words.too_close(2), "Leave at least 2 hours between the two times.")


class CuffWords(unittest.TestCase):
    """The watch was set up on 12 November, so it measures until 10 December."""
    SAID, GUESSED = Watch(date(2026, 11, 12), True), Watch(date(2026, 11, 12), False)
    DUE, AFTER = date(2026, 12, 10), date(2026, 12, 11)

    def test_until_when_and_that_it_is_over(self):
        self.assertEqual([words.needs_cuff(r, self.SAID, self.DUE) for r in BOTH],
                         ["Your watch needs the cuff by 10 December", "Mum’s watch needs the cuff by 10 December"])
        self.assertEqual(words.needs_cuff(CAREGIVER, self.SAID, self.AFTER), "Mum’s watch needs the cuff again")
        self.assertEqual(words.next_by(self.SAID), "Next by 10 December")
        self.assertEqual(words.set_up_until(OWNER, self.SAID), "Your watch is set up until 10 December")
        self.assertEqual(words.reminded_before(3), "We’ll remind you 3 days before.")

    def test_why_and_when_it_was_last_done(self):
        self.assertEqual(words.why_cuff(self.SAID, self.DUE), "After that the watch stops measuring blood pressure. It was last done on 12 November.")
        self.assertEqual(words.why_cuff(self.GUESSED, self.AFTER), "The watch may have stopped measuring blood pressure. Nobody has said when it was"
                                                                   " last done, so it may be needed sooner.")

    def test_the_reminder_says_it_shorter(self):
        self.assertEqual([words.why_cuff_reminder(*w) for w in ((self.SAID, self.DUE), (self.GUESSED, self.DUE), (self.SAID, self.AFTER))],
                         ["By 10 December, or it stops measuring blood pressure.", "It stops measuring blood pressure by 10 December at the latest.",
                          "It may have stopped measuring blood pressure."])

    def test_whose_wrist_and_who_brings_a_cuff(self):
        self.assertEqual([words.cuff_steps(r)[0] for r in BOTH], ["Put the cuff on the upper arm, and the watch on your wrist.",
                                                                  "Put the cuff on the upper arm, and the watch on Mum’s wrist."])
        self.assertEqual(words.bring_cuff(CAREGIVER), "If Mum doesn’t have a cuff, someone needs to bring one.")


if __name__ == "__main__":
    unittest.main()
