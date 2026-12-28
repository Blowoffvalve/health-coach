"""The "have you eaten?" prompt: the user's usual meal windows, one prompt per window when nothing is logged in it."""
import base64
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import Server, Stream

# 11:00 in UTC, the phone's zone until it uploads.
LATE_MORNING = datetime(2026, 12, 8, 11, 0, tzinfo=timezone.utc)

WINDOWS = [{"name": "breakfast", "start": "07:00", "end": "09:00"},
           {"name": "lunch", "start": "12:00", "end": "14:00"},
           {"name": "dinner", "start": "18:00", "end": "20:00"}]


class MealWindowSettingsTests(unittest.TestCase):
    def test_no_windows_before_onboarding(self):
        with Server() as s:
            token = s.pair()
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token),
                             (200, {"windows": None, "current": None, "history_days": 0, "eaten_days": 0}))

    def test_windows_are_stored_and_read_back_in_time_order(self):
        with Server() as s:
            token = s.pair()
            # Until there is meal history to learn from, prompts use them as they are.
            halfway = ["08:00", "13:00", "19:00"]
            settings = {"windows": WINDOWS, "current": [{**w, "ask": ask, "learned": False, "from_glucose": False}
                                                        for w, ask in zip(WINDOWS, halfway)],
                        "history_days": 0, "eaten_days": 0}
            status, body = s.call("PUT", "/settings/meal-windows", {"windows": list(reversed(WINDOWS))}, token=token)
            self.assertEqual((status, body), (200, settings))
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token), (200, settings))
            # Saving again replaces them all.
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS[1:2]}, token=token)
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1]["windows"], WINDOWS[1:2])

    def test_no_windows_at_all_is_a_choice(self):
        with Server() as s:
            token = s.pair()
            self.assertEqual(s.call("PUT", "/settings/meal-windows", {"windows": []}, token=token),
                             (200, {"windows": [], "current": [], "history_days": 0, "eaten_days": 0}))

    def test_bad_windows_are_refused_and_nothing_changes(self):
        bad = [
            None,
            "lunch",
            [{"name": "lunch", "start": "12:00"}],
            [{"name": "", "start": "12:00", "end": "13:00"}],
            [{"name": "x" * 31, "start": "12:00", "end": "13:00"}],
            [{"name": "lunch", "start": "noon", "end": "13:00"}],
            [{"name": "lunch", "start": "24:00", "end": "13:00"}],
            [{"name": "lunch", "start": "12:7", "end": "13:00"}],
            [{"name": "lunch", "start": "13:00", "end": "12:00"}],  # backwards, or across midnight
            [{"name": "lunch", "start": "12:00", "end": "12:00"}],
            [{"name": "lunch", "start": "12:00", "end": "14:00"}, {"name": "Lunch", "start": "15:00", "end": "16:00"}],
            [{"name": "lunch", "start": "12:00", "end": "14:00"}, {"name": "snack", "start": "13:30", "end": "15:00"}],
            [{"name": f"m{n}", "start": f"{n:02d}:00", "end": f"{n:02d}:30"} for n in range(9)],
        ]
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            for windows in bad:
                with self.subTest(windows):
                    self.assertEqual(s.call("PUT", "/settings/meal-windows", {"windows": windows}, token=token)[0], 400)
            self.assertEqual(s.call("GET", "/settings/meal-windows", token=token)[1]["windows"], WINDOWS)


PHOTO = base64.b64encode(b"\xff\xd8 not really a jpeg").decode()


def log_meal(s, token, zone="UTC", time=None):
    """Logs a meal like the app does: now, or at `time` (an aware datetime)."""
    body = {"photo": PHOTO, "mime": "image/jpeg", "zone": zone, **({"time": time.isoformat()} if time else {})}
    status, answer = s.call("POST", "/meals", body, token=token)
    assert status == 200, (status, answer)
    return answer["meal"]


def prompts(s, token, zone="UTC"):
    return [m for m in s.call("GET", f"/notifications?zone={zone}", token=token)[1]["notifications"]
            if m["kind"] == "meal_prompt"]


class MealPromptTests(unittest.TestCase):
    def test_one_prompt_partway_through_a_window_with_nothing_logged_and_it_opens_the_camera(self):
        with Server(start=LATE_MORNING) as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            with Stream(s, token) as stream:
                stream.backlog()
                s.clock.advance(hours=1)  # 12:00: lunch has only just started
                s.coach.tick()
                s.clock.advance(minutes=59)
                s.coach.tick()
                self.assertEqual(prompts(s, token), [])
                s.clock.advance(minutes=1)  # 13:00, halfway through lunch
                s.coach.tick()
                message = stream.message()
            self.assertEqual(message["kind"], "meal_prompt")
            self.assertEqual(message["screen"], "camera")

    def test_only_one_prompt_per_window(self):
        with Server(start=LATE_MORNING) as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            s.clock.advance(hours=2)
            for _ in range(60):  # every minute from 13:00 to the end of lunch
                s.coach.tick()
                s.clock.advance(minutes=1)
            self.assertEqual(len(prompts(s, token)), 1)

    def test_each_window_gets_its_own_prompt_each_day(self):
        with Server(start=LATE_MORNING) as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            for _ in range(24 * 4):  # every 15 minutes until 11:00 the next day
                s.coach.tick()
                s.clock.advance(minutes=15)
            # Lunch and dinner on the 8th (breakfast had passed), then breakfast on the 9th.
            sent = [m["time"][:16] for day in ("2026-12-08", "2026-12-09")
                    for m in s.call("GET", f"/notifications?zone=UTC&date={day}", token=token)[1]["notifications"]]
            self.assertEqual(sent, ["2026-12-08T13:00", "2026-12-08T19:00", "2026-12-09T08:00"])

    def test_no_prompt_outside_a_window_or_before_onboarding(self):
        with Server(start=LATE_MORNING) as s:
            token = s.pair()
            s.clock.advance(hours=2)  # 13:00, but no windows set
            s.coach.tick()
            s.call("PUT", "/settings/meal-windows", {"windows": []}, token=token)
            s.coach.tick()
            self.assertEqual(prompts(s, token), [])


class SuppressionTests(unittest.TestCase):
    def lunch_prompts_after(self, logging, zone="UTC"):
        """Sets the usual windows at 11:00, runs `logging(server, token)`, then ticks through lunch: the prompts."""
        with Server(start=LATE_MORNING) as s:
            token = s.pair()
            s.call("POST", "/samples", {"zone": zone, "samples": []}, token=token)
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            logging(s, token)
            while s.clock.now < LATE_MORNING + timedelta(hours=3):  # to 14:00
                s.coach.tick()
                s.clock.advance(minutes=5)
            return prompts(s, token, zone)

    def test_a_meal_logged_in_the_window_before_the_prompt_suppresses_it(self):
        def lunch_at_half_twelve(s, token):
            s.clock.advance(minutes=90)
            log_meal(s, token)
        self.assertEqual(self.lunch_prompts_after(lunch_at_half_twelve), [])

    def test_a_meal_logged_later_but_eaten_in_the_window_suppresses_it(self):
        def lunch_logged_at_quarter_to_one(s, token):
            s.clock.advance(minutes=105)
            log_meal(s, token, time=datetime(2026, 12, 8, 12, 10, tzinfo=timezone.utc))
        self.assertEqual(self.lunch_prompts_after(lunch_logged_at_quarter_to_one), [])

    def test_a_meal_from_another_window_doesnt_count(self):
        def breakfast_only(s, token):
            log_meal(s, token, time=datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc))
        self.assertEqual(len(self.lunch_prompts_after(breakfast_only)), 1)

    def test_a_meal_from_the_same_window_yesterday_doesnt_count(self):
        def lunch_yesterday(s, token):
            log_meal(s, token, time=datetime(2026, 12, 7, 12, 30, tzinfo=timezone.utc))
        self.assertEqual(len(self.lunch_prompts_after(lunch_yesterday)), 1)

    def test_a_deleted_meal_doesnt_count(self):
        def logged_then_deleted(s, token):
            s.clock.advance(minutes=90)
            meal = log_meal(s, token)
            s.call("DELETE", f"/meals/{meal['id']}", token=token)
        self.assertEqual(len(self.lunch_prompts_after(logged_then_deleted)), 1)

    def test_windows_are_in_the_phones_own_zone(self):
        # 11:00 UTC is 05:00 in Chicago: Chicago's lunch is hours away, so ticking to 14:00 UTC sends nothing...
        self.assertEqual(self.lunch_prompts_after(lambda s, token: None, zone="America/Chicago"), [])
        # ...and a meal at 12:30 Chicago time counts for Chicago's lunch.
        with Server(start=datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)) as s:
            token = s.pair()
            s.call("POST", "/samples", {"zone": "America/Chicago", "samples": []}, token=token)
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            s.clock.advance(minutes=30)
            log_meal(s, token, zone="America/Chicago")
            s.clock.advance(minutes=30)  # 13:00 in Chicago
            s.coach.tick()
            self.assertEqual(prompts(s, token, "America/Chicago"), [])

    def test_windows_follow_the_zone_sent_with_them_before_any_sync(self):
        # Onboarding can finish before Health Connect first syncs. 13:00 UTC is lunch's halfway in UTC but 07:00 in
        # Chicago, where breakfast's halfway is an hour off.
        with Server(start=datetime(2026, 12, 8, 13, 0, tzinfo=timezone.utc)) as s:
            token = s.pair()
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS, "zone": "America/Chicago"}, token=token)
            s.coach.tick()
            self.assertEqual(prompts(s, token, "America/Chicago"), [])
            s.clock.advance(hours=1)
            s.coach.tick()
            self.assertEqual([m["time"] for m in prompts(s, token, "America/Chicago")], ["2026-12-08T14:00:00.000Z"])

    def test_a_meal_counts_by_the_clock_where_it_was_eaten(self):
        # Lunch at 12:30 in New York, then the phone flies to Chicago (11:30 there). Lunch is done: no prompt.
        with Server(start=datetime(2026, 12, 8, 17, 30, tzinfo=timezone.utc)) as s:
            token = s.pair()
            s.call("POST", "/samples", {"zone": "America/New_York", "samples": []}, token=token)
            s.call("PUT", "/settings/meal-windows", {"windows": WINDOWS}, token=token)
            log_meal(s, token, zone="America/New_York")
            s.call("POST", "/samples", {"zone": "America/Chicago", "samples": []}, token=token)
            s.clock.advance(hours=1, minutes=30)  # 13:00 in Chicago
            s.coach.tick()
            self.assertEqual(prompts(s, token, "America/Chicago"), [])


if __name__ == "__main__":
    unittest.main()
