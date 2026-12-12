"""The daily target: Fitbit burn when it's flowing, the profile estimate when it isn't, never under the floor."""
import unittest
from datetime import timedelta, timezone

from tests.harness import FITBIT, PHONE, Server, sample
from tests.test_meals import MAN, SMALL_WOMAN, Api, at

LAGOS = timezone(timedelta(hours=1))


def burned(record_id, start, end, kcal, source=FITBIT):
    """A Health Connect total-calories record."""
    return sample("calories_burned", record_id, start, end, source=source, kcal=kcal)


class Budget(Api):
    def upload(self, *samples, zone="America/Chicago"):
        self.ok("POST", "/samples", {"zone": zone, "samples": list(samples)})


# Worked examples. MAN's profile burn is 1855 x 1.2 = 2226 kcal/day, so 92.75 kcal/h at rest of day.
class FitbitBurnTests(unittest.TestCase):
    def test_target_is_fitbit_burn_so_far_plus_the_rest_of_the_day_at_the_profile_rate(self):
        # At 13:00 Fitbit has 1300 kcal up to 12:00. The 12 h left at 92.75 kcal/h add 1113: burn 2413, target 1913.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(0), at(6), 500), burned("b", at(6), at(12), 800))
            self.assertEqual(api.budget(), {"eaten": 0, "target": 1913, "remaining": 1913,
                                            "basis": "fitbit", "burn": 2413})

    def test_without_a_profile_the_rest_of_the_day_goes_at_fitbits_own_rate_so_far(self):
        # 1300 kcal in 12 h is 108.3 kcal/h; 12 h more makes 2600, target 2100.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.upload(burned("a", at(0), at(12), 1300))
            self.assertEqual(api.budget()["target"], 2100)
            self.assertEqual(api.budget()["basis"], "fitbit")

    def test_only_todays_share_of_a_record_crossing_midnight_counts(self):
        # 23:00-01:00 for 300 kcal: 150 of it is today's. 150 + 23 h x 92.75 (2133.25) = 2283.25 -> 2283.
        with Server(start=at(1, 30).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(23, day=7), at(1), 300))
            self.assertEqual(api.budget()["burn"], 2283)

    def test_the_busiest_source_counts_so_two_apps_dont_double_count(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(0), at(12), 1300), burned("b", at(0), at(12), 900, source=PHONE))
            self.assertEqual(api.budget()["burn"], 2413)

    def test_fitbit_burn_still_never_takes_the_target_under_the_floor(self):
        # A small woman's quiet day: 600 kcal by 12:00, plus 12 h of her 1269.3/day profile rate (634.65) = 1235.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", SMALL_WOMAN)
            api.upload(burned("a", at(0), at(12), 600))
            budget = api.budget()
            self.assertEqual((budget["burn"], budget["target"], budget["basis"]), (1235, 1500, "fitbit"))

    def test_a_record_still_running_counts_as_covering_the_day_only_up_to_now(self):
        # One all-day record Fitbit keeps updating: 1300 kcal by 12:00. The 12 h left still go at the profile rate.
        with Server(start=at(12).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("day", at(0), at(0, day=9), 1300))
            self.assertEqual(api.budget()["burn"], 2413)

    def test_a_fresh_source_wins_over_a_busier_one_that_stopped(self):
        # The phone stopped at 08:00 with more kcal; Fitbit is current. 1000 to 12:00 + 12 h x 92.75 = 2113.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(0), at(8), 1500, source=PHONE), burned("b", at(0), at(12), 1000))
            self.assertEqual((api.budget()["basis"], api.budget()["burn"]), ("fitbit", 2113))

    def test_without_a_profile_the_rate_counts_from_when_the_records_start(self):
        # Watch on at 08:00: 400 kcal in 4 h is 100 kcal/h; 12 h more makes 1600, target 1500 (the floor).
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.upload(burned("a", at(8), at(12), 400))
            self.assertEqual(api.budget()["burn"], 1600)


class FallbackTests(unittest.TestCase):
    def test_with_no_burn_today_the_profile_estimate_is_used(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("old", at(0, day=7), at(23, day=7), 2500))
            self.assertEqual(api.budget(), {"eaten": 0, "target": 1726, "remaining": 1726,
                                            "basis": "profile", "burn": 2226})

    def test_burn_that_stopped_over_3_hours_ago_is_stale_and_the_profile_estimate_is_used(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(0), at(9, 59), 900))
            self.assertEqual(api.budget()["basis"], "profile")
            s.clock.now = at(12, 59).astimezone(timezone.utc)
            self.assertEqual(api.budget()["basis"], "fitbit")

    def test_stale_burn_and_no_profile_leave_no_target(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.upload(burned("a", at(0), at(9), 900))
            self.assertEqual(api.budget(), {"eaten": 0, "target": None, "remaining": None,
                                            "basis": None, "burn": None})

    def test_a_finished_day_uses_its_whole_fitbit_burn(self):
        # Yesterday's list: 2700 kcal over the whole day, not stale just because it ended hours ago.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(0, day=7), at(0), 2700))
            budget = api.ok("GET", "/meals?zone=America/Chicago&date=2026-12-07")["budget"]
            self.assertEqual((budget["basis"], budget["burn"], budget["target"]), ("fitbit", 2700, 2200))


class TripTests(unittest.TestCase):
    def test_flying_chicago_to_lagos_moves_the_day_boundary_with_the_phone(self):
        # Lunch 12:00 and dinner 20:00 in Chicago on the 8th; dinner is 03:00 on the 9th in Lagos.
        with Server(start=at(12).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.meal(time=at(12))
            s.clock.now = at(20).astimezone(timezone.utc)
            api.meal(time=at(20))
            self.assertEqual(api.budget()["eaten"], 2400)
            # Landed: 10:00 on the 9th in Lagos. The phone uploads with its new zone; Fitbit has 1000 kcal since
            # Lagos midnight (17:00 Chicago), up to 09:30.
            s.clock.now = at(10, day=9, tz=LAGOS).astimezone(timezone.utc)
            api.upload(burned("a", at(0, day=9, tz=LAGOS), at(9, 30, day=9, tz=LAGOS), 1000), zone="Africa/Lagos")
            today = s.call("GET", "/today", token=api.token)[1]
            self.assertEqual((today["date"], today["zone"]), ("2026-12-09", "Africa/Lagos"))
            # Dinner falls on the 9th in Lagos; lunch stays on the 8th.
            self.assertEqual(today["budget"]["eaten"], 1200)
            yesterday = api.ok("GET", "/meals?zone=Africa/Lagos&date=2026-12-08")
            self.assertEqual([m["time"] for m in yesterday["meals"]], ["2026-12-08T12:00:00-06:00"])
            # 1000 + 14.5 h x 92.75 (1344.9) = 2344.9 -> 2345: the burn follows Lagos's day too.
            self.assertEqual((today["budget"]["basis"], today["budget"]["burn"]), ("fitbit", 2345))


class SettingsTests(unittest.TestCase):
    def test_the_defaults_are_a_500_deficit_a_1500_floor_and_a_sedentary_factor(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            self.assertEqual(api.ok("GET", "/settings/budget"),
                             {"deficit": 500, "floor": 1500, "activity_factor": 1.2, "burn_correction": 0})

    def test_changing_the_deficit_floor_or_factor_changes_the_target(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            # 1855 x 1.3 = 2411.5 -> 2412; - 700 = 1712.
            self.assertEqual(api.ok("PUT", "/settings/budget", {"deficit": 700, "activity_factor": 1.3}),
                             {"deficit": 700, "floor": 1500, "activity_factor": 1.3, "burn_correction": 0})
            self.assertEqual(api.budget()["target"], 1712)
            api.ok("PUT", "/settings/budget", {"floor": 1800})
            self.assertEqual(api.budget()["target"], 1800)
            # The floor can go down too, to as low as 1,000.
            api.ok("PUT", "/settings/budget", {"deficit": 1000, "floor": 1000})
            self.assertEqual(api.budget()["target"], 1412)
            api.ok("PUT", "/settings/budget", {"deficit": 700, "floor": 1800})
            self.assertEqual(api.ok("GET", "/settings/budget"), {"deficit": 700, "floor": 1800, "activity_factor": 1.3,
                                                                "burn_correction": 0})

    def test_the_deficit_applies_to_fitbit_burn_too(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            api.ok("PUT", "/profile", MAN)
            api.upload(burned("a", at(0), at(12), 1300))
            api.ok("PUT", "/settings/budget", {"deficit": 300})
            self.assertEqual(api.budget()["target"], 2113)

    def test_settings_outside_safe_bounds_are_refused_and_nothing_changes(self):
        # No crash-diet settings: deficit 0-1000, floor 1000-3000, factor 1.0-2.0.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Budget(self, s)
            for bad in ({"deficit": 1001}, {"deficit": -1}, {"floor": 999}, {"floor": 3001},
                        {"activity_factor": 0.9}, {"activity_factor": 2.1}, {"deficit": "500"},
                        {"deficit": True}, {"deficit": 600, "floor": 900}):
                self.assertEqual(s.call("PUT", "/settings/budget", bad, token=api.token)[0], 400, bad)
            self.assertEqual(api.ok("GET", "/settings/budget"),
                             {"deficit": 500, "floor": 1500, "activity_factor": 1.2, "burn_correction": 0})


if __name__ == "__main__":
    unittest.main()
