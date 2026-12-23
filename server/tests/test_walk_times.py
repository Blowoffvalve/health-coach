"""The walk reminder: once at each time of day the user set, on the phone's own clock, whatever they ate."""
import unittest
from datetime import datetime, timezone

from tests.harness import Server, sample, steps
from tests.test_meals import Api
from tests.test_notifications import Rules, prompt
from tests.test_sleep_quiet import SLEEP, upload


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


class WalkTimesSettingTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server())
        self.api = Api(self, self.s)

    def test_no_times_before_the_user_has_chosen(self):
        self.assertEqual(self.api.ok("GET", "/settings/walk-times"), {"times": None})

    def test_times_are_stored_and_read_back_in_order_each_once(self):
        stored = {"times": ["08:30", "12:30", "18:00"]}
        self.assertEqual(self.api.ok("PUT", "/settings/walk-times", {"times": ["18:00", "08:30", "12:30", "18:00"]}), stored)
        self.assertEqual(self.api.ok("GET", "/settings/walk-times"), stored)
        # Saving again replaces them all.
        self.api.ok("PUT", "/settings/walk-times", {"times": ["07:15"]})
        self.assertEqual(self.api.ok("GET", "/settings/walk-times"), {"times": ["07:15"]})

    def test_no_reminder_is_a_choice(self):
        self.api.ok("PUT", "/settings/walk-times", {"times": []})
        self.assertEqual(self.api.ok("GET", "/settings/walk-times"), {"times": []})

    def test_bad_times_are_refused_and_nothing_changes(self):
        self.api.ok("PUT", "/settings/walk-times", {"times": ["12:30"]})
        bad = [{}, {"times": None}, {"times": "12:30"}, {"times": ["noon"]}, {"times": ["24:00"]}, {"times": ["7:00"]},
               {"times": [1230]}, {"times": [["12:30"]]}, {"times": [f"{h:02d}:00" for h in range(9)]},
               {"times": ["12:00"], "zone": "Mars/Base"}]
        for body in bad:
            with self.subTest(body):
                self.assertEqual(self.s.call("PUT", "/settings/walk-times", body, token=self.api.token)[0], 400)
        self.assertEqual(self.api.ok("GET", "/settings/walk-times"), {"times": ["12:30"]})


class WalkReminderTests(unittest.TestCase):
    """The clock starts at 11:00 UTC on 8 December, a Tuesday."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(11)))
        self.api = Api(self, self.s)

    def walks_at(self, *times, zone="UTC"):
        self.api.ok("PUT", "/settings/walk-times", {"times": list(times), "zone": zone})

    def move_to(self, zone):
        """The phone's next sync comes from another time zone."""
        self.api.ok("POST", "/samples", {"zone": zone, "samples": []})

    def run_until(self, until):
        while self.s.clock.now < until:
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)

    def walks(self):
        """Walk reminders sent from 7 to 11 December, as (time sent, title, body, screen)."""
        return [(m["time"], m["title"], m["body"], m["screen"]) for day in range(7, 12) for m in self.api.ok(
            "GET", f"/notifications?zone=UTC&date=2026-12-{day:02d}")["notifications"] if m["kind"] == "walk"]

    def times(self):
        return [t.removesuffix(":00.000Z") for t, *_ in self.walks()]

    def test_once_at_each_set_time_every_day(self):
        self.walks_at("12:30", "18:00")
        self.run_until(utc(23, day=9))
        self.assertEqual(self.times(), ["2026-12-08T12:30", "2026-12-08T18:00", "2026-12-09T12:30", "2026-12-09T18:00"])
        self.assertEqual(self.walks()[0][1:], (
            "Time for a walk", "12:30 is one of your walking times. Even 10 minutes helps.", "home"))

    def test_never_with_no_times_set_whether_or_not_the_user_was_asked(self):
        self.run_until(utc(20))
        self.walks_at()
        self.run_until(utc(20, day=9))
        self.assertEqual(self.walks(), [])

    def test_logging_a_meal_doesnt_cause_one(self):
        self.walks_at("18:00")
        self.api.meal(time=utc(11), zone="UTC")
        self.run_until(utc(17))
        self.assertEqual(self.walks(), [])

    def test_the_time_follows_the_phone_to_another_zone(self):
        # 12:00 in New York is 17:00 UTC; the next day, in Chicago, it is 18:00.
        self.walks_at("12:00", zone="America/New_York")
        self.run_until(utc(22))
        self.move_to("America/Chicago")
        self.run_until(utc(23, day=9))
        self.assertEqual(self.times(), ["2026-12-08T17:00", "2026-12-09T18:00"])

    def test_a_time_the_clock_passes_twice_in_a_day_reminds_once(self):
        # Reminded at 12:00 in New York, then the phone is in Chicago, where it is 11:10 and 12:00 comes again.
        self.walks_at("12:00", zone="America/New_York")
        self.run_until(utc(17, 10))
        self.move_to("America/Chicago")
        self.run_until(utc(23))
        self.assertEqual(self.times(), ["2026-12-08T17:00"])

    def test_a_time_just_before_midnight_still_reminds_when_the_engine_runs_after_it(self):
        self.walks_at("23:58")
        self.s.clock.now = utc(23, 50)
        self.run_until(utc(1, day=9))  # ticks at 23:55 and 00:00
        self.assertEqual(self.times(), ["2026-12-09T00:00"])

    def test_a_time_long_past_doesnt_remind_late(self):
        self.walks_at("10:00")
        self.run_until(utc(20))
        self.assertEqual(self.walks(), [])

    def sleeps(self):
        """The usual night is 23:00-07:00, and the clock is at 06:00."""
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.s.clock.now = utc(6)

    def test_one_that_comes_while_the_user_sleeps_is_skipped(self):
        self.sleeps()
        self.walks_at("06:20", "09:00")
        self.run_until(utc(7))
        upload(self.s, self.api.token, steps("up", utc(7), 300, offset=0))
        self.run_until(utc(10))
        self.assertEqual(self.times(), ["2026-12-08T09:00"])

    def test_steps_after_the_night_show_the_user_up_however_soon_after_it(self):
        # Fitbit says the night ended at 07:00; with 300 steps since, 08:00 isn't sleep, though other prompts still wait.
        self.sleeps()
        self.walks_at("08:00")
        self.run_until(utc(7, 30))
        upload(self.s, self.api.token, sample("sleep", "night", utc(0), utc(7), offset=0, stages=[]),
               steps("up", utc(7, 5), 300, offset=0))
        rules = Rules()
        rules.proposals = [prompt("meal_prompt", "breakfast")]
        self.s.coach.rules.append(rules)
        self.run_until(utc(8, 15))
        self.assertEqual(self.times(), ["2026-12-08T08:00"])
        sent = self.api.ok("GET", "/notifications?zone=UTC&date=2026-12-08")["notifications"]
        self.assertEqual([m["kind"] for m in sent], ["weigh_in", "summary", "walk"])

    def test_one_due_before_the_steps_arrive_goes_when_they_do(self):
        # Up at 07:00, but the steps only reach the server at 07:40, ten minutes after the walk was due.
        self.sleeps()
        self.walks_at("07:30")
        self.run_until(utc(7, 25))
        upload(self.s, self.api.token, sample("sleep", "night", utc(0), utc(7), offset=0, stages=[]))
        self.run_until(utc(7, 40))
        self.assertEqual(self.walks(), [])
        upload(self.s, self.api.token, steps("up", utc(7, 5), 300, offset=0))
        self.run_until(utc(9))
        self.assertEqual(self.times(), ["2026-12-08T07:40"])

    def test_a_night_still_running_or_a_trip_to_the_bathroom_isnt_being_up(self):
        self.sleeps()
        self.walks_at("07:30", "08:20")
        self.run_until(utc(7, 25))
        # Asleep until 08:00, some steps counted meanwhile; after it, 40 steps.
        upload(self.s, self.api.token, sample("sleep", "night", utc(0), utc(8), offset=0, stages=[]),
               steps("restless", utc(7, 5), 300, offset=0))
        self.run_until(utc(8, 15))
        upload(self.s, self.api.token, steps("bathroom", utc(8), 40, offset=0))
        self.run_until(utc(9))
        self.assertEqual(self.walks(), [])

    def test_it_counts_in_the_daily_cap(self):
        rules = Rules()
        rules.proposals = [prompt("meal_prompt", f"m{n}") for n in range(10)]
        self.s.coach.rules.append(rules)
        self.walks_at("12:30")
        self.run_until(utc(14))
        self.assertEqual(self.walks(), [])


if __name__ == "__main__":
    unittest.main()
