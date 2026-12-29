"""When the owner is first up each day, what is usual, and the chart (#137)."""
import unittest
from datetime import date, datetime, time, timedelta, timezone

from coach.first_up import first_sign, morning_begins, night_end
from tests.harness import PHONE, sample, steps
from tests.test_overview import MIDNIGHT, Overviews

DAY = date(2026, 12, 8)
at = lambda text, day=DAY: datetime.combine(day, time.fromisoformat(text))


class RuleTests(unittest.TestCase):
    def test_the_morning_begins_3_hours_before_the_set_wake_time_and_never_the_day_before(self):
        for wake, begins in (("07:00", "04:00"), ("15:00", "12:00"), ("01:30", "00:00"), ("00:00", "00:00")):
            self.assertEqual(morning_begins(time.fromisoformat(wake)), time.fromisoformat(begins))
        self.assertEqual(morning_begins(None), time(4))

    def test_a_look_at_the_phone_while_asleep_isnt_being_up(self):
        self.assertEqual(first_sign([at("04:40"), at("07:30")], at("07:10")), at("07:10"))

    def test_the_first_sign_counts_also_shortly_before_the_watch_notices(self):
        self.assertEqual(first_sign([at("07:00")], at("07:10")), at("07:00"))
        self.assertEqual(first_sign([at("06:20"), at("06:05")], None), at("06:05"))
        self.assertIsNone(first_sign([], None))

    def test_a_night_in_pieces_ends_with_the_last_and_a_nap_is_no_part_of_it(self):
        before = DAY - timedelta(days=1)
        night = [(at("23:00", before), at("04:30")), (at("05:00"), at("06:40"))]
        self.assertEqual(night_end(night + [(at("09:00"), at("12:30"))], DAY, time(7)), at("06:40"))
        self.assertIsNone(night_end([(at("05:00"), at("06:40"))], DAY, time(7)))
        # Awake at 2 am and nothing since: the rest of the night may still come in.
        self.assertIsNone(night_end([(at("22:00", before), at("02:00"))], DAY, time(7)))


class FirstUps(Overviews):
    """It is Tuesday 8 December 2026, 15:00 where Folake is (UTC); her set wake time is 7 am."""

    def setUp(self):
        super().setUp()
        self.ask(self.phone, "PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": "UTC"})
        self.first_up = self.coach.circle(self.circle).first_up

    def walks(self, days_ago, clock, count=300, source=PHONE):
        hour, minute = map(int, clock.split(":"))
        return steps(f"{source}{days_ago}{clock}", self.at_hour(days_ago, hour) + timedelta(minutes=minute), count, source=source, offset=0)

    def days(self):
        with self.coach.store.transaction() as db:
            return {day: up[11:16] for day, up in db.execute("SELECT local_date, up_utc FROM first_up WHERE circle_id = ?", (self.circle,))}

    def unlock(self, clock):
        hour, minute = map(int, clock.split(":"))
        self.s.clock.now = MIDNIGHT + timedelta(hours=hour, minutes=minute)
        status, body = self.ask(self.phone, "POST", "/phone/unlocks", {"time": self.s.clock.now.isoformat(), "zone": "UTC"})
        self.assertEqual(status, 200, body)
        return body["unlocked"]


class KeptTests(FirstUps):
    def test_someone_up_before_their_set_wake_time_counts_and_the_middle_of_the_night_doesnt(self):
        self.assertIsNone(self.unlock("02:10"))
        self.assertEqual(self.days(), {})
        self.assertIsNotNone(self.unlock("05:20"))
        self.unlock("07:30")
        self.assertEqual(self.days(), {"2026-12-08": "05:20"})

    def test_a_trip_to_the_bathroom_isnt_being_up_and_two_devices_dont_add_up(self):
        self.send(self.walks(0, "05:00", 60), self.walks(0, "05:30", 60, source="watch"))
        self.assertEqual(self.days(), {})
        self.send(self.walks(0, "06:10", 60))
        self.assertEqual(self.days(), {"2026-12-08": "06:10"})

    def test_an_earlier_sign_that_comes_in_later_corrects_it_also_days_after(self):
        self.send(self.walks(0, "09:00"), self.walks(3, "09:00"))
        self.send(self.walks(0, "07:15"), self.walks(3, "06:45"))
        self.send(self.walks(3, "08:00"))
        self.assertEqual(self.days(), {"2026-12-08": "07:15", "2026-12-05": "06:45"})

    def test_the_rest_of_the_night_coming_in_moves_it_later(self):
        self.unlock("04:40")
        self.assertEqual(self.days(), {"2026-12-08": "04:40"})
        self.s.clock.now = MIDNIGHT + timedelta(hours=9)
        self.send(self.slept(0, 8))  # from 11 pm
        self.assertEqual(self.days(), {"2026-12-08": "07:00"})

    def test_a_night_elsewhere_is_on_the_clock_there(self):
        start = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)  # 11 pm in Chicago
        self.send(sample("sleep", "away", start, start + timedelta(hours=8), offset=-6 * 3600, stages=[]))
        self.assertEqual(self.first_up.week()[-3].up.strftime("%H:%M"), "07:00")

    def test_answering_a_reminder_shows_they_are_up(self):
        self.confirm(self.say("stroke"), "medication")
        data = self.coach.circle(self.circle).data
        data.add("medicine", id=1, name="A", strength="", directions="", amount=1, unit="tablet", weekdays="1234567", added_by=self.sade_id,
                 added_at="2026-12-01T00:00:00.000Z")
        said = lambda local, by: data.add("dose", medicine_id=1, due_local=f"2026-12-08T{local}", due_utc=f"2026-12-08T{local}:00.000Z", amount=1,
                                          answer="taken", answered_at=f"2026-12-08T{local}:00.000Z", answered_by=by)
        said("06:00", self.sade_id)
        self.first_up.look()
        self.assertEqual(self.days(), {})
        said("08:05", self.owner)
        self.first_up.look()
        self.assertEqual(self.days(), {"2026-12-08": "08:05"})

    def test_its_in_the_saved_copy(self):
        self.send(self.walks(1, "07:20"))
        self.assertEqual(self.coach.circle(self.circle).export._sheets()["first up"][1], [("2026-12-07", "07:20")])


class UsualTests(FirstUps):
    def usual(self, day=DAY):
        found = self.first_up.expected(day)
        return found and (f"{found.minutes // 60}:{found.minutes % 60:02}", found.basis)

    def test_the_set_wake_time_until_there_are_4_days_then_all_days_then_the_weekday(self):
        self.assertEqual(self.usual(), ("7:00", "set"))
        self.send(*(self.walks(n, "08:00") for n in range(1, 4)))
        self.assertEqual(self.usual(), ("7:00", "set"))
        self.send(self.walks(4, "08:00"))
        self.assertEqual(self.usual(), ("8:00", "all days"))
        self.send(*(self.walks(7 * n, "06:00") for n in range(1, 5)))
        self.assertEqual(self.usual(), ("6:00", "weekday"))

    def test_days_older_than_8_weeks_dont_count(self):
        self.send(*(self.walks(n, "05:00") for n in range(57, 70)))
        self.assertEqual(self.usual(), ("7:00", "set"))


class ChartTests(FirstUps):
    def test_nothing_is_said_without_any_sign(self):
        self.assertIn("Got up today No sign yet. The wake time is set to 7 am", self.page())
        self.assertEqual(self.sade.get(f"{self.at}/first-up").status, 410)

    def test_the_overview_and_the_chart(self):
        self.send(*(self.walks(n, "07:05") for n in range(0, 63)))
        self.assertIn("Got up today 7:05 am. Usually about 7:05 am on Tuesdays", self.page())
        text = self.page("/first-up")
        self.assertIn("Mum is getting up at about the usual time", text)
        self.assertIn("Today: 7:05 am. Usually about 7:05 am on Tuesdays.", text)
        self.assertIn("Tue 7:05 am Usually 7:05 am", text)
        self.assertIn("Each row runs from 7 am to 12 pm", text)
        self.assertIn("November 2026 Usually about 7:05 am", text)
        self.assertNotIn("December 2026 Usually", text)
        self.assertIn("You’re getting up at about the usual time", self.folake.get("/people/mine/first-up").text)

    def test_getting_up_later_is_said_plainly_and_a_day_without_a_sign_has_none(self):
        self.send(*(self.walks(n, "09:00" if n < 8 else "07:00") for n in range(1, 63) if n != 3))
        text = self.page("/first-up")
        self.assertIn("Mum is getting up later than usual", text)
        self.assertIn("Sat – Nothing recorded", text)
        self.assertIn("No sign yet. Usually at about 7 am on Tuesdays", text)

    def test_with_little_to_go_by_it_says_what_it_compares_with(self):
        self.send(self.walks(1, "08:00"))
        text = self.page("/first-up")
        self.assertIn("When Mum gets up", text)
        self.assertIn("Wake time set to 7 am", text)
        self.send(*(self.walks(n, "08:00") for n in range(1, 8)))
        self.assertIn("compared with every day of the last 8 weeks", self.page("/first-up"))

    def test_someone_first_up_late_in_the_evening_fits_the_chart(self):
        self.send(self.walks(1, "23:30"))
        self.assertIn("11:30 pm", self.page("/first-up"))


if __name__ == "__main__":
    unittest.main()
