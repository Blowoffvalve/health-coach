"""Calendars: the server polls each private iCal feed, keeps busy blocks only, and times prompts around them."""
import unittest
from datetime import datetime, timezone

from tests.harness import Server, fixture
from tests.test_meals import Api

PERSONAL = "https://calendar.example/personal/basic.ics"
WORK = "https://outlook.example/owa/calendar/reachcalendar.ics"


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def blocks(api, date="2026-12-08", zone="America/Chicago"):
    """The day's busy blocks as (start, end) local times."""
    busy = api.ok("GET", f"/calendar?zone={zone}&date={date}")["busy"]
    return busy if busy is None else [(b["start"], b["end"]) for b in busy]


def add(api, name, url):
    """Adds a calendar as the app does; the server reads it at once."""
    return api.ok("POST", "/settings/calendars", {"name": name, "url": url})


class BusyBlockTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=utc(15)))
        self.api = Api(self, self.s)

    def read(self, name):
        """Adds the personal calendar, its feed answering the fixture `name`."""
        self.s.feeds.feeds[PERSONAL] = fixture(name)
        add(self.api, "personal", PERSONAL)

    def test_a_feeds_events_become_busy_blocks_without_their_details(self):
        self.read("calendars/personal.ics")
        answer = self.api.ok("GET", "/calendar?zone=America/Chicago&date=2026-12-08")
        self.assertEqual(answer, {"date": "2026-12-08", "busy": [
            {"start": "2026-12-08T09:00:00-06:00", "end": "2026-12-08T09:30:00-06:00"},
            {"start": "2026-12-08T16:00:00-06:00", "end": "2026-12-08T17:00:00-06:00"}]})

    def test_a_failed_poll_keeps_the_last_good_window_and_shows_as_stale(self):
        self.read("calendars/personal.ics")
        self.assertEqual(self.api.ok("GET", "/status")["calendars"], [
            {"calendar": "personal", "last_poll": "2026-12-08T15:00:00.000Z", "last_ok": "2026-12-08T15:00:00.000Z",
             "error": None, "stale": False}])
        # The provider answers a sign-in page, then the network goes: neither empties the calendar.
        self.s.clock.advance(minutes=15)
        self.s.feeds.feeds[PERSONAL] = "<!DOCTYPE html><html><body>Sign in</body></html>"
        self.s.coach.poll_calendars()
        self.s.clock.advance(minutes=15)
        self.s.feeds.feeds[PERSONAL] = OSError("network unreachable")
        self.s.coach.poll_calendars()
        self.assertEqual(len(blocks(self.api)), 2)
        status = self.api.ok("GET", "/status")["calendars"]
        self.assertEqual(status, [
            {"calendar": "personal", "last_poll": "2026-12-08T15:30:00.000Z", "last_ok": "2026-12-08T15:00:00.000Z",
             "error": "network error (OSError)", "stale": True}])
        self.assertNotIn(PERSONAL, str(status))
        # Back again: fresh.
        self.s.feeds.feeds[PERSONAL] = fixture("calendars/personal.ics")
        self.s.coach.poll_calendars()
        self.assertFalse(self.api.ok("GET", "/status")["calendars"][0]["stale"])

    def test_without_calendars_nothing_is_known(self):
        self.s.coach.poll_calendars()
        self.assertIsNone(blocks(self.api))
        self.assertEqual(self.api.ok("GET", "/status")["calendars"], [])

    def test_an_empty_calendar_is_known_and_free(self):
        self.s.feeds.feeds[PERSONAL] = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
        add(self.api, "personal", PERSONAL)
        self.assertEqual(blocks(self.api), [])

    def test_recurring_events_are_expanded_in_their_zone_with_exceptions(self):
        # The standup started in October (daylight time) at 10:00 Chicago; in December it is still 10:00 local.
        # Skipped on the 9th (EXDATE), moved to 14:00 on the 10th, cancelled on the 11th. The 1:1 is every second
        # Tuesday; the review every other Tuesday (Nov 3, 17, Dec 1, 15); the physio three mornings from Dec 6; the
        # 12:00 block daily until the end of Dec 8 (UTC). A Monday start with a Tuesday rule counts as the first of
        # its COUNT=2: Mon 7th, Tue 8th, and not the 15th. The evening class is daily but skipped on the 8th (a date-only EXDATE).
        self.read("calendars/recurring.ics")
        # Polled at 09:00 on the 8th, the window reaches back a day, to 09:00 on the 7th.
        self.assertEqual(blocks(self.api, "2026-12-07"), [
            ("2026-12-07T10:00:00-06:00", "2026-12-07T10:15:00-06:00"),
            ("2026-12-07T12:00:00-06:00", "2026-12-07T12:30:00-06:00"),
            ("2026-12-07T18:30:00-06:00", "2026-12-07T19:00:00-06:00")])
        self.assertEqual(blocks(self.api, "2026-12-08"), [
            ("2026-12-08T07:00:00-06:00", "2026-12-08T07:30:00-06:00"),
            ("2026-12-08T08:00:00-06:00", "2026-12-08T08:15:00-06:00"),
            ("2026-12-08T10:00:00-06:00", "2026-12-08T10:15:00-06:00"),
            ("2026-12-08T12:00:00-06:00", "2026-12-08T12:30:00-06:00"),
            ("2026-12-08T13:00:00-06:00", "2026-12-08T14:00:00-06:00")])
        evening = lambda day: (f"2026-12-{day}T18:30:00-06:00", f"2026-12-{day}T19:00:00-06:00")
        self.assertEqual(blocks(self.api, "2026-12-09"), [evening("09")])
        self.assertEqual(blocks(self.api, "2026-12-10"), [
            ("2026-12-10T14:00:00-06:00", "2026-12-10T14:15:00-06:00"), evening("10")])
        self.assertEqual(blocks(self.api, "2026-12-11"), [evening("11")])
        self.assertEqual(blocks(self.api, "2026-12-15"), [
            ("2026-12-15T10:00:00-06:00", "2026-12-15T10:15:00-06:00"),
            ("2026-12-15T15:00:00-06:00", "2026-12-15T16:00:00-06:00"), evening("15")])

    def test_all_day_events_free_or_cancelled_events_arent_busy_and_floating_times_are_the_phones(self):
        # All-day events (a moving day, a trip, a birthday every year since 1990) say what the day is, not when the
        # user is in a meeting: busy all day, they would silence every walk for a whole trip. The lunch hold is shown
        # as free; the 15:00 was called off. The floating 17:00 is 17:00 where the phone is, Chicago.
        self.api.ok("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": "America/Chicago"})
        self.read("calendars/all_day.ics")
        self.assertEqual(blocks(self.api, "2026-12-08"), [
            ("2026-12-08T17:00:00-06:00", "2026-12-08T17:30:00-06:00")])
        self.assertEqual(blocks(self.api, "2026-12-09"), [])
        self.assertEqual(blocks(self.api, "2026-12-15"), [])


class CalendarSettingsTests(unittest.TestCase):
    """The user adds calendars in the app, by pasting each one's private iCal link. The links are secrets: the server
    keeps them, but never answers them back."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(15)))
        self.api = Api(self, self.s)
        self.s.feeds.feeds[PERSONAL] = fixture("calendars/personal.ics")
        self.s.feeds.feeds[WORK] = fixture("calendars/outlook.ics")

    def test_no_calendars_before_onboarding_asks_and_none_is_a_choice(self):
        self.assertEqual(self.api.ok("GET", "/settings/calendars"), {"calendars": None})
        self.assertEqual(self.api.ok("DELETE", "/settings/calendars"), {"calendars": []})
        self.assertEqual(self.api.ok("GET", "/settings/calendars"), {"calendars": []})

    def test_an_added_calendar_is_read_at_once_and_listed_without_its_link(self):
        read = {"calendar": "Personal", "last_poll": "2026-12-08T15:00:00.000Z",
                "last_ok": "2026-12-08T15:00:00.000Z", "error": None, "stale": False}
        self.assertEqual(add(self.api, "Personal", PERSONAL), {"calendar": read})
        self.assertEqual(self.s.feeds.fetched, [PERSONAL])
        add(self.api, "Work", WORK)
        self.assertEqual(self.api.ok("GET", "/settings/calendars"),
                         {"calendars": [read, {**read, "calendar": "Work"}]})
        # Both calendars' blocks, merged: personal's 09:00-09:30 runs into work's 09:30-10:30.
        self.assertEqual(blocks(self.api), [("2026-12-08T09:00:00-06:00", "2026-12-08T10:30:00-06:00"),
                                            ("2026-12-08T12:00:00-06:00", "2026-12-08T13:00:00-06:00"),
                                            ("2026-12-08T16:00:00-06:00", "2026-12-08T17:00:00-06:00")])
        for path in ("/settings/calendars", "/status", "/calendar"):
            self.assertNotIn("example", str(self.api.ok("GET", path)))

    def test_a_webcal_link_is_read_over_https(self):
        add(self.api, "Personal", PERSONAL.replace("https://", "webcal://"))
        self.assertEqual(self.s.feeds.fetched, [PERSONAL])

    def test_adding_a_name_again_replaces_its_link(self):
        add(self.api, "Personal", PERSONAL)
        self.s.feeds.feeds["https://calendar.example/new-secret.ics"] = "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
        add(self.api, "personal", "https://calendar.example/new-secret.ics")
        self.assertEqual([c["calendar"] for c in self.api.ok("GET", "/settings/calendars")["calendars"]],
                         ["personal"])
        self.assertEqual(blocks(self.api), [])
        self.s.coach.poll_calendars()
        self.assertEqual(self.s.feeds.fetched[-1], "https://calendar.example/new-secret.ics")

    def test_a_link_that_isnt_a_readable_calendar_is_refused_with_the_reason(self):
        self.s.feeds.feeds["https://calendar.example/sign-in"] = "<html>Sign in</html>"
        for url, reason in [("https://calendar.example/sign-in", "not an iCalendar feed"),
                            ("https://calendar.example/gone.ics", "network error (OSError)")]:
            with self.subTest(url):
                status, body = self.s.call("POST", "/settings/calendars", {"name": "Work", "url": url},
                                           token=self.api.token)
                self.assertEqual(status, 400)
                self.assertIn(reason, body["error"])
                self.assertNotIn("example", body["error"])
        self.assertEqual(self.api.ok("GET", "/settings/calendars"), {"calendars": None})

    def test_bad_names_and_links_are_refused_without_reading_them(self):
        bad = [{}, {"name": "Work"}, {"url": WORK}, {"name": "", "url": WORK}, {"name": "x" * 31, "url": WORK},
               {"name": "Work", "url": "http://outlook.example/plain.ics"}, {"name": "Work", "url": "not a link"},
               {"name": "Work", "url": "https://" + "x" * 2000}, {"name": 7, "url": WORK}]
        for body in bad:
            with self.subTest(body):
                self.assertEqual(self.s.call("POST", "/settings/calendars", body, token=self.api.token)[0], 400)
        self.assertEqual(self.s.feeds.fetched, [])

    def test_removing_a_calendar_forgets_its_link_and_busy_times(self):
        add(self.api, "Personal", PERSONAL)
        add(self.api, "Work", WORK)
        self.assertEqual(self.api.ok("DELETE", "/settings/calendars/personal"), {"calendars": [
            {"calendar": "Work", "last_poll": "2026-12-08T15:00:00.000Z", "last_ok": "2026-12-08T15:00:00.000Z",
             "error": None, "stale": False}]})
        self.assertEqual(blocks(self.api), [("2026-12-08T09:30:00-06:00", "2026-12-08T10:30:00-06:00"),
                                            ("2026-12-08T12:00:00-06:00", "2026-12-08T13:00:00-06:00")])
        self.s.feeds.fetched.clear()
        self.s.coach.poll_calendars()
        self.assertEqual(self.s.feeds.fetched, [WORK])
        self.assertEqual(self.s.call("DELETE", "/settings/calendars/Personal", token=self.api.token)[0], 404)
        # Removing the last one leaves "no calendars", which onboarding counts as answered.
        self.assertEqual(self.api.ok("DELETE", "/settings/calendars/Work"), {"calendars": []})
        self.assertIsNone(blocks(self.api))


class OutlookTests(unittest.TestCase):
    def test_outlooks_windows_zone_names_come_from_the_feeds_own_zone_definitions(self):
        # The phone's zone is UTC, so a zone the feed defines is the only way to get these right. The weekly 09:30
        # Central meeting began in daylight time and is still 09:30 local in December; 19:00 in Berlin is 12:00
        # Chicago. The 16:00 is marked free.
        with Server(start=utc(15)) as s:
            api = Api(self, s)
            s.feeds.feeds[WORK] = fixture("calendars/outlook.ics")
            add(api, "work", WORK)
            self.assertEqual(blocks(api, "2026-12-08"), [
                ("2026-12-08T09:30:00-06:00", "2026-12-08T10:30:00-06:00"),
                ("2026-12-08T12:00:00-06:00", "2026-12-08T13:00:00-06:00")])
            # Read in UTC: 09:30 Central in winter is 15:30.
            self.assertEqual(blocks(api, "2026-12-15", zone="UTC"), [
                ("2026-12-15T15:30:00+00:00", "2026-12-15T16:30:00+00:00")])


if __name__ == "__main__":
    unittest.main()
