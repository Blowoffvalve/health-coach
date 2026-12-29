"""Modules switched on and off, what goes with each, and the record of settings changes (#108)."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import PHONE, steps
from tests.test_admin_page import Admin
from tests.test_meals import MAN, Api
from tests.test_missed_meals import LUNCH_RISE, MissedMealDay
from tests.test_morning_summary import DAY, NIGHT, OVERNIGHT, MorningSummary as Morning, every_5_min, glucose, utc
from tests.test_roles import NOW, Circle
from tests.test_sleep_quiet import SLEEP, upload
from tests.test_weekly_report import MONDAY, WeeklyReport as Week
from tests.harness import Server

ALL_ON = {"glucose": True, "meals": True, "weigh_in": True, "walk": True, "sleep": True, "medication": True, "blood_pressure": True}
LOW = {utc(14, 5 * k, day=7): v for k, v in enumerate([85, 78, 72, 66, 62, 64, 70, 80])}
LOW_FLAG = ("Glucose read 62 mg/dL at 14:20 yesterday, under 70 and not from lying on the sensor. Worth telling your "
            "clinician, and sooner if you felt shaky, sweaty or unwell.")


def only(*on):
    return {module: module in on for module in ALL_ON}


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server())
        self.api = Api(self, self.s)

    def test_all_on_until_switched_and_only_those_named_change(self):
        self.assertEqual(self.api.ok("GET", "/settings/modules"), ALL_ON)
        self.assertEqual(self.api.ok("PUT", "/settings/modules", {"walk": False}), {**ALL_ON, "walk": False})
        self.assertEqual(self.api.ok("PUT", "/settings/modules", {"meals": False, "walk": True}), {**ALL_ON, "meals": False})

    def test_bad_switches_are_refused_and_nothing_changes(self):
        for body in ({}, {"nothing": True}, {"walk": 0}, {"walk": None}, {"walk": False, "nothing": True}):
            with self.subTest(body):
                self.assertEqual(self.s.call("PUT", "/settings/modules", body, token=self.api.token)[0], 400)
        self.assertEqual(self.api.ok("GET", "/settings/modules"), ALL_ON)

    def test_data_is_kept_while_a_module_is_off(self):
        self.api.ok("PUT", "/settings/walk-times", {"times": ["12:30"]})
        self.api.ok("PUT", "/settings/modules", only())
        # A meal queued on the phone still arrives.
        self.api.ok("POST", "/meals", {"id": "late", "caption": "rice"})
        self.api.ok("PUT", "/settings/modules", ALL_ON)
        self.assertEqual(self.api.ok("GET", "/settings/walk-times"), {"times": ["12:30"]})
        self.assertEqual([m["id"] for m in self.api.meals("UTC")["meals"]], ["late"])

    def test_no_stall_alert_without_glucose(self):
        alert = {"key": "data_stall:x", "title": "Glucose stopped", "body": "Open Lingo"}
        self.api.ok("PUT", "/settings/modules", {"glucose": False})
        self.assertEqual(self.api.ok("POST", "/notifications/phone", alert), {"post": False})
        self.api.ok("PUT", "/settings/modules", {"glucose": True})
        self.assertTrue(self.api.ok("POST", "/notifications/phone", alert)["post"])


class DayTests(unittest.TestCase):
    """A day in UTC with every prompt due: 07:10 up, walk 12:30, lunch 12:00-14:00, bed 23:00."""

    def kinds(self, modules):
        with Server(start=utc(5)) as s:
            api = Api(self, s)
            api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
            api.ok("PUT", "/settings/walk-times", {"times": ["12:30"]})
            api.ok("PUT", "/settings/meal-windows", {"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}]})
            api.ok("PUT", "/settings/modules", modules)
            while s.clock.now < utc(23, 30):
                now = s.clock.now
                if now.hour >= 7:
                    upload(s, api.token, steps(f"s{now}", now - timedelta(minutes=10), 300, minutes=10, source=PHONE, offset=0))
                s.coach.tick()
                s.clock.advance(minutes=10)
            return {m["kind"] for m in api.ok("GET", "/notifications?zone=UTC&date=2026-12-08")["notifications"]}

    def test_each_module_takes_its_own_prompts_with_it(self):
        everything = {"weigh_in", "walk", "meal_prompt", "wind_down", "summary"}
        self.assertEqual(self.kinds(ALL_ON), everything)
        for module, kinds in {"meals": {"meal_prompt"}, "weigh_in": {"weigh_in"}, "walk": {"walk"},
                              "sleep": {"wind_down", "summary"}, "glucose": set()}.items():
            with self.subTest(module):
                self.assertEqual(self.kinds({module: False}), everything - kinds)


class MissedMealTests(MissedMealDay):
    def test_a_missed_meal_needs_both_glucose_and_meals(self):
        for module in ("glucose", "meals"):
            self.api.ok("PUT", "/settings/modules", {module: False})
            self.glucose(utc(11), LUNCH_RISE)
            self.assertEqual(self.sent(), [], module)
            self.assertEqual(self.api.ok("GET", "/rises")["rises"], [], module)
            self.api.ok("PUT", "/settings/modules", {module: True})
        self.s.coach.tick()
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(len(self.api.ok("GET", "/rises")["rises"]), 1)


class SummaryTests(Morning):
    """Morning summaries and warnings with modules off."""

    def morning(self, modules, extra=None, until=utc(10)):
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.api.ok("PUT", "/settings/modules", modules)
        upload(self.s, self.token, *glucose({**DAY, **OVERNIGHT, **(extra or {})}))
        self.run_until(until, [(utc(7), [NIGHT, steps("up", utc(6, 40), 200, source=PHONE, offset=0)])])

    def sent(self, kind, days=(8,)):
        return [m for day in days for m in self.api.ok("GET", f"/notifications?zone=UTC&date=2026-12-{day:02d}")["notifications"]
                if m["kind"] == kind]

    def next_morning(self):
        self.s.clock.now = utc(7, day=9)
        self.run_until(utc(12, day=9), [(utc(7, 25, day=9), [steps("up9", utc(7, 5, day=9), 300, source=PHONE, offset=0)])])

    def test_a_low_goes_on_its_own_once_when_the_summary_is_off(self):
        self.morning(only("glucose"), LOW)
        (flag,) = self.sent("flags")
        self.assertEqual(flag["body"], LOW_FLAG)
        self.assertEqual(self.sent("summary"), [])
        self.assertEqual(self.s.model.summaries, [])

    def test_a_low_is_told_once_though_two_mornings_can_see_it(self):
        # 03:30-04:40 today, too long for a compression low: within 30 h of tomorrow's look too.
        low = every_5_min(utc(3, 30), utc(4, 45), 62)
        self.morning(only("glucose"), low)
        self.next_morning()
        self.assertEqual(len(self.sent("flags", (8, 9))), 1)
        keys = [k for (k,) in self.s.coach.circle().data.rows("notification", "key", "kind = 'flags'")]
        self.assertTrue(any(k.startswith("flags:2026-12-09:") for k in keys), "the second morning was looked at")

    def test_it_goes_when_the_summary_would_have(self):
        self.morning(only("glucose", "sleep"), LOW)
        at = self.sent("summary")[0]["time"]
        with Server(start=utc(5)) as self.s:
            self.api = Api(self, self.s)
            self.token = self.api.token
            self.morning(only("glucose"), LOW)
            self.assertEqual(self.sent("flags")[0]["time"], at)

    def test_a_morning_without_a_flag_says_nothing_all_day(self):
        self.morning(only("glucose"))
        # A low that happens after the check waits for the next morning, as with the summary.
        upload(self.s, self.token, *glucose({utc(9, 5 * k): v for k, v in enumerate([85, 72, 66, 62, 64, 80])}))
        self.run_until(utc(20))
        self.assertEqual(self.sent("flags"), [])
        self.next_morning()
        self.assertIn("62 mg/dL at 09:15 yesterday", self.sent("flags", (9,))[0]["body"])

    def test_with_both_on_the_flag_is_in_the_summary_only(self):
        self.morning(ALL_ON, LOW)
        self.assertTrue(self.sent("summary")[0]["body"].endswith(LOW_FLAG))
        self.api.ok("PUT", "/settings/modules", {"sleep": False})
        self.run_until(utc(12))
        self.assertEqual(self.sent("flags"), [])

    def test_no_flag_and_no_glucose_line_without_glucose(self):
        self.s.model.summary_fail = True
        self.morning({"glucose": False}, LOW)
        body = self.sent("summary")[0]["body"]
        self.assertNotIn("lucose", body)
        self.assertNotIn("mg/dL", body)
        self.assertIn("1200 kcal eaten", body)
        self.assertNotIn("glucose", repr(self.s.model.summaries))
        self.assertNotIn("rise", repr(self.s.model.summaries))

    def test_no_calories_in_the_summary_without_meals(self):
        self.s.model.summary_fail = True
        self.morning({"meals": False})
        body = self.sent("summary")[0]["body"]
        self.assertNotIn("kcal", body)
        self.assertNotIn("meal", body)
        self.assertIn("Yesterday: 8000 steps.", body)
        self.assertNotIn("kcal", repr(self.s.model.summaries))

    def test_without_sleep_times_or_a_watch_a_low_still_goes(self):
        # Nothing tells when they woke, so it goes at nine.
        self.api.ok("PUT", "/settings/modules", only("glucose"))
        upload(self.s, self.token, *glucose({**DAY, **OVERNIGHT, **LOW}))
        self.run_until(utc(9))
        self.assertEqual(self.sent("flags"), [])
        self.run_until(utc(9, 10))
        self.assertEqual(self.sent("flags")[0]["body"], LOW_FLAG)


class WeeklyTests(Week):
    def test_it_goes_with_meals_and_leaves_out_glucose_when_that_is_off(self):
        self.api.ok("PUT", "/settings/modules", {"glucose": False})
        self.wake_up()
        ((_, _, body),) = self.reports()
        self.assertNotIn("lucose", body)
        self.assertNotIn("After meals", body)
        self.assertIn("Steps:", body)

    def test_none_without_meals(self):
        self.api.ok("PUT", "/settings/modules", {"meals": False})
        self.wake_up()
        self.assertEqual(self.reports(), [])


class RecordTests(Circle):
    """Who changed which setting, as each person in the circle reads it."""

    def setUp(self):
        super().setUp()
        self.mum = self.token(self.owner)

    def changes(self, token):
        status, body = self.ask(token, "GET", "/settings/changes")
        self.assertEqual(status, 200, body)
        return [(c["by"], c["by_you"], c["setting"], c["old"], c["new"]) for c in body["changes"]]

    def test_every_setting_adds_one_line_with_who_and_what(self):
        sade = self.token(self.caregiver(primary=True, owner_alias="Mum"))
        for path, body in (("/settings/modules", {"walk": False}), ("/settings/budget", {"deficit": 300}),
                           ("/settings/walk-times", {"times": ["12:30"]}),
                           ("/settings/meal-windows", {"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}]}),
                           ("/settings/sleep", {"bedtime": "23:00", "wake": "07:00"})):
            for _ in range(2):  # Saving the same again adds nothing.
                self.assertEqual(self.ask(sade, "PUT", path, body)[0], 200)
        self.assertEqual(self.ask(self.mum, "PUT", "/settings/sleep", {"bedtime": "22:30", "wake": "07:00"})[0], 200)
        said = [("Folake", True, "sleep", {"bedtime": "23:00"}, {"bedtime": "22:30"}),
                ("zz-alias", False, "sleep", {"bedtime": None, "wake": None}, {"bedtime": "23:00", "wake": "07:00"}),
                ("zz-alias", False, "meal_windows", None, [{"name": "lunch", "start": "12:00", "end": "14:00"}]),
                ("zz-alias", False, "walk_times", None, ["12:30"]),
                ("zz-alias", False, "budget", {"deficit": 500}, {"deficit": 300}),
                ("zz-alias", False, "modules", {"walk": True}, {"walk": False})]
        self.assertEqual(self.changes(self.mum), said)
        self.assertEqual(self.changes(sade)[0][:2], ("Mum", False))
        self.assertTrue(self.changes(sade)[1][1])
        viewer = self.token(self.caregiver())
        self.assertEqual(len(self.changes(viewer)), 6)

    def test_a_refused_change_adds_none(self):
        viewer = self.token(self.caregiver())
        self.assertEqual(self.ask(viewer, "PUT", "/settings/modules", {"walk": False})[0], 403)
        for path, body in (("/settings/modules", {"walk": "no"}), ("/settings/budget", {"deficit": 9999}),
                           ("/settings/walk-times", {"times": ["7:00"]}), ("/settings/sleep", {"bedtime": "23:00"}),
                           ("/profile", {**MAN, "height_cm": 5})):
            self.assertEqual(self.ask(self.mum, "PUT", path, body)[0], 400)
        self.assertEqual(self.changes(self.mum), [])

    def test_the_body_profile_only_says_that_it_changed(self):
        for height in (171.5, 171.5, 172.5):
            self.assertEqual(self.ask(self.mum, "PUT", "/profile", {**MAN, "height_cm": height, "weight_kg": 87.6})[0], 200)
        self.assertEqual(self.changes(self.mum), [("Folake", True, "profile", None, None)] * 2)
        stored = [line for line in self.dump() if "settings_change" in line and "INSERT" in line]
        self.assertEqual(len(stored), 2)
        for value in ("171.5", "172.5", "87.6", "male"):
            self.assertNotIn(value, repr(stored))

    def test_an_admin_is_named_only_while_they_are_in_the_circle(self):
        admin = self.owner_of()
        switch = lambda on: self.coach.circle(self.circle).change_setting("modules", {"walk": on}, admin)
        outside = "The person who set the app up"
        switch(False)
        self.s.clock.advance(hours=1)
        self.caregiver(admin)
        switch(True)
        self.s.clock.advance(hours=1)
        self.assertEqual([c[0] for c in self.changes(self.mum)], ["zz-alias", outside])
        self.coach.store.end_access(self.circle, admin, self.owner, self.s.clock())
        self.s.clock.advance(hours=1)
        switch(False)
        self.assertEqual([c[0] for c in self.changes(self.mum)], [outside, "zz-alias", outside])

    def test_someone_who_left_keeps_their_name_in_the_record(self):
        sade = self.caregiver(primary=True)
        self.ask(self.token(sade), "PUT", "/settings/modules", {"walk": False})
        self.coach.store.end_access(self.circle, sade, self.owner, self.s.clock())
        self.assertEqual(self.changes(self.mum)[0][0], "zz-alias")


class AdminSwitchTests(Admin):
    def test_the_features_page_records_the_switch_and_no_longer_says_it_does_nothing(self):
        page = self.page.post(f"{self.here}/features", module="walk", on="0")
        self.assertNotIn("don’t change the app", page.text)
        self.page.post(f"{self.here}/features", module="walk", on="0")
        (change,) = self.coach.circle(self.circle).changes(self.coach.circle(self.circle).data.owner_id)["changes"]
        self.assertEqual((change["setting"], change["new"], change["by"]),
                         ("modules", {"walk": False}, "The person who set the app up"))


if __name__ == "__main__":
    unittest.main()
