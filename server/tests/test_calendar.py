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


class BusyBlockTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=utc(15), calendars={"personal": PERSONAL}))
        self.api = Api(self, self.s)

    def test_a_feeds_events_become_busy_blocks_without_their_details(self):
        self.s.feeds.feeds[PERSONAL] = fixture("calendars/personal.ics")
        self.s.coach.poll_calendars()
        answer = self.api.ok("GET", "/calendar?zone=America/Chicago&date=2026-12-08")
        self.assertEqual(answer, {"date": "2026-12-08", "busy": [
            {"start": "2026-12-08T09:00:00-06:00", "end": "2026-12-08T09:30:00-06:00"},
            {"start": "2026-12-08T16:00:00-06:00", "end": "2026-12-08T17:00:00-06:00"}]})

    def test_a_failed_poll_keeps_the_last_good_window_and_shows_as_stale(self):
        self.s.feeds.feeds[PERSONAL] = fixture("calendars/personal.ics")
        self.s.coach.poll_calendars()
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

    def test_a_calendar_never_read_is_unknown_and_stale(self):
        self.s.coach.poll_calendars()
        self.assertIsNone(blocks(self.api))
        self.assertEqual(self.api.ok("GET", "/status")["calendars"], [
            {"calendar": "personal", "last_poll": "2026-12-08T15:00:00.000Z", "last_ok": None,
             "error": "network error (OSError)", "stale": True}])

    def test_an_empty_calendar_is_known_and_free(self):
        self.s.feeds.feeds[PERSONAL] = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
        self.s.coach.poll_calendars()
        self.assertEqual(blocks(self.api), [])

    def test_recurring_events_are_expanded_in_their_zone_with_exceptions(self):
        # The standup started in October (daylight time) at 10:00 Chicago; in December it is still 10:00 local.
        # Skipped on the 9th (EXDATE), moved to 14:00 on the 10th, cancelled on the 11th. The 1:1 is every second
        # Tuesday; the review every other Tuesday (Nov 3, 17, Dec 1, 15); the physio three mornings from Dec 6; the
        # 12:00 block daily until the end of Dec 8 (UTC).
        self.s.feeds.feeds[PERSONAL] = fixture("calendars/recurring.ics")
        self.s.coach.poll_calendars()
        self.assertEqual(blocks(self.api, "2026-12-08"), [
            ("2026-12-08T07:00:00-06:00", "2026-12-08T07:30:00-06:00"),
            ("2026-12-08T10:00:00-06:00", "2026-12-08T10:15:00-06:00"),
            ("2026-12-08T12:00:00-06:00", "2026-12-08T12:30:00-06:00"),
            ("2026-12-08T13:00:00-06:00", "2026-12-08T14:00:00-06:00")])
        self.assertEqual(blocks(self.api, "2026-12-09"), [])
        self.assertEqual(blocks(self.api, "2026-12-10"), [
            ("2026-12-10T14:00:00-06:00", "2026-12-10T14:15:00-06:00")])
        self.assertEqual(blocks(self.api, "2026-12-11"), [])
        self.assertEqual(blocks(self.api, "2026-12-15"), [
            ("2026-12-15T10:00:00-06:00", "2026-12-15T10:15:00-06:00"),
            ("2026-12-15T15:00:00-06:00", "2026-12-15T16:00:00-06:00")])

    def test_all_day_events_fill_the_phones_day_and_free_or_cancelled_events_dont_count(self):
        # The phone is in Chicago: an all-day event is busy from midnight to midnight there, as are floating times.
        # The birthday (every year since 1990) and the lunch hold are shown as free; the 15:00 was called off.
        self.api.ok("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": "America/Chicago"})
        self.s.feeds.feeds[PERSONAL] = fixture("calendars/all_day.ics")
        self.s.coach.poll_calendars()
        self.assertEqual(blocks(self.api, "2026-12-08"), [
            ("2026-12-08T17:00:00-06:00", "2026-12-08T17:30:00-06:00")])
        self.assertEqual(blocks(self.api, "2026-12-09"), [
            ("2026-12-09T00:00:00-06:00", "2026-12-10T00:00:00-06:00")])
        self.assertEqual(blocks(self.api, "2026-12-15"), [
            ("2026-12-14T00:00:00-06:00", "2026-12-16T00:00:00-06:00")])


class OutlookTests(unittest.TestCase):
    def test_outlooks_windows_zone_names_come_from_the_feeds_own_zone_definitions(self):
        # The phone's zone is UTC, so a zone the feed defines is the only way to get these right. The weekly 09:30
        # Central meeting began in daylight time and is still 09:30 local in December; 19:00 in Berlin is 12:00
        # Chicago. The 16:00 is marked free.
        with Server(start=utc(15), calendars={"work": WORK}) as s:
            api = Api(self, s)
            s.feeds.feeds[WORK] = fixture("calendars/outlook.ics")
            s.coach.poll_calendars()
            self.assertEqual(blocks(api, "2026-12-08"), [
                ("2026-12-08T09:30:00-06:00", "2026-12-08T10:30:00-06:00"),
                ("2026-12-08T12:00:00-06:00", "2026-12-08T13:00:00-06:00")])
            # Read in UTC: 09:30 Central in winter is 15:30.
            self.assertEqual(blocks(api, "2026-12-15", zone="UTC"), [
                ("2026-12-15T15:30:00+00:00", "2026-12-15T16:30:00+00:00")])


if __name__ == "__main__":
    unittest.main()
