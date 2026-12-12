"""The wind-down reminder: once a night, before the usual bedtime, with the user's own device or routine check."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tests.harness import Server, steps
from tests.test_calendar_prompts import FEED, feed
from tests.test_sleep_quiet import SLEEP, upload


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


class WindDownSettingTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server())
        self.token = self.s.pair()

    def put(self, body):
        return self.s.call("PUT", "/settings/sleep", body, token=self.token)

    def test_the_check_is_stored_with_the_sleep_times_and_kept_when_they_change_without_it(self):
        self.assertEqual(self.put({**SLEEP, "wind_down_check": "  Phone on charge in the kitchen "}),
                         (200, {**SLEEP, "wind_down_check": "Phone on charge in the kitchen"}))
        # Onboarding's screen, or an older app, saves the times alone: the check stays.
        self.put({"bedtime": "22:30", "wake": "06:30"})
        self.assertEqual(self.s.call("GET", "/settings/sleep", token=self.token),
                         (200, {"bedtime": "22:30", "wake": "06:30", "wind_down_check": "Phone on charge in the kitchen"}))
        # Null or blank clears it.
        self.assertEqual(self.put({**SLEEP, "wind_down_check": " "})[1]["wind_down_check"], None)

    def test_a_check_that_isnt_text_or_is_too_long_is_refused(self):
        self.put({**SLEEP, "wind_down_check": "Lights low"})
        for check in (5, ["a"], "x" * 121):
            with self.subTest(check):
                self.assertEqual(self.put({**SLEEP, "wind_down_check": check})[0], 400)
        self.assertEqual(self.s.call("GET", "/settings/sleep", token=self.token)[1]["wind_down_check"], "Lights low")

    def test_sleep_times_stored_before_the_check_existed_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "coach.db"
            old = sqlite3.connect(db)
            old.executescript("CREATE TABLE sleep_setting (id INTEGER PRIMARY KEY CHECK (id = 1), bedtime TEXT NOT NULL,"
                              " wake TEXT NOT NULL, updated_at TEXT NOT NULL);"
                              "INSERT INTO sleep_setting VALUES (1, '23:00', '07:00', '2026-12-01T00:00:00.000Z');")
            old.commit()
            old.close()
            with Server(db=db) as s:
                token = s.pair()
                self.assertEqual(s.call("GET", "/settings/sleep", token=token),
                                 (200, {**SLEEP, "wind_down_check": None}))
                self.assertEqual(s.call("PUT", "/settings/sleep", {**SLEEP, "wind_down_check": "Lights low"},
                                        token=token)[1]["wind_down_check"], "Lights low")


class WindDownReminderTests(unittest.TestCase):
    """The phone's zone is UTC, so local times are the UTC ones. The clock starts at 20:00."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(20)))
        self.token = self.s.pair()

    def sleep(self, **fields):
        status, body = self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC", **fields}, token=self.token)
        assert status == 200, body

    def run_until(self, until):
        while self.s.clock.now < until:
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)

    def wind_downs(self):
        """Wind-down reminders sent, over every day, as (time sent, title, body, screen)."""
        out = []
        for day in ("2026-12-08", "2026-12-09", "2026-12-10"):
            out += [(m["time"], m["title"], m["body"], m["screen"]) for m in self.s.call(
                "GET", f"/notifications?zone=UTC&date={day}", token=self.token)[1]["notifications"]
                    if m["kind"] == "wind_down"]
        return out

    def test_once_a_night_half_an_hour_before_bedtime_with_the_users_check(self):
        self.sleep(wind_down_check="Phone on charge in the kitchen")
        # Steps at bedtime: up late, so nothing else keeps it quiet. Two nights.
        upload(self.s, self.token, steps("late", utc(22, 50), 300, offset=0))
        self.run_until(utc(23, 30, day=9))
        self.assertEqual(self.wind_downs(), [
            ("2026-12-08T22:30:00.000Z", "Time to wind down",
             "Bed at 23:00. Your check: Phone on charge in the kitchen.", "home"),
            ("2026-12-09T22:30:00.000Z", "Time to wind down",
             "Bed at 23:00. Your check: Phone on charge in the kitchen.", "home"),
        ])

    def test_without_a_check_it_still_goes(self):
        self.sleep()
        self.run_until(utc(23))
        self.assertEqual([body for _, _, body, _ in self.wind_downs()],
                         ["Bed at 23:00. Screens down, lights low: sleep comes easier."])

    def test_a_bedtime_after_midnight_is_that_nights(self):
        # Bed at 00:15 on the 9th: the reminder goes at 23:45 on the 8th, once.
        self.sleep(bedtime="00:15", wake="08:00")
        self.run_until(utc(2, day=9))
        self.assertEqual([sent for sent, _, _, _ in self.wind_downs()], ["2026-12-08T23:45:00.000Z"])

    def test_it_waits_for_a_meeting_to_end_and_is_dropped_if_bedtime_comes_first(self):
        self.s.feeds.feeds[FEED] = feed((utc(22, 15), utc(22, 45)), (utc(22, 20, day=9), utc(23, 30, day=9)))
        status, body = self.s.call("POST", "/settings/calendars", {"name": "Work", "url": FEED}, token=self.token)
        assert status == 200, body
        self.sleep()
        self.run_until(utc(23, 30, day=9))
        self.assertEqual([sent for sent, _, _, _ in self.wind_downs()], ["2026-12-08T22:45:00.000Z"])

    def test_no_sleep_times_no_wind_down(self):
        self.run_until(utc(23, 30))
        self.assertEqual(self.wind_downs(), [])


if __name__ == "__main__":
    unittest.main()
