"""The weekly weigh-in: weights the user types in, and a prompt for one after they wake, once a week (issue #48)."""
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import FITBIT, PHONE, Server, sample, steps
from tests.test_sleep_quiet import SLEEP, session, upload
from tests.test_meals import CST, MAN, Api


class Weights(Api):
    def weigh(self, kg, zone="America/Chicago", **fields):
        return self.ok("POST", "/weights", {"weight_kg": kg, "zone": zone, **fields})


class WeightEntryTests(unittest.TestCase):
    def test_a_weight_is_stored_with_its_time_and_offset(self):
        # 15:00 UTC is 09:00 in Chicago.
        with Server() as s:
            api = Weights(self, s)
            logged = api.weigh(88.4)
            self.assertEqual(logged["weight"], {"id": logged["weight"]["id"], "weight_kg": 88.4,
                                                "time": "2026-12-08T09:00:00-06:00", "source": None})
            self.assertEqual(api.ok("GET", "/weights")["weights"], [logged["weight"]])

    def test_the_latest_weight_becomes_the_profiles_and_the_budget_fallback_uses_it(self):
        # MAN at 90 kg burns 2226 kcal/day by the profile estimate: target 1726. At 80 kg, BMR 1755 x 1.2 = 2106: 1606.
        with Server() as s:
            api = Weights(self, s)
            api.ok("PUT", "/profile", MAN)
            self.assertEqual(api.ok("GET", "/today?zone=America/Chicago")["budget"]["target"], 1726)
            logged = api.weigh(80)
            self.assertEqual((logged["budget"]["basis"], logged["budget"]["target"]), ("profile", 1606))
            self.assertEqual(api.ok("GET", "/profile")["weight_kg"], 80)
            self.assertEqual(api.ok("GET", "/today?zone=America/Chicago")["budget"]["target"], 1606)

    def test_a_weight_logged_late_for_an_earlier_time_doesnt_replace_a_newer_one(self):
        with Server() as s:
            api = Weights(self, s)
            api.ok("PUT", "/profile", MAN)
            api.weigh(80)
            api.weigh(85, time=datetime(2026, 12, 7, 8, 0, tzinfo=CST).isoformat())  # yesterday's, typed in today
            self.assertEqual(api.ok("GET", "/profile")["weight_kg"], 80)
            # The 90 kg given with the profile is a weight like any other.
            self.assertEqual([w["weight_kg"] for w in api.ok("GET", "/weights")["weights"]], [85, 90, 80])

    def test_a_weight_that_waited_on_the_phone_is_stored_once_at_its_own_time_under_a_newer_one(self):
        with Server() as s:
            api = Weights(self, s)
            api.weigh(80)
            # Typed in on a plane an hour ago; the phone has landed since, and sends it twice as the first answer got lost.
            late = {"id": "3f2a-late", "time": "2026-12-08T14:00:00+00:00"}
            api.weigh(85, zone="America/New_York", **late)
            self.assertEqual(api.weigh(85, zone="America/New_York", **late)["weight"]["time"], late["time"])
            self.assertEqual([w["weight_kg"] for w in api.ok("GET", "/weights")["weights"]], [85, 80])

    def test_a_weight_before_the_profile_is_set_doesnt_stop_onboarding_setting_one(self):
        with Server() as s:
            api = Weights(self, s)
            api.weigh(80)
            self.assertIsNone(api.ok("GET", "/profile")["weight_kg"])
            api.ok("PUT", "/profile", MAN)
            self.assertEqual(api.ok("GET", "/profile")["weight_kg"], 90)

    def test_a_retried_upload_with_the_phones_id_is_stored_once(self):
        with Server() as s:
            api = Weights(self, s)
            first = api.weigh(80, id="3f2a-retry")
            self.assertEqual(api.weigh(80, id="3f2a-retry")["weight"], first["weight"])
            self.assertEqual(len(api.ok("GET", "/weights")["weights"]), 1)

    def test_bad_weights_are_refused_and_nothing_is_stored(self):
        bad = [{}, {"weight_kg": "80"}, {"weight_kg": True}, {"weight_kg": 20}, {"weight_kg": 400},
               {"weight_kg": 80, "time": "this morning"}, {"weight_kg": 80, "time": "2026-12-08T08:00:00"},
               {"weight_kg": 80, "time": "2026-12-08T11:00:00-06:00"},  # two hours from now
               {"weight_kg": 80, "id": "not/an id"}, {"weight_kg": 80, "zone": "Mars/Olympus"}]
        with Server() as s:
            api = Weights(self, s)
            for body in bad:
                with self.subTest(body):
                    self.assertEqual(s.call("POST", "/weights", body, token=api.token)[0], 400)
            self.assertEqual(api.ok("GET", "/weights")["weights"], [])
            self.assertEqual(s.call("GET", "/weights?days=0", token=api.token)[0], 400)


class SyncedWeightTests(unittest.TestCase):
    """Weights a scale or watch sends through Health Connect (#165), next to those typed in. The server starts at 09:00 in Chicago."""

    def setUp(self):
        self.s = self.enterContext(Server())
        self.app = Weights(self, self.s)

    def sync(self, *records, deleted=()):
        self.app.ok("POST", "/samples", {"samples": list(records), "deleted": list(deleted)})

    def scale(self, key, kg, hour=8, day=8):
        return sample("weight", key, datetime(2026, 12, day, hour, tzinfo=CST), kg=kg)

    def weights(self):
        return [(w["weight_kg"], w["source"]) for w in self.app.ok("GET", "/weights")["weights"]]

    def current(self):
        return self.app.ok("GET", "/profile")["weight_kg"]

    def target(self):
        return self.app.ok("GET", "/today?zone=America/Chicago")["budget"]["target"]

    def test_one_from_a_scale_is_the_current_weight_and_changes_the_budget(self):
        self.app.ok("PUT", "/profile", MAN)
        self.assertEqual(self.target(), 1726)
        self.s.clock.advance(hours=2)
        self.sync(self.scale("w1", 80, hour=10))
        self.assertEqual((self.current(), self.target()), (80, 1606))

    def test_typed_and_synced_are_both_kept_and_the_newest_counts(self):
        self.app.ok("PUT", "/profile", MAN)
        self.sync(self.scale("w1", 80))
        self.assertEqual(self.current(), 90)
        self.assertEqual(self.weights(), [(80, FITBIT), (90, None)])

    def test_it_keeps_the_time_where_it_was_measured(self):
        self.sync(self.scale("w1", 80))
        self.assertEqual(self.app.ok("GET", "/weights")["weights"],
                         [{"id": "w1", "weight_kg": 80, "time": "2026-12-08T08:00:00-06:00", "source": FITBIT}])

    def test_corrected_or_deleted_there_it_changes_here_and_typed_ones_stay(self):
        self.app.ok("PUT", "/profile", MAN)
        typed = self.app.weigh(85, id="typed", time=datetime(2026, 12, 7, 8, tzinfo=CST).isoformat())["weight"]
        self.sync(self.scale("w1", 80, day=6))
        self.sync(self.scale("w1", 81, day=6))
        self.assertEqual(self.weights(), [(81, FITBIT), (85, None), (90, None)])
        self.sync(deleted=["w1", typed["id"]])
        self.assertEqual(self.weights(), [(85, None), (90, None)])

    def test_deleting_the_newest_brings_back_the_one_before(self):
        self.app.ok("PUT", "/profile", MAN)
        self.s.clock.advance(hours=2)
        self.sync(self.scale("w1", 80, hour=10))
        self.sync(deleted=["w1"])
        self.assertEqual((self.current(), self.target()), (90, 1726))

    def test_deleting_the_only_weight_there_is_asks_for_the_profile_again(self):
        # The profile was saved with the scale's weight filled in, so none was typed.
        self.sync(self.scale("w1", 80))
        self.app.ok("PUT", "/profile", {**MAN, "weight_kg": 80})
        self.sync(deleted=["w1"])
        self.assertIsNone(self.target())
        self.assertEqual(self.app.ok("GET", "/profile"), {"sex": None, "age": None, "height_cm": None, "weight_kg": None})
        self.app.weigh(81)
        self.assertEqual(self.app.ok("GET", "/profile"), {"sex": "male", "age": 35, "height_cm": 180, "weight_kg": 81})

    def test_what_cant_be_the_owners_weight_doesnt_count_and_stops_nothing(self):
        # A bag on the scale, and a scale whose clock is ahead. Refusing them would stop every upload after them.
        self.app.ok("PUT", "/profile", MAN)
        self.s.clock.advance(hours=2)
        self.sync(self.scale("bag", 12, hour=10), self.scale("ahead", 70, day=20), steps("s", utc(10), 100))
        self.assertEqual(self.current(), 90)
        self.assertEqual(self.weights(), [(90, None)])
        self.assertEqual(len(self.app.ok("GET", "/samples?type=weight")["samples"]), 2)

    def test_saving_the_profile_with_a_synced_weight_types_none_in(self):
        self.app.ok("PUT", "/profile", MAN)
        self.s.clock.advance(hours=2)
        self.sync(self.scale("w1", 80.1, hour=10))
        self.app.ok("PUT", "/profile", {**MAN, "height_cm": 181, "weight_kg": 80.1})
        self.assertEqual(self.weights(), [(90, None), (80.1, FITBIT)])


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


class WeighInPromptTests(unittest.TestCase):
    """The phone's zone is UTC (it uploads with zone UTC), so local times are the UTC ones."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(5)))
        self.app = Weights(self, self.s)
        self.token = self.app.token

    def weigh_ins(self):
        """Weigh-in prompts sent, over every day, as (time sent, title, screen)."""
        out = []
        for day in ("2026-12-08", "2026-12-09", "2026-12-10"):
            out += [(m["time"], m["title"], m["screen"]) for m in self.s.call(
                "GET", f"/notifications?zone=UTC&date={day}", token=self.token)[1]["notifications"]
                    if m["kind"] == "weigh_in"]
        return out

    def run_until(self, until, uploads=()):
        """Ticks every 5 min up to `until`, uploading each (at, records) as the clock passes `at`."""
        pending = sorted(uploads, key=lambda u: u[0])
        while self.s.clock.now < until:
            while pending and pending[0][0] <= self.s.clock.now:
                upload(self.s, self.token, *pending.pop(0)[1])
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)

    def test_a_weight_from_a_scale_answers_the_weeks_weigh_in(self):
        night = [session("night", utc(23, day=7), utc(6, 30)), steps("up", utc(6, 40), 300, source=PHONE, offset=0)]
        self.run_until(utc(11), [(utc(6), [sample("weight", "w", utc(8, day=3), offset=0, kg=80)]), (utc(7), night)])
        self.assertEqual(self.weigh_ins(), [])

    def test_waking_from_a_nights_sleep_sends_one_weigh_in_that_opens_weight_entry(self):
        # No set sleep times: only the session can say the user woke. The night ends at 06:30 and lands at 07:00,
        # with steps since: up, so at once.
        night = session("night", utc(23, day=7), utc(6, 30))
        up = steps("up", utc(6, 40), 300, source=PHONE, offset=0)
        self.run_until(utc(11), [(utc(7), [night, up])])
        self.assertEqual(self.weigh_ins(), [("2026-12-08T07:00:00.000Z", "Weekly weigh-in", "weight")])

    def test_without_a_session_yet_the_first_steps_after_the_set_wake_time_send_it(self):
        # Fitbit hasn't sent the night yet. A trip to the bathroom at 06:30 is before the set 07:00 wake: no prompt.
        # The phone uploads 07:20-07:35 steps at 07:35, and that upload's tick sends the weigh-in.
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.run_until(utc(10), [(utc(6, 45), [steps("loo", utc(6, 30), 400, offset=0)]),
                                 (utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)])])
        self.assertEqual(self.weigh_ins(), [("2026-12-08T07:35:00.000Z", "Weekly weigh-in", "weight")])

    def test_no_weigh_in_without_signs_of_waking_or_long_after_them(self):
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        # No steps all morning; then, first steps over 4 h after the set wake time: not the morning any more.
        self.run_until(utc(16), [(utc(11, 15), [steps("late", utc(11), 400, offset=0)])])
        self.assertEqual(self.weigh_ins(), [])

    def test_a_nap_is_not_waking_up_for_the_day(self):
        nap = session("nap", utc(13), utc(14, 30))
        self.run_until(utc(18), [(utc(14, 45), [nap, steps("up", utc(14, 35), 300, offset=0)])])
        self.assertEqual(self.weigh_ins(), [])

    def test_until_a_weight_is_logged_once_a_day_even_when_the_night_lands_after_the_fallback_sent_it(self):
        # Day 1: steps after 07:00 send it at 07:35; the night's session landing at 08:30 doesn't send another.
        # Day 2: still no weight logged, so the night and steps send that day's, at the set wake time.
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.run_until(utc(12), [(utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)]),
                                 (utc(8, 30), [session("night1", utc(23, day=7), utc(7, 10))])])
        self.run_until(utc(12, day=9), [(utc(6, 50, day=9), [session("night2", utc(23), utc(6, 15, day=9)),
                                                             steps("up2", utc(6, 20, day=9), 400, offset=0)])])
        self.assertEqual([sent for sent, _, _ in self.weigh_ins()],
                         ["2026-12-08T07:35:00.000Z", "2026-12-09T07:00:00.000Z"])

    def test_a_weight_logged_before_the_prompt_means_no_prompt(self):
        # Weighed at 06:50, straight out of bed; last week's weight wouldn't have counted.
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        api = self.app
        api.weigh(80, zone="UTC", time=utc(7, day=1).isoformat())
        self.run_until(utc(6, 50))
        api.weigh(80, zone="UTC")
        self.run_until(utc(11), [(utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)])])
        self.assertEqual(self.weigh_ins(), [])

    def weighed_then_up(self, day):
        """Logs a weight at 20:00 on `day`, then the user is up after the set wake time on the 8th."""
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.app.weigh(80, zone="UTC", time=utc(20, day=day).isoformat())
        self.run_until(utc(12), [(utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)])])

    def test_a_weight_logged_yesterday_means_no_prompt(self):
        # Issue #48: asking the day after a weigh-in is pointless.
        self.weighed_then_up(7)
        self.assertEqual(self.weigh_ins(), [])

    def test_a_weight_logged_six_days_ago_means_no_prompt(self):
        self.weighed_then_up(2)
        self.assertEqual(self.weigh_ins(), [])

    def test_a_week_after_the_last_weight_it_asks_again(self):
        # Weighed on the 1st: on the 8th, a week on, the first steps after the set wake time send it.
        self.weighed_then_up(1)
        self.assertEqual(self.weigh_ins(), [("2026-12-08T07:35:00.000Z", "Weekly weigh-in", "weight")])

    def test_up_in_the_night_after_a_first_piece_of_sleep_is_not_the_morning(self):
        # Fitbit sends 22:00-01:30 as a piece of the night; the user is up and about at 02:40, then back to bed. No
        # weigh-in at 3 am: it waits for the morning, and the first steps after the set 07:00 wake send it.
        self.s.clock.now = utc(1, 45)
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.run_until(utc(10), [(utc(2), [session("piece", utc(22, day=7), utc(1, 30))]),
                                 (utc(3), [steps("night", utc(2, 40), 400, offset=0)]),
                                 (utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)])])
        self.assertEqual(self.weigh_ins(), [("2026-12-08T07:35:00.000Z", "Weekly weigh-in", "weight")])

    def unlock(self, at):
        status, body = self.s.call("POST", "/phone/unlocks", {"time": at.isoformat()}, token=self.token)
        assert status == 200, (status, body)

    def test_with_the_fitbit_on_its_charger_an_unlock_after_the_set_wake_time_sends_it(self):
        # No sleep session and no steps all night: the Fitbit charged, the phone stayed on the nightstand. A check of
        # the phone at 06:30 is before the set 07:00 wake; unlocking it at 07:10 is the morning.
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.run_until(utc(6, 30))
        self.unlock(utc(6, 30))
        self.run_until(utc(7, 10))
        self.assertEqual(self.weigh_ins(), [])
        self.unlock(utc(7, 10))
        self.run_until(utc(10))
        self.assertEqual(self.weigh_ins(), [("2026-12-08T07:10:00.000Z", "Weekly weigh-in", "weight")])

    def test_an_unlock_after_waking_sends_it_at_once_though_the_night_has_only_just_ended(self):
        # Fitbit says asleep until 07:05. The phone unlocked at 07:20 is enough, before any steps have come in.
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.run_until(utc(7, 20), [(utc(7, 15), [session("night", utc(23, day=7), utc(7, 5))])])
        self.assertEqual(self.weigh_ins(), [])
        self.unlock(utc(7, 20))
        self.assertEqual([t for t, *_ in self.weigh_ins()], ["2026-12-08T07:20:00.000Z"])

    def test_an_unlock_an_hour_before_the_night_ended_doesnt_say_the_user_is_up_after_it(self):
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.run_until(utc(7, 5))
        upload(self.s, self.token, session("night", utc(23, day=7), utc(8)))  # still asleep until 08:00
        self.unlock(utc(7, 5))
        self.run_until(utc(8, 30))
        self.assertEqual(self.weigh_ins(), [])

    def test_an_unlock_long_after_the_set_wake_time_isnt_the_morning(self):
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.s.clock.now = utc(11, 15)
        self.unlock(utc(11, 15))
        self.run_until(utc(14))
        self.assertEqual(self.weigh_ins(), [])

    def test_the_coachs_messages_go_by_todays_first_unlock_after_the_set_wake_time(self):
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        kept = lambda: sqlite3.connect(self.s.path).execute("SELECT first_unlock_at FROM circle").fetchall()
        report = lambda at: self.s.call("POST", "/phone/unlocks", {"time": at.isoformat()}, token=self.token)[1]["unlocked"]
        self.s.clock.now = utc(6, 30)
        # Before the set 07:00: a sign of being up (`coach/first_up.py`), but no message goes by it.
        self.assertEqual((report(utc(6, 30)), kept()), ("2026-12-08T06:30:00.000Z", [(None,)]))
        self.assertEqual(report(utc(3, 50)), None)  # the middle of the night
        self.s.clock.now = utc(9)
        self.assertEqual(report(utc(8, 40)), "2026-12-08T08:40:00.000Z")
        self.assertEqual(report(utc(8, 10)), "2026-12-08T08:10:00.000Z")  # the first, reported late
        for later_or_other_day in (utc(8, 50), utc(9), utc(6, 59), utc(8, day=7)):
            self.assertEqual(report(later_or_other_day), "2026-12-08T08:10:00.000Z")
        self.assertEqual(kept(), [("2026-12-08T08:10:00.000Z",)])
        self.s.clock.now = utc(8, day=9)
        self.assertEqual(report(utc(7, 5, day=9)), "2026-12-09T07:05:00.000Z")
        self.assertEqual(kept(), [("2026-12-09T07:05:00.000Z",)])

    def test_a_phone_clock_a_little_ahead_of_the_servers_doesnt_lose_the_first_unlock(self):
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"}, token=self.token)
        self.s.clock.now = utc(6, 59) + timedelta(seconds=58)
        report = lambda at: self.s.call("POST", "/phone/unlocks", {"time": at.isoformat()}, token=self.token)[1]["unlocked"]
        self.assertEqual(report(utc(7) + timedelta(seconds=1)), "2026-12-08T07:00:01.000Z")
        self.assertEqual(report(utc(7, 1)), "2026-12-08T07:00:01.000Z")
        self.run_until(utc(7, 30))
        self.assertEqual(len(self.weigh_ins()), 1)

    def test_the_first_unlock_after_flying_east_counts_on_the_new_clock(self):
        # Asleep on the plane: the server still has Chicago, where 07:10 in London is 01:10.
        self.s.call("PUT", "/settings/sleep", {**SLEEP, "zone": "America/Chicago"}, token=self.token)
        self.s.clock.now = utc(7, 10)
        body = {"time": utc(7, 10).isoformat(), "zone": "Europe/London"}
        self.assertEqual(self.s.call("POST", "/phone/unlocks", body, token=self.token)[1]["unlocked"], "2026-12-08T07:10:00.000Z")
        self.assertEqual(len(self.weigh_ins()), 1)

    def test_without_a_set_wake_time_an_unlock_is_only_a_sign_of_being_up(self):
        self.s.clock.now = utc(9)
        self.assertEqual(self.s.call("POST", "/phone/unlocks", {"time": utc(8).isoformat()}, token=self.token),
                         (200, {"unlocked": "2026-12-08T08:00:00.000Z"}))
        self.assertEqual(sqlite3.connect(self.s.path).execute("SELECT first_unlock_at FROM circle").fetchall(), [(None,)])

    def test_bad_unlock_times_are_refused(self):
        for body in [{}, {"time": "soon"}, {"time": "2026-12-08T05:00:00"}, {"time": utc(6).isoformat()}]:
            with self.subTest(body):
                self.assertEqual(self.s.call("POST", "/phone/unlocks", body, token=self.token)[0], 400)


if __name__ == "__main__":
    unittest.main()
