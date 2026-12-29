"""The overview of an owner's last days, and the charts behind it, as caregivers see them (#136)."""
import unittest
from datetime import date, datetime, timedelta, timezone

from coach import usual
from coach.overview import two_weeks_change
from coach.weights import Weight
from tests.harness import Browser, FITBIT, sample, steps
from tests.test_setup_pages import Pages

# It is Tuesday 8 December 2026, 15:00 where Folake is (UTC).
MIDNIGHT = datetime(2026, 12, 8, tzinfo=timezone.utc)


class Overviews(Pages):
    """Folake owns the circle; Sade is her primary caregiver, and calls her Mum."""

    def setUp(self):
        super().setUp()
        self.kemi = self.browser(self.caregiver(owner_alias="Aunty"))

    def send(self, *records):
        samples = [s for r in records for s in (r if isinstance(r, list) else [r])]
        status, answer = self.ask(self.phone, "POST", "/samples", {"zone": "UTC", "samples": samples})
        self.assertEqual(status, 200, answer)

    def at_hour(self, days_ago, hour):
        return MIDNIGHT - timedelta(days=days_ago) + timedelta(hours=hour)

    def walked(self, days_ago, count, hours=3):
        """`count` steps in all, in this many different hours from 9 am."""
        parts = [count - hours + 1, *[1] * (hours - 1)]
        return [steps(f"w{days_ago}-{n}", self.at_hour(days_ago, 9 + n), part, offset=0) for n, part in enumerate(parts)]

    def wore(self, days_ago, hours):
        """A heart rate in this many different hours from 8 am."""
        return [sample("heart_rate", f"h{days_ago}-{n}", (t := self.at_hour(days_ago, 8 + n)), t + timedelta(minutes=5), offset=0,
                       series=[{"time": t.isoformat(), "bpm": 70}]) for n in range(hours)]

    def rested(self, days_ago, bpm):
        return sample("resting_heart_rate", f"r{days_ago}", self.at_hour(days_ago, 7), offset=0, bpm=bpm)

    def slept(self, days_ago, hours):
        start = self.at_hour(days_ago, -1)
        return sample("sleep", f"s{days_ago}", start, start + timedelta(hours=hours), offset=0, stages=[])

    def weighed(self, days_ago, kg):
        self.coach.circle(self.circle).data.add("weight", id=f"k{days_ago}", measured_utc=f"{self.at_hour(days_ago, 7):%Y-%m-%dT%H:%M:%S}.000Z",
                                                measured_offset=0, weight_kg=kg, created_at="2026-12-08T00:00:00.000Z")

    def oxygen(self, days_ago, *percents, hour=2):
        return [sample("spo2", f"o{days_ago}-{hour}-{n}", self.at_hour(days_ago, hour) + timedelta(minutes=n), offset=0, percent=p)
                for n, p in enumerate(percents)]

    def page(self, chart=""):
        page = self.sade.get(self.at + chart)
        self.assertEqual(page.status, 200, page.text)
        return page.text


class OverviewTests(Overviews):
    def test_what_nobody_has_measured_has_no_line(self):
        text = self.page()
        for word in ("Steps", "Resting heart rate", "Weight", "Sleep", "oxygen", "SpO2", "watch", "band"):
            self.assertNotIn(word, text)
        self.assertIn("The phone hasn’t sent anything yet.", text)
        for chart in ("steps", "sleep", "heart-rate", "weight", "blood-oxygen"):
            page = self.sade.get(f"{self.at}/{chart}")
            self.assertEqual(page.status, 410)
            self.assertIn("Nothing has been recorded lately", page.text)

    def test_each_line_is_next_to_the_usual(self):
        # Yesterday was a Monday.
        self.send(*(self.walked(1 + 7 * n, 3900) for n in range(1, 6)), self.walked(1, 2200),
                  *(self.rested(n, 67) for n in range(2, 8)), self.rested(1, 68), *(self.slept(n, 7) for n in range(1, 6)), self.slept(0, 6 + 5 / 6))
        self.weighed(14, 71.7), self.weighed(1, 71.4)
        text = self.page()
        for line in ("Phone last heard from just now.", "Steps 2,200 yesterday. Usually about 3,900 on a Monday",
                     "Resting heart rate 68 yesterday. Usually about 67", "Weight 71.4 kg on Monday. 0.3 kg less than 2 weeks ago",
                     "Sleep 6 h 50 min last night. Usually about 7 h"):
            self.assertIn(line, text)

    def test_home_and_the_overview_say_the_same_usual_sleep(self):
        # Long nights from more than 4 weeks ago count in neither.
        self.send(*(self.slept(n, 7) for n in range(1, 6)), *(self.slept(n, 10) for n in range(30, 50)))
        self.assertEqual(self.ask(self.phone, "GET", "/activity?zone=UTC")[1]["sleep"]["usual"], 420)
        self.assertIn("Usually about 7 h", self.page())

    def test_a_day_not_in_yet_isnt_called_low(self):
        self.send(*(self.walked(n, 3000) for n in range(2, 8)))
        self.assertIn("Steps None recorded yesterday", self.page())

    def test_the_other_pages_are_still_reachable(self):
        for page in ("medicines", "lab-reports", "features", "changes", "copy", "home"):
            if page != "medicines":
                self.assertIn(f'href="{self.at}/{page}"', self.sade.get(self.at).html)
        kemis = self.kemi.get(self.at)
        self.assertIn("Aunty", kemis.text)
        self.assertNotIn(f"{self.at}/features", kemis.html)


class ChartTests(Overviews):
    def test_steps_are_next_to_each_days_own_usual(self):
        # Sundays are busy.
        for n in range(1, 64):
            self.send(self.walked(n, 6000 if (MIDNIGHT - timedelta(days=n)).weekday() == 6 else 3000))
        text = self.page("/steps")
        self.assertIn("Steps are about the same as usual", text)
        self.assertIn("Sun 6,000 Usually about 6,000 Mon 3,000 Usually about 3,000", text)
        self.assertIn("the same weekday over Mum’s last 8 weeks", text)

    def test_with_too_few_of_a_weekday_it_says_what_it_compares_with(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 15)))
        text = self.page("/steps")
        self.assertIn("Usually about 3,000 a day, counting all weekdays", text)
        self.assertIn("every day of Mum’s last 8 weeks", text)

    def test_fewer_steps_are_said_plainly(self):
        self.send(*(self.walked(n, 3000 if n > 7 else 1500) for n in range(1, 64)))
        self.assertIn("Fewer steps than usual", self.page("/steps"))

    def test_a_day_with_too_little_data_isnt_low_and_changes_no_usual(self):
        self.send(*(self.walked(n, 3000) for n in range(3, 64)), self.walked(2, 40, hours=2))
        text = self.page("/steps")
        self.assertIn("Sun 40 Not enough data, so this day isn’t counted", text)
        self.assertIn("Mon – Nothing recorded", text)
        self.assertIn("Steps are about the same as usual", text)
        self.assertEqual(self.coach.circle(self.circle).overview.usual_steps(timezone.utc, date(2026, 12, 13)), (3000, True))

    def test_few_steps_on_a_day_with_enough_data_do_count(self):
        self.send(*(self.walked(n, 300) for n in range(1, 64)))
        self.assertNotIn("Not enough data", self.page("/steps"))

    def test_with_a_watch_it_goes_by_how_long_it_was_worn(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 64)), self.wore(1, 7), *(self.wore(n, 8) for n in range(2, 8)))
        text = self.page("/steps")
        self.assertIn("Mon 3,000 Not enough data", text)
        self.assertEqual(text.count("Not enough data"), 1)

    def test_days_before_the_first_watch_go_by_the_steps(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 64)), self.wore(1, 8))
        self.assertNotIn("Not enough data", self.page("/steps"))

    def test_sleep(self):
        self.send(*(self.slept(n, 7) for n in range(7, 20)), *(self.slept(n, 5.5) for n in range(1, 7)), self.slept(0, 2))
        text = self.page("/sleep")
        self.assertIn("Sleep is shorter than usual", text)
        self.assertIn("Tue 2h 00 Not enough data, so this night isn’t counted", text)
        self.assertIn("about 7 h a night", text)

    def test_resting_heart_rate(self):
        self.send(*(self.rested(n, 67) for n in range(1, 20)))
        text = self.page("/heart-rate")
        self.assertIn("Resting heart rate is about the same as usual", text)
        self.assertIn("Mon 67", text)

    def test_weights(self):
        for n, kg in ((1, 71.4), (8, 71.6), (15, 71.7), (70, 80)):
            self.weighed(n, kg)
        text = self.page("/weight")
        self.assertIn("Weight is steady", text)
        self.assertIn("71.4 kg Monday 7 December 2026. Typed in 71.6 kg", text)
        self.assertNotIn("80.0", text)

    def test_each_weight_says_where_it_came_from(self):
        self.weighed(1, 71.4)
        for n, source in ((2, FITBIT), (3, "com.sec.android.app.shealth"), (4, "com.example.scale")):
            self.send(sample("weight", f"w{n}", self.at_hour(n, 7), source=source, offset=0, kg=71 + n / 10))
        text = self.page("/weight")
        for line in ("71.4 kg Monday 7 December 2026. Typed in", "71.2 kg Sunday 6 December 2026. From Fitbit",
                     "71.3 kg Saturday 5 December 2026. From Samsung Health", "71.4 kg Friday 4 December 2026. From another app"):
            self.assertIn(line, text)
        self.assertNotIn("com.", text)

    def test_blood_oxygen_is_each_days_lowest_and_highest(self):
        # Overnight, and one by hand later that day.
        self.send(self.oxygen(0, 93.4, 97, 95), self.oxygen(0, 98, hour=11), self.oxygen(2, 96), self.oxygen(9, 71))
        text = self.page("/blood-oxygen")
        self.assertIn("Sun 96% Mon – Nothing recorded Tue 93–98%", text)
        self.assertNotIn("71", text)
        self.assertIn("Blood oxygen (SpO2) 93–98% on Tuesday", self.page())

    def test_blood_oxygen_from_before_the_days_shown_has_no_line(self):
        self.send(self.oxygen(7, 96))
        self.assertNotIn("oxygen", self.page())
        self.assertEqual(self.sade.get(f"{self.at}/blood-oxygen").status, 410)

    def test_nothing_says_what_a_blood_oxygen_means(self):
        self.send(self.oxygen(0, 71, 99), *(self.oxygen(n, 97) for n in range(1, 20)))
        for chart in ("", "/blood-oxygen"):
            self.assertNotRegex(self.page(chart).lower(), r"\b(good|bad|low|lower|high|higher|normal|usual|fine|target|doctor|above|below)\b")

    def test_nothing_names_a_disease_or_says_something_is_wrong(self):
        self.send(*(self.walked(n, 3000 if n > 7 else 100) for n in range(1, 64)), *(self.rested(n, 60 if n > 7 else 90) for n in range(1, 28)),
                  *(self.slept(n, 8 if n > 7 else 3) for n in range(28)))
        self.send(self.oxygen(1, 80, 97))
        self.weighed(15, 80), self.weighed(1, 70)
        for chart in ("", "/steps", "/sleep", "/heart-rate", "/weight", "/blood-oxygen"):
            self.assertNotRegex(self.page(chart).lower(), "wrong|danger|warning|stroke|diabet|disease|emergency|doctor")


class AccessTests(Overviews):
    def test_everyone_in_the_circle_and_nobody_else_can_open_them(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 10)), self.rested(1, 67), self.slept(0, 7), self.oxygen(0, 96))
        self.weighed(1, 71.4)
        admin = self.browser(self.coach.new_person("zz-account", admin=True))
        stranger = self.browser(self.coach.circle(self.coach.new_circle("Bola")).data.owner_id)
        waiting = self.browser(self.caregiver(allowed=False))
        for chart in ("", "/steps", "/sleep", "/heart-rate", "/weight", "/blood-oxygen"):
            with self.subTest(chart):
                for who in (self.sade, self.kemi, self.folake):
                    self.assertEqual(who.get(self.at + chart).status, 200)
                for who in (admin, stranger, waiting):
                    self.assertEqual(who.get(self.at + chart).status, 404)
                self.assertEqual(Browser(self.s).get(self.at + chart).status, 401)

    def test_a_caregiver_in_two_circles_sees_each_owners_own(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 10)))
        other = self.coach.new_circle("Bola")
        self.coach.add_caregiver(other, self.sade_id, "zz-alias", owner_alias="Uncle")
        self.coach.allow_caregiver(other, self.sade_id)
        self.assertIn("3,000 yesterday", self.page())
        page = self.sade.get(f"/people/{other}")
        self.assertIn("Uncle", page.text)
        self.assertNotIn("Steps", page.text)


class UsualTests(unittest.TestCase):
    TODAY = date(2026, 12, 8)

    def test_a_watch_not_seen_for_30_days_no_longer_decides(self):
        walked = {self.TODAY: 3}
        self.assertFalse(usual.is_enough(self.TODAY, {self.TODAY - timedelta(days=30): 9}, walked))
        self.assertTrue(usual.is_enough(self.TODAY, {self.TODAY - timedelta(days=31): 9}, walked))

    def test_weights_are_compared_only_with_one_from_about_2_weeks_before(self):
        weights = lambda *days: [(self.TODAY - timedelta(days=d), Weight("w", MIDNIGHT - timedelta(days=d), kg)) for d, kg in days]
        self.assertAlmostEqual(two_weeks_change(weights((0, 71), (7, 90), (13, 70), (17, 60))), 1)
        self.assertIsNone(two_weeks_change(weights((0, 71), (7, 70), (18, 70))))
        self.assertIsNone(two_weeks_change([]))


class HoursTests(Overviews):
    def test_a_long_record_counts_for_the_hours_it_spans(self):
        there = self.coach.circle(self.circle).overview
        self.send(steps("a", self.at_hour(1, 9), 500, minutes=180, offset=0), steps("b", self.at_hour(2, 9), 0, minutes=600, offset=0))
        self.assertEqual(there._hours("steps", MIDNIGHT - timedelta(days=5), timezone.utc), {date(2026, 12, 7): 3})


if __name__ == "__main__":
    unittest.main()
