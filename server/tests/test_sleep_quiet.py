"""Quiet while asleep: no notifications inside a Fitbit sleep session, or inside the user's set sleep window with no
recent steps. Time-bound prompts suppressed while asleep are dropped; summaries wait until the user wakes."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import PHONE, Server, sample, steps
from tests.test_notifications import Rules, prompt

SLEEP = {"bedtime": "23:00", "wake": "07:00"}


class SleepSettingsTests(unittest.TestCase):
    def test_no_sleep_times_before_onboarding(self):
        with Server() as s:
            token = s.pair()
            self.assertEqual(s.call("GET", "/settings/sleep", token=token), (200, {"bedtime": None, "wake": None, "wind_down_check": None, "has_watch": False}))

    def test_bedtime_and_wake_are_stored_and_read_back(self):
        with Server() as s:
            token = s.pair()
            stored = {**SLEEP, "wind_down_check": None}
            self.assertEqual(s.call("PUT", "/settings/sleep", SLEEP, token=token), (200, stored))
            self.assertEqual(s.call("GET", "/settings/sleep", token=token), (200, {**stored, "has_watch": False}))
            # A night owl's window that doesn't cross midnight is fine too.
            late = {"bedtime": "01:30", "wake": "09:00"}
            self.assertEqual(s.call("PUT", "/settings/sleep", late, token=token), (200, {**late, "wind_down_check": None}))

    def test_bad_sleep_times_are_refused_and_nothing_changes(self):
        bad = [{}, {"bedtime": "23:00"}, {"bedtime": "11pm", "wake": "07:00"}, {"bedtime": "23:00", "wake": "24:00"},
               {"bedtime": "07:00", "wake": "07:00"}, {"bedtime": None, "wake": "07:00"}]
        with Server() as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", SLEEP, token=token)
            for body in bad:
                with self.subTest(body):
                    self.assertEqual(s.call("PUT", "/settings/sleep", body, token=token)[0], 400)
            self.assertEqual(s.call("GET", "/settings/sleep", token=token)[1], {**SLEEP, "wind_down_check": None, "has_watch": False})


# 02:00 UTC, the phone's zone until it uploads: the middle of the set night.
NIGHT = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)


def sent(s, token):
    """What reached the phone from 7 to 9 December (UTC days), oldest first, as (kind, title)."""
    out = []
    for day in ("2026-12-07", "2026-12-08", "2026-12-09"):
        out += [(m["kind"], m["title"])
                for m in s.call("GET", f"/notifications?zone=UTC&date={day}", token=token)[1]["notifications"]]
    return out


def upload(s, token, *records):
    status, body = s.call("POST", "/samples", {"zone": "UTC", "samples": list(records)}, token=token)
    assert status == 200, (status, body)


class SetSleepWindowTests(unittest.TestCase):
    def test_nothing_goes_out_in_the_set_window_without_recent_steps(self):
        rules = Rules()
        with Server(start=NIGHT, rules=[rules]) as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", SLEEP, token=token)
            rules.proposals = [prompt("walk", "walk:night", "A short walk?")]
            # A few steps at bedtime and a trip to the bathroom don't count as being up.
            upload(s, token, steps("bed", NIGHT - timedelta(hours=3), 400),
                   steps("loo", NIGHT - timedelta(minutes=20), 40))
            s.coach.tick()
            self.assertEqual(sent(s, token), [])

    def test_recent_steps_in_the_window_mean_the_user_is_up(self):
        rules = Rules()
        with Server(start=NIGHT, rules=[rules]) as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", SLEEP, token=token)
            # Up and about half an hour ago: Fitbit steps reach the server up to ~40 min late, so they still count.
            upload(s, token, steps("up", NIGHT - timedelta(minutes=40), 600))
            rules.proposals = [prompt("walk", "walk:night", "A short walk?")]
            s.coach.tick()
            self.assertEqual(sent(s, token), [("walk", "A short walk?")])

    def test_outside_the_window_or_before_onboarding_notifications_flow(self):
        rules = Rules()
        with Server(start=NIGHT, rules=[rules]) as s:
            token = s.pair()
            rules.proposals = [prompt("walk", "walk:1", "One")]
            s.coach.tick()  # no sleep times set: nothing to be quiet for
            s.call("PUT", "/settings/sleep", SLEEP, token=token)
            s.clock.advance(hours=5)  # 07:00, the set wake time
            rules.proposals = [prompt("walk", "walk:2", "Two")]
            s.coach.tick()
            self.assertEqual(sent(s, token), [("walk", "One"), ("walk", "Two")])

    def test_a_window_that_doesnt_cross_midnight(self):
        rules = Rules()
        with Server(start=NIGHT, rules=[rules]) as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", {"bedtime": "01:30", "wake": "09:00"}, token=token)
            rules.proposals = [prompt("walk", "walk:1", "One")]
            s.coach.tick()  # 02:00
            s.clock.advance(hours=7)  # 09:00
            rules.proposals = [prompt("walk", "walk:2", "Two")]
            s.coach.tick()
            self.assertEqual(sent(s, token), [("walk", "Two")])

    def test_the_window_is_in_the_phones_zone(self):
        rules = Rules()
        # 02:00 UTC is 20:00 in Chicago: awake there.
        with Server(start=NIGHT, rules=[rules]) as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "America/Chicago"}, token=token)
            rules.proposals = [prompt("walk", "walk:1", "One")]
            s.coach.tick()
            listed = s.call("GET", "/notifications?zone=America/Chicago", token=token)[1]["notifications"]
            self.assertEqual(len(listed), 1)


# 10:00 UTC: well outside the set night, so only the sleep-session rule can make the user asleep.
MORNING = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)


def session(record_id, start, end):
    return sample("sleep", record_id, start, end, offset=0, stages=[])


class SleepSessionTests(unittest.TestCase):
    def walk_sent(self, records, proposal_at):
        """Uploads `records` at MORNING, then at `proposal_at` a rule proposes a walk: was it sent?"""
        rules = Rules()
        with Server(start=MORNING, rules=[rules]) as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", SLEEP, token=token)
            upload(s, token, *records)
            s.clock.now = proposal_at
            rules.proposals = [prompt("walk", "walk:x", "A short walk?")]
            s.coach.tick()
            return bool(sent(s, token))

    def test_nothing_goes_out_inside_a_sleep_session(self):
        # A nap the phone has already synced while it runs (Fitbit usually sends it after; this is the plain rule).
        self.assertFalse(self.walk_sent([session("nap", MORNING - timedelta(minutes=30), MORNING + timedelta(hours=1))],
                                         MORNING + timedelta(minutes=10)))

    def test_a_session_that_lands_late_keeps_things_quiet_until_the_user_is_up(self):
        # Slept in past the set 07:00 until 09:40; Fitbit sends the session up to 35 min after it ends. A night comes
        # in pieces, the next up to 1-2 h later, so without steps the user may well still be asleep.
        night = session("night", MORNING - timedelta(hours=9), MORNING - timedelta(minutes=20))
        self.assertFalse(self.walk_sent([night], MORNING))
        self.assertFalse(self.walk_sent([night], MORNING + timedelta(minutes=80)))
        # Once steps show the user up and about, notifications flow...
        up = steps("up", MORNING - timedelta(minutes=10), 300, source=PHONE)
        self.assertTrue(self.walk_sent([night, up], MORNING + timedelta(minutes=65)))
        # ...but not until no new piece has arrived for ~45 min: a piece can land 35 min after its end, so that's
        # 80 min after the end, steps or no steps.
        self.assertFalse(self.walk_sent([night, up], MORNING + timedelta(minutes=55)))
        # And a user who never walks isn't taken for asleep all day: 2 h after the session, it's over.
        self.assertTrue(self.walk_sent([night], MORNING + timedelta(hours=2)))

    def test_a_session_landing_late_quiets_a_server_that_thought_the_user_was_up(self):
        # Sleeping in past the set night: at 07:30 nothing says asleep yet, so a walk goes out. The session (02:00 to
        # 08:00) lands at 08:20; from then on prompts are dropped, until steps show the user up.
        rules = Rules()
        with Server(start=datetime(2026, 12, 8, 7, 30, tzinfo=timezone.utc), rules=[rules]) as s:
            token = s.pair()
            s.call("PUT", "/settings/sleep", SLEEP, token=token)
            rules.proposals = [prompt("walk", "walk:1", "One")]
            s.coach.tick()
            s.clock.advance(minutes=50)  # 08:20
            rules.proposals = [prompt("walk", "walk:2", "Two")]
            upload(s, token, session("night", datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc),
                                     datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)))
            s.clock.advance(minutes=70)  # 09:30, still no steps
            s.coach.tick()
            upload(s, token, steps("up", datetime(2026, 12, 8, 9, 25, tzinfo=timezone.utc), 400, source=PHONE))
            s.clock.advance(minutes=15)  # 09:45: up, and past the wait for another piece
            # walk:2 was dropped while asleep: still proposed, it doesn't go out now.
            rules.proposals = [prompt("walk", "walk:2", "Two"), prompt("walk", "walk:3", "Three")]
            s.coach.tick()
            self.assertEqual(sent(s, token), [("walk", "One"), ("walk", "Three")])

    def test_a_session_rewritten_hours_later_doesnt_bring_back_the_quiet(self):
        # Fitbit rewrites the night's record hours later; the upload replaces it but the night is long over.
        night = session("night", MORNING - timedelta(hours=9), MORNING - timedelta(hours=3))
        self.assertTrue(self.walk_sent([night], MORNING))


class DropOrDeferTests(unittest.TestCase):
    """06:45, the set night ends at 07:00. Rules propose while the user sleeps; then the night ends."""

    def setUp(self):
        self.rules = Rules()
        self.s = self.enterContext(Server(start=datetime(2026, 12, 8, 6, 45, tzinfo=timezone.utc), rules=[self.rules]))
        self.token = self.s.pair()
        self.s.call("PUT", "/settings/sleep", SLEEP, token=self.token)

    def tick_every_minute(self, until):
        while self.s.clock.now < until:
            self.s.coach.tick()
            self.s.clock.advance(minutes=1)

    def test_a_time_bound_prompt_suppressed_while_asleep_is_dropped(self):
        # Its rule still proposes it after waking: it doesn't go out late.
        self.rules.proposals = [prompt("walk", "walk:x", "A short walk?"), prompt("meal_prompt", "meal:x", "Eaten?")]
        self.tick_every_minute(datetime(2026, 12, 8, 7, 30, tzinfo=timezone.utc))
        self.assertEqual(sent(self.s, self.token), [])

    def test_a_summary_waits_until_wake_even_if_its_rule_proposed_it_only_once(self):
        self.rules.proposals = [prompt("summary", "summary:2026-12-08", "Your night", screen="home")]
        self.s.coach.tick()
        self.rules.proposals = []
        self.tick_every_minute(datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc))
        self.assertEqual(sent(self.s, self.token), [])
        self.tick_every_minute(datetime(2026, 12, 8, 7, 30, tzinfo=timezone.utc))
        listed = self.s.call("GET", "/notifications?zone=UTC", token=self.token)[1]["notifications"]
        # Sent once, at wake, stamped with when it went out.
        self.assertEqual([(m["kind"], m["title"], m["time"]) for m in listed],
                         [("summary", "Your night", "2026-12-08T07:00:00.000Z")])

    def test_a_summary_held_overnight_still_counts_under_the_cap(self):
        self.rules.proposals = [prompt("summary", "summary:2026-12-08", "Your night", screen="home")]
        self.s.coach.tick()
        self.s.clock.advance(minutes=15)  # 07:00, awake
        # Ten prompts outrank the summary: it stays held rather than lost, and goes out once there's room tomorrow.
        self.rules.proposals = [prompt("walk", f"walk:{n}", f"Walk {n}") for n in range(10)]
        self.s.coach.tick()
        self.assertEqual(len(sent(self.s, self.token)), 10)
        self.assertNotIn(("summary", "Your night"), sent(self.s, self.token))
        self.rules.proposals = []
        self.s.clock.now = datetime(2026, 12, 9, 0, 1, tzinfo=timezone.utc)  # a new day, and not yet bedtime
        self.s.call("PUT", "/settings/sleep", {"bedtime": "23:30", "wake": "00:00"}, token=self.token)
        self.s.coach.tick()
        self.assertIn(("summary", "Your night"), sent(self.s, self.token))

    def test_a_held_summary_past_its_lifetime_is_not_sent(self):
        self.rules.proposals = [prompt("summary", "summary:2026-12-08", "Your night", screen="home")]
        self.s.coach.tick()
        self.rules.proposals = []
        # Asleep for over a day by the window's reckoning (no steps, the window stretched to cover it).
        self.s.call("PUT", "/settings/sleep", {"bedtime": "06:00", "wake": "05:59"}, token=self.token)
        self.s.clock.advance(hours=25)
        self.s.call("PUT", "/settings/sleep", SLEEP, token=self.token)  # 07:45 the next day: awake
        self.s.coach.tick()
        self.assertEqual(sent(self.s, self.token), [])


class MealPromptWhileAsleepTests(unittest.TestCase):
    def test_a_breakfast_prompt_due_while_asleep_is_dropped_not_sent_on_waking(self):
        # Breakfast 06:00-08:00 asks at 07:00; the set night ends at 07:30. Waking at 07:30 with breakfast still
        # under way, there's no "have you eaten?": it was due while asleep.
        with Server(start=datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)) as s:
            token = s.pair()
            breakfast = [{"name": "breakfast", "start": "06:00", "end": "08:00"}]
            s.call("PUT", "/settings/meal-windows", {"windows": breakfast}, token=token)
            s.call("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:30"}, token=token)
            while s.clock.now < datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc):
                s.coach.tick()
                s.clock.advance(minutes=5)
            self.assertEqual(sent(s, token), [])


if __name__ == "__main__":
    unittest.main()
