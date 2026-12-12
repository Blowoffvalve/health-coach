"""Prompts timed by the calendars: a walk after a logged meal only in a gap of 15 minutes or more, and "have you
eaten?" moved out of meetings to the first such gap in its meal window."""
import unittest
from datetime import datetime, timezone

from tests.harness import Server
from tests.test_meals import Api

FEED = "https://calendar.example/work/basic.ics"


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def feed(*busy):
    """A calendar feed with one event per (start, end), in UTC."""
    stamp = lambda t: t.strftime("%Y%m%dT%H%M%SZ")
    events = "".join(f"BEGIN:VEVENT\r\nUID:e{n}\r\nDTSTART:{stamp(a)}\r\nDTEND:{stamp(b)}\r\nSUMMARY:Busy\r\n"
                     "END:VEVENT\r\n" for n, (a, b) in enumerate(busy))
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{events}END:VCALENDAR\r\n"


class CalendarDay(unittest.TestCase):
    """The phone's zone is UTC, so local times are the UTC ones. The clock starts at 11:00."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(11)))
        self.api = Api(self, self.s)

    def calendar(self, *busy):
        self.s.feeds.feeds[FEED] = feed(*busy)
        self.api.ok("POST", "/settings/calendars", {"name": "Work", "url": FEED})

    def run_until(self, until, meals=()):
        """Ticks every 5 min up to `until`, logging a meal (eaten at `eaten`) as the clock passes each `at`."""
        pending = sorted(meals)
        while self.s.clock.now < until:
            while pending and pending[0][0] <= self.s.clock.now:
                at, eaten = pending.pop(0)
                self.api.meal(time=eaten, zone="UTC")
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)

    def sent(self, kind):
        """The day's notifications of `kind` as (time sent, title, body, screen)."""
        return [(m["time"], m["title"], m["body"], m["screen"]) for m in self.api.ok(
            "GET", "/notifications?zone=UTC&date=2026-12-08")["notifications"] if m["kind"] == kind]


class WalkPromptTests(CalendarDay):
    def test_a_walk_prompt_follows_a_meal_when_the_calendar_has_room(self):
        # Lunch logged at 12:00, the next meeting at 13:00: a quarter of an hour on, the walk prompt.
        self.calendar((utc(13), utc(14)))
        self.run_until(utc(15), meals=[(utc(12), utc(12))])
        self.assertEqual(self.sent("walk"), [(
            "2026-12-08T12:15:00.000Z", "Time for a short walk?",
            "You're free until 13:00: a 10-15 minute walk now helps your body use that meal.", "home")])

    def test_no_walk_prompt_during_a_meeting_or_in_a_gap_too_short_for_a_walk(self):
        # In meetings 12:05-12:40, a 10-minute gap, then 12:50-12:55. Free from 12:55, inside the hour: the walk.
        self.calendar((utc(12, 5), utc(12, 40)), (utc(12, 50), utc(12, 55)))
        self.run_until(utc(15), meals=[(utc(12), utc(12))])
        self.assertEqual([t for t, *_ in self.sent("walk")], ["2026-12-08T12:55:00.000Z"])

    def test_no_walk_prompt_when_the_meetings_last_past_the_hour_after_the_meal(self):
        self.calendar((utc(12, 5), utc(13, 30)))
        self.run_until(utc(15), meals=[(utc(12), utc(12))])
        self.assertEqual(self.sent("walk"), [])

    def test_a_clear_afternoon_says_so(self):
        self.calendar()
        self.run_until(utc(13), meals=[(utc(12), utc(12))])
        self.assertEqual([b for _, _, b, _ in self.sent("walk")],
                         ["Your calendar is clear: a 10-15 minute walk now helps your body use that meal."])

    def test_no_walk_prompt_before_the_user_says_whether_they_have_a_calendar(self):
        # Nothing says the user isn't in a meeting.
        self.run_until(utc(14), meals=[(utc(12), utc(12))])
        self.assertEqual(self.sent("walk"), [])

    def test_without_a_calendar_by_choice_the_walk_follows_every_meal(self):
        # The user told onboarding they don't use a calendar: there are no meetings to avoid.
        self.api.ok("DELETE", "/settings/calendars")
        self.run_until(utc(20), meals=[(utc(12), utc(12)), (utc(18), utc(18))])
        self.assertEqual(self.sent("walk"), [
            ("2026-12-08T12:15:00.000Z", "Time for a short walk?",
             "A 10-15 minute walk now helps your body use that meal.", "home"),
            ("2026-12-08T18:15:00.000Z", "Time for a short walk?",
             "A 10-15 minute walk now helps your body use that meal.", "home")])

    def test_a_calendar_that_was_added_and_then_removed_counts_as_none(self):
        self.calendar((utc(12), utc(14)))
        self.api.ok("DELETE", "/settings/calendars/Work")
        self.run_until(utc(13), meals=[(utc(12), utc(12))])
        self.assertEqual([t for t, *_ in self.sent("walk")], ["2026-12-08T12:15:00.000Z"])

    def test_no_walk_prompt_for_a_meal_logged_over_an_hour_after_it_was_eaten(self):
        self.calendar()
        self.run_until(utc(15), meals=[(utc(13, 30), utc(12))])
        self.assertEqual(self.sent("walk"), [])

    def test_one_walk_for_a_meal_and_its_dessert_and_another_for_dinner(self):
        self.calendar()
        self.run_until(utc(20), meals=[(utc(12), utc(12)), (utc(12, 25), utc(12, 25)), (utc(18), utc(18))])
        self.assertEqual([t for t, *_ in self.sent("walk")], ["2026-12-08T12:15:00.000Z", "2026-12-08T18:15:00.000Z"])


LUNCH = [{"name": "lunch", "start": "12:00", "end": "14:00"}]


class MealPromptGapTests(CalendarDay):
    """Lunch is 12:00-14:00; with nothing logged its prompt normally goes at 13:00, halfway."""

    def setUp(self):
        super().setUp()
        self.api.ok("PUT", "/settings/meal-windows", {"windows": LUNCH, "zone": "UTC"})

    def test_a_prompt_due_in_a_meeting_waits_for_the_first_gap_in_the_window(self):
        self.calendar((utc(12, 30), utc(13, 40)))
        self.run_until(utc(15))
        self.assertEqual([t for t, *_ in self.sent("meal_prompt")], ["2026-12-08T13:40:00.000Z"])

    def test_a_gap_too_short_to_eat_in_is_skipped(self):
        # 13:00 is only 10 minutes before the next meeting; 13:20 leaves 25.
        self.calendar((utc(13, 10), utc(13, 20)), (utc(13, 45), utc(15)))
        self.run_until(utc(15))
        self.assertEqual([t for t, *_ in self.sent("meal_prompt")], ["2026-12-08T13:20:00.000Z"])

    def test_with_no_gap_in_the_window_it_goes_at_its_usual_time(self):
        self.calendar((utc(11), utc(13, 20)), (utc(13, 30), utc(14, 30)))
        self.run_until(utc(15))
        self.assertEqual([t for t, *_ in self.sent("meal_prompt")], ["2026-12-08T13:00:00.000Z"])

    def test_meetings_from_halfway_to_the_end_bring_it_forward_to_the_last_gap_before_them(self):
        # Free until 12:45, then meetings to 14:00: at 12:30, the last moment that leaves 15 minutes.
        self.calendar((utc(12, 45), utc(14)))
        self.run_until(utc(15))
        self.assertEqual([t for t, *_ in self.sent("meal_prompt")], ["2026-12-08T12:30:00.000Z"])

    def test_a_free_lunchtime_or_no_calendar_keeps_the_usual_time(self):
        self.calendar((utc(9), utc(10)))
        self.run_until(utc(15))
        self.assertEqual([t for t, *_ in self.sent("meal_prompt")], ["2026-12-08T13:00:00.000Z"])

    def test_a_meal_logged_while_the_prompt_waits_means_no_prompt(self):
        self.calendar((utc(12, 30), utc(13, 40)))
        self.run_until(utc(15), meals=[(utc(13, 35), utc(13, 35))])
        self.assertEqual(self.sent("meal_prompt"), [])


if __name__ == "__main__":
    unittest.main()
