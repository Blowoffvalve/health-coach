"""The rules for medicines: when doses are due, when one is missed, who hears, and when it runs out (#56)."""
import unittest
from datetime import datetime, timedelta, timezone
from itertools import combinations, product
from zoneinfo import ZoneInfo

from coach.medicines import (LOCK_SCREEN, SOUND, SPOKEN_ALARM, Dose, Ladder, Schedule, changed, dose_key, fixed_sentence, how_many, is_missed, lasts, notice_due,
                             plain_reminder_due, spoken_amount, to_alert, usable)

LAGOS = ZoneInfo("Africa/Lagos")
NOON = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)  # a Tuesday


def dose(days_ago=0, medicine=1, answer=None, missed=True, alert=None, now=NOON, hours=4):
    """Due `hours` before `now` on that day; missed 70 minutes later unless it was answered."""
    due = now - timedelta(days=days_ago, hours=hours)
    return Dose(medicine, f"{due:%Y-%m-%dT%H:%M}", due, 3, due, answer, alert,
                missed_at=due + timedelta(minutes=70) if missed and not answer else None)


class ChangedTests(unittest.TestCase):
    """What a change of times does (#150). It is Tuesday, 1 pm in Lagos."""

    def after(self, old, new, had=0, days="1234567", open_until=None, tomorrow=0, first_day=None, weekdays="1234567", until=2):
        now = NOON.astimezone(LAGOS)
        old = old if isinstance(old, Schedule) else Schedule(old, weekdays)
        s = changed(old, new, days, now, {"2026-12-08": had, "2026-12-09": tomorrow}, open_until or {}, first_day)
        return s, [f"{at:%a %H:%M}" for at in s.between(now, now.replace(hour=23, minute=59) + timedelta(days=until - 1))]

    def test_before_todays_dose_only_the_new_time_counts(self):
        self.assertEqual(self.after(("20:00",), ("21:00",))[1], ["Tue 21:00", "Wed 21:00"])

    def test_after_todays_dose_a_later_time_starts_tomorrow(self):
        self.assertEqual(self.after(("08:00",), ("21:00",), had=1)[1], ["Wed 21:00"])
        self.assertEqual(self.after(("08:00", "20:00"), ("09:00", "21:00"), had=1)[1], ["Tue 21:00", "Wed 09:00", "Wed 21:00"])

    def test_today_keeps_its_time_if_the_new_one_is_over(self):
        s, due = self.after(("20:00",), ("08:00",))
        self.assertEqual((due, s.text), (["Tue 20:00", "Wed 08:00"], "Every day at 8 am"))
        self.assertEqual(self.after(("08:00", "20:00"), ("07:00", "12:00"), had=1)[1], ["Tue 20:00", "Wed 07:00", "Wed 12:00"])

    def test_fewer_a_day_dont_leave_one_too_many_today_and_more_can_start_today(self):
        for new in (("09:00",), ("20:00",), ("21:00",)):
            self.assertEqual(self.after(("08:00", "20:00"), new, had=1)[1], [f"Wed {new[0]}"], new)
        self.assertEqual(self.after(("08:00",), ("08:00", "20:00"), had=1)[1], ["Tue 20:00", "Wed 08:00", "Wed 20:00"])

    def test_no_day_gets_more_than_either_schedule_has_nor_fewer_than_both(self):
        times = ("06:00", "12:00", "14:00", "18:00", "22:00")
        some = [c for n in (1, 2, 3) for c in combinations(times, n)]
        for old, new in product(some, some):
            had = sum(t <= "13:00" for t in old)
            _, due = self.after(old, new, had=had, until=1)
            total = had + len(due)
            self.assertLessEqual(total, max(had, len(new)), (old, new))
            self.assertGreaterEqual(total, min(len(old), len(new)), (old, new))

    def test_one_taken_early_isnt_asked_for_again_and_can_be_undone(self):
        s, due = self.after(("16:00",), ("21:00",), had=1, open_until={"16:00": "2026-12-08"})
        self.assertEqual(due, ["Tue 16:00", "Wed 21:00"])  # the first is in `dose` already
        s, due = self.after(("00:30",), ("08:00",), had=1, tomorrow=1, open_until={"00:30": "2026-12-09"}, until=3)
        self.assertEqual(due, ["Wed 00:30", "Thu 08:00"])

    def test_one_still_waiting_keeps_its_time_only_for_that_dose(self):
        s, due = self.after(("12:30",), ("21:00",), had=1, open_until={"12:30": "2026-12-08"})
        self.assertEqual((s.ends, due), ((("12:30", "2026-12-08"),), ["Wed 21:00"]))

    def test_the_first_day_someone_chose_is_kept_also_by_a_second_change(self):
        weekly = self.after(("08:00",), ("08:00",), weekdays="1", days="3", first_day="2026-12-16")[0]
        self.assertEqual(self.after(weekly, ("09:00",), days="3", until=20)[1], ["Wed 09:00", "Wed 09:00"])
        self.assertEqual(changed(weekly, ("09:00",), "3", NOON.astimezone(LAGOS), {}, {}).starts, (("09:00", "2026-12-16"),))

    def test_how_long_it_lasts_goes_by_both(self):
        now = NOON.astimezone(LAGOS)
        for s in (self.after(("20:00",), ("08:00",))[0], self.after(("08:00",), ("07:00", "21:00"), days="25", first_day="2026-12-11")[0]):
            due = s.between(now, now + timedelta(days=60))
            self.assertEqual([s.after(n, now) for n in range(12)], due[:12])


class ScheduleTests(unittest.TestCase):
    def due(self, schedule, after, until, zone=LAGOS):
        return [f"{at:%a %H:%M}" for at in schedule.between(after, until.astimezone(zone))]

    def test_every_day_at_its_times_on_the_owners_clock(self):
        s = Schedule(("08:00", "20:00"))
        self.assertEqual(self.due(s, NOON - timedelta(days=1), NOON), ["Mon 20:00", "Tue 08:00"])

    def test_a_weekly_medicine_is_due_only_on_its_day(self):
        self.assertEqual(self.due(Schedule(("08:00",), "4"), NOON, NOON + timedelta(days=14)), ["Thu 08:00", "Thu 08:00"])

    def test_each_dose_falls_in_one_stretch_only(self):
        s, at = Schedule(("08:00",)), datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)
        self.assertEqual(self.due(s, at - timedelta(minutes=1), at), ["Tue 08:00"])
        self.assertEqual(self.due(s, at, at + timedelta(minutes=1)), [])

    def test_the_hour_the_clocks_change_has_each_dose_once(self):
        new_york = ZoneInfo("America/New_York")
        for day in (datetime(2026, 3, 8), datetime(2026, 11, 1)):
            start = day.replace(tzinfo=new_york)
            self.assertEqual(len(Schedule(("01:30", "02:30")).between(start, start + timedelta(hours=12))), 2)

    def test_words(self):
        self.assertEqual(Schedule(("08:00", "20:30")).text, "Every day at 8 am and 8:30 pm")
        self.assertEqual(Schedule(("08:00",), "14").text, "Monday and Thursday at 8 am")
        self.assertEqual([how_many(1, "tablet"), how_many(2, "tablet"), how_many(2.5, "ml"), how_many(1, "")],
                         ["1 tablet", "2 tablets", "2.5 ml", "1"])
        self.assertEqual([lasts(d) for d in (7.4, 1.0, 0.5)], ["about 7 days", "about 1 day", "less than a day"])

    def test_the_first_dose_after_so_many(self):
        now = NOON.astimezone(LAGOS)
        self.assertEqual([f"{Schedule(('20:00',)).after(n, now):%d}" for n in (0, 2, 9)], ["08", "10", "17"])
        self.assertEqual(f"{Schedule(('08:00',), '4').after(1, now):%a %d}", "Thu 17")

    def test_a_doses_id_names_it(self):
        d = dose()
        self.assertEqual(dose_key(d.id), (1, d.due_local))
        for bad in ("", "1", "1-2", "x-202612080800", "1-202612080800' OR 1"):
            self.assertIsNone(dose_key(bad))


class LadderTests(unittest.TestCase):
    def test_to_begin_with(self):
        ladder = Ladder()
        self.assertEqual(ladder.steps, ((1, 0), (2, 10), (3, 20), (4, 30), (4, 40), (4, 60)))
        self.assertEqual(ladder.missed_after, 70)

    def test_without_speaking_it_is_missed_30_minutes_after_the_sound(self):
        ladder = Ladder(highest=SOUND)
        self.assertEqual((ladder.steps, ladder.missed_after), (((1, 0), (2, 10), (3, 20)), 50))

    def test_without_a_sound_it_is_missed_an_hour_after_it_was_due(self):
        ladder = Ladder(highest=LOCK_SCREEN)
        self.assertEqual((ladder.steps, ladder.missed_after), (((1, 0), (2, 10)), 60))

    def test_an_early_sound_takes_the_place_of_the_silent_step(self):
        self.assertEqual(Ladder(sound_after=0, speak_after=5).steps, ((1, 0), (3, 0), (4, 5), (4, 15), (4, 35)))
        self.assertEqual(Ladder(SOUND, sound_after=10).steps, ((1, 0), (3, 10)))

    def test_the_waits_are_each_their_own(self):
        waits = {"wait_spoken": 5, "wait_sound": 15, "wait_quiet": 45}
        self.assertEqual([Ladder(h, **waits).missed_after for h in (SPOKEN_ALARM, SOUND, LOCK_SCREEN)], [65, 35, 45])

    def test_it_can_go_no_further_than_asked(self):
        self.assertEqual(Ladder().up_to(SOUND).steps, Ladder(SOUND).steps)
        self.assertEqual(Ladder(LOCK_SCREEN).up_to(SOUND).steps, Ladder(LOCK_SCREEN).steps)


class MissedTests(unittest.TestCase):
    def test_missed_once_decided_or_said_not_taken(self):
        self.assertTrue(is_missed(dose()))
        self.assertTrue(is_missed(dose(answer="not_taken")))
        self.assertFalse(is_missed(dose(missed=False)))
        self.assertFalse(is_missed(dose(answer="taken")))

    def test_when_it_is_overdue(self):
        d = Dose(1, "x", NOON, 0, NOON, None)
        self.assertEqual(d.overdue(Ladder()), NOON + timedelta(minutes=70))
        # Asked late, as when the server was down or a "taken" was taken back: there is time to answer.
        self.assertEqual(Dose(1, "x", NOON, 0, NOON + timedelta(minutes=66), None).overdue(Ladder()), NOON + timedelta(minutes=76))


class PlainReminderTests(unittest.TestCase):
    """What the server sends to an app from before the phone reminded by itself."""

    def test_reminded_when_due_then_after_10_and_30_minutes(self):
        sent, went = 0, []
        for minute in range(-5, 90):
            now = NOON + timedelta(minutes=minute)
            if n := plain_reminder_due(Dose(1, "x", NOON, sent, NOON, None), now):
                sent = n
                went.append(minute)
        self.assertEqual(went, [0, 10, 30])

    def test_none_once_answered_or_an_hour_late(self):
        self.assertIsNone(plain_reminder_due(Dose(1, "x", NOON, 1, NOON, "taken"), NOON + timedelta(minutes=10)))
        self.assertIsNone(plain_reminder_due(Dose(1, "x", NOON, 0, NOON, None), NOON + timedelta(hours=1)))

    def test_after_a_break_only_the_latest_goes(self):
        self.assertEqual(plain_reminder_due(Dose(1, "x", NOON, 0, NOON, None), NOON + timedelta(minutes=35)), 3)


class WordingTests(unittest.TestCase):
    def test_the_fixed_sentence(self):
        self.assertEqual(fixed_sentence("Amlodipine", 1, "tablet", "20:00"), "It’s time for your evening tablet: Amlodipine, one tablet.")
        self.assertEqual(fixed_sentence("Metformin", 2, "tablet", "08:00"), "It’s time for your morning tablets: Metformin, two tablets.")
        self.assertEqual(fixed_sentence("Cough syrup", 7.5, "ml", "13:00"), "It’s time for your afternoon medicine: Cough syrup, seven and a half millilitres.")
        self.assertEqual(fixed_sentence("Balm", 1, "", "23:00"), "It’s time for your night medicine: Balm.")

    def test_amounts_as_they_are_said(self):
        self.assertEqual([spoken_amount(a, u) for a, u in ((0.5, "tablet"), (1.5, "tablet"), (10, "ml"), (25, "unit"), (2, ""))],
                         ["half a tablet", "one and a half tablets", "ten millilitres", "25 units", "two"])

    def ok(self, text, name="Amlodipine", amount=1, unit="tablet"):
        return usable(text, name, amount, unit, "20:00")

    def test_a_sentence_needs_the_exact_name_and_amount(self):
        self.assertTrue(self.ok("Good evening. It’s time for your Amlodipine: one tablet."))
        self.assertTrue(self.ok("Your evening tablet is due now. Please take Amlodipine, one tablet."))
        for wrong in ("Time for your Amlodipine.", "Time for one tablet.", "Time for amlodipin, one tablet.", "Time for Amlodipine, two tablets.",
                      "Time for Amlodipine, one tablet or two tablets.", "Time for Amlodipine, one tablet. Amlodipine, one tablet.", ""):
            self.assertFalse(self.ok(wrong), wrong)

    def test_it_never_mentions_looks_advice_or_a_change(self):
        for more in ("the white one", "with food", "Don’t take it", "Skip it if you feel unwell", "your new dose", "in the morning",
                     "Ask your doctor", "It’s the round one", "in 10 minutes", "Do not forget"):
            self.assertFalse(self.ok(f"Time for Amlodipine, one tablet. {more}."), more)

    def test_a_name_with_numbers_or_odd_letters_is_fine(self):
        self.assertTrue(self.ok("Time for your Vitamin B12 (1000), two capsules.", "Vitamin B12 (1000)", 2, "capsule"))


class AlertRuleTests(unittest.TestCase):
    def alerted(self, *doses, dont_skip=()):
        return len(to_alert(list(doses), set(dont_skip), NOON))

    def test_one_missed_is_no_alert_unless_marked_dont_skip(self):
        self.assertEqual(self.alerted(dose()), 0)
        self.assertEqual(self.alerted(dose(), dont_skip=[1]), 1)
        self.assertEqual(self.alerted(dose(), dont_skip=[2]), 0)

    def test_marking_it_dont_skip_isnt_about_one_missed_long_ago(self):
        self.assertEqual(self.alerted(dose(10), dose(0, answer="taken"), dont_skip=[1]), 0)

    def test_two_in_a_row_of_the_same_medicine(self):
        self.assertEqual(self.alerted(dose(1), dose(0)), 2)
        self.assertEqual(self.alerted(dose(1, medicine=2), dose(0)), 0)
        self.assertEqual(self.alerted(dose(2), dose(1, answer="taken"), dose(0)), 0)

    def test_another_medicine_taken_in_between_doesnt_break_the_row(self):
        self.assertEqual(self.alerted(dose(1), dose(0, medicine=2, answer="taken", hours=6), dose(0)), 2)

    def test_two_in_a_row_of_a_weekly_medicine(self):
        self.assertEqual(self.alerted(dose(7), dose(0)), 2)

    def test_three_of_any_within_seven_days(self):
        self.assertEqual(self.alerted(dose(4), dose(2, medicine=2), dose(0, medicine=3)), 3)
        self.assertEqual(self.alerted(dose(8), dose(2, medicine=2), dose(0, medicine=3)), 0)

    def test_what_caregivers_were_told_doesnt_count_again(self):
        self.assertEqual(self.alerted(dose(2, alert=1), dose(1, alert=1), dose(0)), 0)
        self.assertEqual(self.alerted(dose(3, alert=1), dose(2, alert=1), dose(1), dose(0)), 2)

    def test_taken_late_isnt_missed(self):
        self.assertEqual(self.alerted(dose(1), dose(0, answer="taken")), 0)


class RefillTests(unittest.TestCase):
    def given(self, first=7, days=range(12, -1, -1)):
        told, given = None, []
        for left in days:
            if n := notice_due(left, first, told):
                told = n
                given.append(left)
        return given

    def test_a_week_before_then_at_3_days_and_1(self):
        self.assertEqual(self.given(), [7, 3, 1])

    def test_the_first_is_configurable(self):
        self.assertEqual(self.given(10), [10, 3, 1])
        self.assertEqual(self.given(3), [3, 1])
        self.assertEqual(self.given(1), [1])

    def test_one_that_was_passed_over_isnt_given_late(self):
        self.assertEqual(self.given(days=(12, 2, 1)), [2, 1])


if __name__ == "__main__":
    unittest.main()
