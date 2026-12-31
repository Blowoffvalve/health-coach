"""Simple and Full Home, and today's activity next to the usual (#73)."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coach import nudges
from coach.server import _hash
from tests.harness import PHONE, Server, sample, steps
from tests.test_admin_page import Admin
from tests.test_meals import Api
from tests.test_setup_pages import Pages


class ChoiceTests(Pages):
    def home(self):
        return self.ask(self.phone, "GET", "/home")[1]

    def test_a_new_circle_starts_simple(self):
        self.assertEqual(self.home(), {"home": "simple", "name": "Folake"})

    def test_an_owner_without_a_name_yet_isnt_called_owner(self):
        circle = self.coach.new_circle()
        self.assertIsNone(self.s.call("GET", "/home", token=self.s.pair(circle))[1]["name"])

    def test_the_owner_and_a_primary_caregiver_can_switch_it(self):
        page = self.folake.get("/people/mine/home")
        self.assertIn("Simple Reminders and big buttons. Showing now Full Everything on one screen. Tap to switch", page.text)
        # One tap is enough, as for features: there is nothing to save.
        self.assertEqual(page.find('name="home" value="([^"]*)"'), "full")
        self.assertNotIn("Save", page.text)
        self.folake.post("/people/mine/home", home="full")
        self.assertEqual(self.home()["home"], "full")
        self.assertIn(f'href="{self.at}/home"', self.sade.get(self.at).html)
        self.assertIn("Full Everything on one screen. Showing now", self.sade.get(f"{self.at}/home").text)
        self.sade.post(f"{self.at}/home", home="simple")
        self.assertEqual(self.home()["home"], "simple")
        self.assertEqual(self.record(), [("home", {"home": "full"}, {"home": "simple"}), ("home", {"home": "simple"}, {"home": "full"})])
        page = self.sade.get(f"{self.at}/changes").text
        self.assertIn("You changed Mum’s Home Simple, was Full. Today", page)
        self.assertIn("Mum changed their Home Full, was Simple. Today", page)

    def test_after_saving_the_app_is_back_on_home(self):
        self.assertEqual(self.folake.post("/people/mine/home", home="full").path, "/")
        self.assertEqual(self.sade.post(f"{self.at}/home", home="full").path, self.at)

    def test_the_app_can_switch_it_too(self):
        self.assertEqual(self.ask(self.phone, "PUT", "/settings/home", {"home": "full"}), (200, {"home": "full"}))
        self.assertEqual(self.home()["home"], "full")
        self.assertEqual(self.record(), [("home", {"home": "simple"}, {"home": "full"})])
        self.assertEqual(self.ask(self.phone, "PUT", "/settings/home", {"home": "fancy"})[0], 400)
        self.assertEqual(self.home()["home"], "full")

    def test_who_only_sees_cant(self):
        viewer = self.browser(self.caregiver())
        self.assertNotIn("/home", viewer.get(self.at).html)
        self.assertEqual((viewer.get(f"{self.at}/home").status, viewer.post(f"{self.at}/home", home="full").status), (403, 403))
        self.assertEqual(self.home()["home"], "simple")

    def test_anything_else_is_refused(self):
        self.assertEqual(self.sade.post(f"{self.at}/home", home="fancy").status, 400)
        self.assertEqual(self.sade.post(f"{self.at}/home").status, 400)
        self.assertEqual((self.home()["home"], self.record()), ("simple", []))

    def test_each_person_has_their_own(self):
        other = self.coach.new_circle("Bola")
        self.sade.post(f"{self.at}/home", home="full")
        self.assertEqual(self.s.call("GET", "/home", token=self.s.pair(other))[1]["home"], "simple")


class AdminTests(Admin):
    def test_the_admin_switches_it_on_the_circles_page(self):
        self.assertIn("Home Simple", self.page.get(self.here).text)
        page = self.page.post(f"{self.here}/home", home="full")
        self.assertEqual((page.path, page.status), (self.here, 200))
        self.assertIn("Home Full", page.text)
        self.assertEqual(self.page.post(f"{self.here}/home", home="fancy").status, 400)


# Thursday 14 January 2027, 4 pm. The phone is in UTC.
NOW = datetime(2027, 1, 14, 16, 0, tzinfo=timezone.utc)
MIDNIGHT = NOW.replace(hour=0)


class Records(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=NOW, rules=[]))
        self.api = Api(self, self.s)

    def walked(self, days_ago, count, at=10, **more):
        """A day's steps, in 3 different hours from `at`: as many as it takes to count."""
        return [steps(f"{days_ago}-{at}-{n}-{more}", MIDNIGHT - timedelta(days=days_ago) + timedelta(hours=at + n), part, offset=0, **more)
                for n, part in enumerate((count - 2, 1, 1))]

    def slept(self, days_ago, hours, bed=-1.0, source="watch", offset=0):
        """A sleep session ending on the morning `days_ago`, from `bed` hours after its midnight."""
        start = MIDNIGHT - timedelta(days=days_ago) + timedelta(hours=bed)
        return sample("sleep", f"{days_ago}-{bed}-{source}", start, start + timedelta(hours=hours), source=source, offset=offset, stages=[])

    def activity(self, *records, zone="UTC"):
        samples = [s for r in records for s in (r if isinstance(r, list) else [r])]
        self.api.ok("POST", "/samples", {"zone": "UTC", "samples": samples})
        return self.api.ok("GET", f"/activity?zone={zone}")


class ActivityTests(Records):
    def test_with_nothing_recorded_there_is_nothing_to_compare(self):
        self.assertEqual(self.activity(), {"date": "2027-01-14", "steps": {"today": 0, "usual": None, "same_weekday": False},
                                           "sleep": {"minutes": None, "usual": None}})

    def test_steps_are_next_to_the_middle_of_the_same_weekdays(self):
        thursdays = [self.walked(7 * n, count) for n, count in enumerate((3000, 3600, 4000, 20000, 3500), 1)]
        others = [self.walked(n, 9000) for n in (1, 2, 3, 4, 5)]
        self.assertEqual(self.activity(*thursdays, *others, self.walked(0, 2450))["steps"],
                         {"today": 2450, "usual": 3600, "same_weekday": True})

    def test_with_fewer_than_4_of_that_weekday_all_days_count_and_it_says_so(self):
        thursdays = [self.walked(7 * n, 1000) for n in (1, 2, 3)]
        self.assertEqual(self.activity(*thursdays, *(self.walked(n, 5000) for n in (1, 2, 3, 4)))["steps"],
                         {"today": 0, "usual": 5000, "same_weekday": False})

    def test_fewer_than_4_days_arent_a_usual(self):
        self.assertIsNone(self.activity(*(self.walked(n, 5000) for n in (0, 1, 2, 3)))["steps"]["usual"])

    def test_only_the_last_8_weeks_count(self):
        self.assertEqual(self.activity(*(self.walked(7 * n, 1000) for n in (6, 7, 8, 9)))["steps"]["usual"], None)

    def test_a_day_counted_by_two_devices_isnt_added_up(self):
        records = [self.walked(7 * n, count, source=source) for n in (1, 2, 3, 4) for source, count in (("watch", 4000), (PHONE, 3000))]
        self.assertEqual(self.activity(*records)["steps"]["usual"], 4000)

    def test_days_are_the_phones(self):
        # 11 pm on Wednesday in UTC is Thursday in Lagos.
        records = [self.walked(7 * n + 1, 2000, at=23.5) for n in (1, 2, 3, 4)]
        self.assertEqual(self.activity(*records, zone="Africa/Lagos")["steps"], {"today": 0, "usual": 2000, "same_weekday": True})

    def test_last_nights_sleep_is_next_to_the_middle_night(self):
        nights = [self.slept(n, hours) for n, hours in enumerate((7, 7.5, 6, 7.25, 3.5), 1)]
        # In two pieces.
        last = [self.slept(0, 4), self.slept(0, 2.5, bed=3.5)]
        self.assertEqual(self.activity(*nights, *last)["sleep"], {"minutes": 390, "usual": 420})

    def test_naps_arent_nights(self):
        naps = [self.slept(n, 1.5, bed=14) for n in range(6)]
        self.assertEqual(self.activity(*naps, *(self.slept(n, 1, bed=10) for n in (1, 2, 3, 4)))["sleep"], {"minutes": None, "usual": None})

    def test_a_night_seen_by_two_devices_counts_once(self):
        self.assertEqual(self.activity(self.slept(0, 7), self.slept(0, 6.5, source="phone"))["sleep"]["minutes"], 420)

    def test_nights_slept_in_another_time_zone_still_count(self):
        # 11 pm to 6 am in Lagos is 4 pm to 11 pm in Chicago, where the phone is now.
        nights = [self.slept(n, 7, bed=-2, offset=3600) for n in (1, 2, 3, 4)]
        self.assertEqual(self.activity(*nights, zone="America/Chicago")["sleep"]["usual"], 420)

    def test_falling_asleep_this_evening_isnt_a_past_night(self):
        self.s.clock.advance(hours=7)
        nights = [self.slept(n, 7) for n in (1, 2, 3)]
        self.assertEqual(self.activity(*nights, self.slept(-1, 4, bed=-5.5))["sleep"], {"minutes": None, "usual": None})

    def test_a_night_not_in_yet_is_missing_not_short(self):
        self.assertEqual(self.activity(*(self.slept(n, 7) for n in (1, 2, 3, 4)))["sleep"], {"minutes": None, "usual": 420})


class ChartTests(Records):
    """What the app's charts compare with (#185)."""

    def charts(self, *records, zone="UTC"):
        self.activity(*records)
        return self.api.ok("GET", f"/charts?zone={zone}")

    def test_with_nothing_recorded_there_is_nothing_to_compare(self):
        charts = self.charts()
        self.assertEqual((charts["date"], charts["resting"]), ("2027-01-14", None))
        self.assertEqual([day["date"] for day in charts["steps"]], [f"2027-01-{n:02}" for n in range(7, 15)])
        self.assertEqual(charts["steps"][-1], {"date": "2027-01-14", "usual": None, "same_weekday": False, "climb": None})

    def test_a_day_climbs_like_the_middle_one_of_its_weekday(self):
        # 3 records each, from 10 am, an hour apart: all but 2 of the steps, and then one at a time.
        today = self.charts(*(self.walked(7 * n, count) for n, count in enumerate((3000, 3600, 4000, 20000, 3500), 1)))["steps"][-1]
        self.assertEqual((today["usual"], today["same_weekday"]), (3600, True))
        self.assertEqual(len(today["climb"]), 49)
        self.assertEqual([today["climb"][2 * hour] for hour in (0, 10, 11, 12, 24)], [0, 0, 3598, 3599, 3600])

    def test_the_climb_ends_at_the_usual_steps_whichever_days_and_source_count(self):
        records = [self.walked(n, count, source=source) for n in (1, 2, 3, 4, 5) for source, count in (("watch", 4000 + 10 * n), (PHONE, 3000))]
        today = self.charts(*records)["steps"][-1]
        self.assertEqual((today["usual"], today["same_weekday"], today["climb"][-1]), (4030, False, 4030))

    def test_each_day_is_compared_with_those_before_it(self):
        steps = self.charts(*(self.walked(n, 1000 * n) for n in range(1, 9)))["steps"]
        self.assertEqual([day["usual"] for day in steps], [None, None, None, 6500, 6000, 5500, 5000, 4500])

    def test_the_climb_goes_by_the_clock_where_the_phone_is(self):
        # 10 am in UTC is 3:45 pm in Kathmandu.
        climb = self.charts(*(self.walked(7 * n, 2000) for n in (1, 2, 3, 4)), zone="Asia/Kathmandu")["steps"][-1]["climb"]
        self.assertEqual([climb[n] for n in (31, 32)], [0, 1998])

    def resting(self, days_ago, bpm, source="watch", at=7):
        return sample("resting_heart_rate", f"rest-{days_ago}-{source}-{at}", MIDNIGHT - timedelta(days=days_ago) + timedelta(hours=at), source=source, offset=0, bpm=bpm)

    def test_the_resting_range_is_where_most_days_were(self):
        days = [self.resting(n, 64 + n % 5) for n in range(1, 21)]
        # One odd day doesn't widen it, and today doesn't count.
        self.assertEqual(self.charts(*days, self.resting(21, 110), self.resting(0, 30))["resting"], {"low": 64, "high": 68})

    def test_the_range_is_of_the_device_with_the_most_days_as_the_app_draws_it(self):
        band = [self.resting(n, 80, source="band") for n in range(1, 6)]
        self.assertEqual(self.charts(*band, *(self.resting(n, 60) for n in range(1, 11)))["resting"], {"low": 60, "high": 60})

    def test_two_devices_with_as_many_days_go_by_the_newest_before_today(self):
        # The app's ChartsTest has the same, so that its line is of the same device.
        tie = [self.resting(n, bpm, source) for n in range(1, 6) for source, bpm in (("watch", 60), ("band", 80))]
        self.assertEqual(self.charts(*tie, self.resting(0, 80, "band"))["resting"], {"low": 60, "high": 60})
        self.assertEqual(self.charts(self.resting(1, 80, "band", at=8), self.resting(0, 60))["resting"], {"low": 80, "high": 80})

    def test_3_days_arent_a_range(self):
        self.assertIsNone(self.charts(*(self.resting(n, 66) for n in (1, 2, 3)))["resting"])

    def test_days_left_out_arent_in_the_range(self):
        records = [self.resting(n, 90 if n < 5 else 66) for n in range(1, 13)]
        self.charts(*records)
        overview = self.s.coach.circle(self.s.coach.store.own_circle(self.s.coach.store.phone(_hash(self.api.token))[0])).overview
        overview.explain(nudges.HEART, [(MIDNIGHT - timedelta(days=n)).date() for n in range(1, 5)], overview._data.owner_id)
        self.assertEqual(self.charts()["resting"], {"low": 66, "high": 66})


class PhoneContractTests(unittest.TestCase):
    """The app works Home's numbers out itself, by the same rules (#178): its PhoneReadingsTest reads the same records from fixtures/home.json."""

    def test_the_server_and_the_app_get_the_same_from_the_same_records(self):
        for case in json.loads((Path(__file__).parent / "fixtures" / "home.json").read_text()):
            with self.subTest(case["name"]), Server(start=datetime.fromisoformat(case["now"]), rules=[]) as s:
                api = Api(self, s)
                api.ok("POST", "/samples", {"zone": case["zone"], "samples": case["samples"]})
                today, activity = (api.ok("GET", f"/{page}?zone={case['zone']}") for page in ("today", "activity"))
                glucose = today["glucose"]
                if glucose:
                    self.assertEqual(datetime.fromisoformat(glucose.pop("time")), datetime.fromisoformat(case["home"]["glucose"].pop("time")))
                self.assertEqual({"steps": today["steps"], "sleep_minutes": activity["sleep"]["minutes"], "glucose": glucose}, case["home"])
                self.assertEqual(activity["steps"]["today"], today["steps"])


if __name__ == "__main__":
    unittest.main()
