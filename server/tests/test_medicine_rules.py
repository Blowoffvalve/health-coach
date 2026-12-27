"""The rules for medicines: when doses are due, when one is missed, who hears, and when it runs out (#56)."""
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from coach.medicines import Dose, Schedule, dose_key, how_many, is_missed, lasts, notice_due, reminder_due, to_alert

LAGOS = ZoneInfo("Africa/Lagos")
NOON = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)  # a Tuesday


def dose(days_ago=0, medicine=1, answer=None, reminders=3, alert=None, now=NOON, hours=4):
    """Due `hours` before `now` on that day, with its last reminder half an hour after."""
    due = now - timedelta(days=days_ago, hours=hours)
    return Dose(medicine, f"{due:%Y-%m-%dT%H:%M}", due, reminders, due + timedelta(minutes=30) if reminders else None, answer, alert)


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


class ReminderTests(unittest.TestCase):
    def test_reminded_when_due_then_after_10_and_30_minutes(self):
        sent, went = 0, []
        for minute in range(-5, 90):
            now = NOON + timedelta(minutes=minute)
            d = Dose(1, "x", NOON, sent, None, None)
            if reminder_due(d, now):
                sent = reminder_due(d, now)
                went.append(minute)
        self.assertEqual(went, [0, 10, 30])

    def test_none_once_answered_or_an_hour_late(self):
        self.assertIsNone(reminder_due(Dose(1, "x", NOON, 1, NOON, "taken"), NOON + timedelta(minutes=10)))
        self.assertIsNone(reminder_due(Dose(1, "x", NOON, 0, None, None), NOON + timedelta(hours=1)))

    def test_after_a_break_only_the_latest_goes(self):
        self.assertEqual(reminder_due(Dose(1, "x", NOON, 0, None, None), NOON + timedelta(minutes=35)), 3)

    def test_missed_half_an_hour_after_the_last_reminder(self):
        d = Dose(1, "x", NOON, 3, NOON + timedelta(minutes=30), None)
        self.assertFalse(is_missed(d, NOON + timedelta(minutes=59)))
        self.assertTrue(is_missed(d, NOON + timedelta(minutes=60)))
        late = Dose(1, "x", NOON, 3, NOON + timedelta(minutes=55), None)
        self.assertFalse(is_missed(late, NOON + timedelta(minutes=60)))

    def test_without_its_last_reminder_it_isnt_missed_and_that_one_still_goes_a_little_late(self):
        d = Dose(1, "x", NOON, 1, NOON, None)
        self.assertFalse(is_missed(d, NOON + timedelta(hours=5)))
        self.assertEqual(reminder_due(d, NOON + timedelta(minutes=66)), 3)
        self.assertIsNone(reminder_due(d, NOON + timedelta(hours=2)))

    def test_one_nobody_was_reminded_of_isnt_missed_and_one_they_say_wasnt_taken_is(self):
        self.assertFalse(is_missed(dose(reminders=0), NOON))
        self.assertTrue(is_missed(dose(answer="not_taken"), NOON))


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
