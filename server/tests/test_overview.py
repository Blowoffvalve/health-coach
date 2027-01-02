"""The overview of an owner's last days, and the charts behind it, as caregivers see them (#136)."""
import re
import unittest
from datetime import date, datetime, timedelta, timezone

from coach import usual
from coach.overview import two_weeks_change
from coach.weights import Weight
from tests.harness import Browser, FITBIT, LINGO, sample, steps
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

    def glucose(self, days_ago, *values, hour=7, source=LINGO):
        """From 40 minutes past the hour, 5 minutes apart."""
        return [sample("blood_glucose", f"g{days_ago}-{hour}-{n}-{source}", self.at_hour(days_ago, hour) + timedelta(minutes=40 + 5 * n), offset=0,
                       source=source, mg_dl=v) for n, v in enumerate(values)]

    def turn_glucose(self, on):
        self.assertEqual(self.ask(self.phone, "PUT", "/settings/modules", {"glucose": on})[0], 200)

    def page(self, chart=""):
        page = self.sade.get(self.at + chart)
        self.assertEqual(page.status, 200, page.text)
        return page.text


class OverviewTests(Overviews):
    def test_what_nobody_has_measured_has_no_line(self):
        text = self.page()
        for word in ("Steps", "Resting heart rate", "Weight", "Sleep", "Glucose", "oxygen", "SpO2", "watch", "band"):
            self.assertNotIn(word, text)
        self.assertIn("The phone hasn’t sent anything yet.", text)
        for chart in ("steps", "sleep", "heart-rate", "weight", "blood-oxygen"):
            page = self.sade.get(f"{self.at}/{chart}")
            self.assertEqual(page.status, 410)
            self.assertIn("Nothing has been recorded lately", page.text)

    def test_each_number_stands_with_what_its_chart_shows(self):
        # Yesterday was a Monday.
        self.send(*(self.walked(1 + 7 * n, 3900) for n in range(1, 6)), self.walked(1, 2200),
                  *(self.rested(n, 67) for n in range(2, 8)), self.rested(1, 68), *(self.slept(n, 7) for n in range(1, 6)), self.slept(0, 6 + 5 / 6))
        self.weighed(14, 71.7), self.weighed(1, 71.4)
        text = self.page()
        for line in ("Mum’s phone last sent data just now.", "Steps 2,200 Yesterday. Line across: the usual", "Resting heart rate 68 Yesterday. Shaded: the usual",
                     "Weight 71.4 kg Yesterday", "Sleep 6 h 50 min Last night"):
            self.assertIn(line, text)
        self.assertNotIn("Usually about 3,900", text)
        self.assertNotIn("2 weeks ago", text)

    def test_home_and_the_overview_say_the_same_usual_sleep(self):
        # Long nights from more than 4 weeks ago count in neither.
        self.send(*(self.slept(n, 7) for n in range(1, 6)), *(self.slept(n, 10) for n in range(30, 50)))
        self.assertEqual(self.ask(self.phone, "GET", "/activity?zone=UTC")[1]["sleep"]["usual"], 420)
        self.assertIn("about 7 h a night", self.page("/sleep"))

    def test_a_day_not_in_yet_isnt_called_low(self):
        self.send(*(self.walked(n, 3000) for n in range(2, 8)))
        self.assertIn("Steps No reading Yesterday", self.page())

    def test_the_other_pages_are_still_reachable(self):
        for page in ("medicines", "lab-reports", "features", "changes", "copy", "home"):
            if page != "medicines":
                self.assertIn(f'href="{self.at}/{page}"', self.sade.get(self.at).html)
        kemis = self.kemi.get(self.at)
        self.assertIn("Aunty", kemis.text)
        self.assertNotIn(f"{self.at}/features", kemis.html)


class SmallChartTests(Overviews):
    """The charts on the owner's own page (#186)."""

    def tile(self, chart):
        """The HTML of the one that opens this page."""
        return self.sade.get(self.at).find(rf'(<a class="tile" href="{self.at}/{chart}">.*?</a>)')

    def said(self, chart):
        """What a screen reader says of it."""
        return re.search(r'role="img" aria-label="([^"]+)"', self.tile(chart))[1]

    def test_each_opens_its_page(self):
        self.send(self.walked(1, 3000), self.rested(1, 67), self.slept(0, 7))
        self.weighed(1, 71.4)
        for chart in ("steps", "heart-rate", "sleep", "weight"):
            self.assertIn("<svg", self.tile(chart))
            self.assertEqual(self.sade.get(f"{self.at}/{chart}").status, 200)

    def test_steps_have_the_usual_across_each_day_and_grey_without_readings(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 64) if n != 3))
        tile = self.tile("steps")
        self.assertEqual([tile.count(f'class="{c}"') for c in ("mark", "gap", "usual")], [6, 1, 7])
        self.assertIn("Friday 3,000, usually about 3,000; Saturday no reading, usually about 3,000; Sunday 3,000", self.said("steps"))

    def test_without_a_usual_none_is_drawn_or_mentioned(self):
        self.send(self.walked(1, 3000), self.rested(1, 67))
        for chart in ("steps", "heart-rate"):
            self.assertNotRegex(self.tile(chart), "(?i)usual|band")

    def test_a_partial_day_of_steps_says_so(self):
        self.send(*(self.walked(n, 3000) for n in range(2, 64)), self.walked(1, 1100, hours=2))
        self.assertIn("Steps 1,100 Yesterday. Some may be missing", self.page())
        self.assertIn("Monday 1,100, some may be missing, usually about 3,000", self.said("steps"))

    def test_the_line_of_heart_rates_is_never_drawn_across_a_missing_day(self):
        self.send(*(self.rested(n, 67) for n in range(1, 20) if n != 4))
        tile = self.tile("heart-rate")
        self.assertEqual([tile.count(f'class="{c}"') for c in ("mark", "gap", "band")], [6, 1, 1])
        self.assertEqual(re.search(r'class="trend" d="([^"]+)"', tile)[1].count("M"), 2)
        self.assertIn("The usual is about 62 to 72. Tuesday 67;", self.said("heart-rate"))
        self.assertIn("Friday no reading", self.said("heart-rate"))

    def test_no_heart_rate_yesterday(self):
        self.send(*(self.rested(n, 67) for n in range(2, 20)))
        self.assertIn("Resting heart rate No reading Yesterday. Shaded: the usual", self.page())

    def test_a_heart_rate_only_from_before_the_days_shown(self):
        self.send(self.rested(10, 67))
        self.assertEqual(self.tile("heart-rate").count('class="gap"'), 7)

    def test_sleep_runs_from_falling_asleep_to_waking_up(self):
        self.send(self.slept(1, 7), sample("sleep", "a", self.at_hour(0, -2), self.at_hour(0, 1), offset=0, stages=[]),
                  sample("sleep", "b", self.at_hour(0, 2), self.at_hour(0, 6.5), offset=0, stages=[]))
        tile = self.tile("sleep")
        # Up for an hour last night: two pieces, and as long as they are together.
        self.assertEqual([tile.count(f'class="{c}"') for c in ("mark", "gap", "goal")], [3, 5, 2])
        self.assertIn("Monday 7 h, from 11 pm to 6 am; Tuesday 7 h 30 min, from 10 pm to 6:30 am", self.said("sleep"))
        self.assertIn("Sleep 7 h 30 min Last night", self.page())

    def test_weight_goes_back_3_months(self):
        for n, kg in ((1, 71.4), (30, 72.5), (85, 72), (100, 90)):
            self.weighed(n, kg)
        self.assertEqual(self.said("weight"), "The last 3 months, from 72.0 kg on 14 September to 71.4 kg yesterday. All between 71.4 and 72.5 kg")

    def test_a_weight_from_long_ago_has_no_chart(self):
        self.weighed(60, 72)
        self.assertNotIn("Weight", self.page())

    def test_a_single_weight(self):
        self.weighed(2, 71.4)
        self.assertIn("Weight 71.4 kg On Sunday", self.page())
        self.assertEqual(self.said("weight"), "71.4 kg on Sunday")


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
        self.assertIn("Usually about 3,000 a day", text)
        self.assertIn("compared with every day of the last 8 weeks", text)

    def test_fewer_steps_are_said_plainly(self):
        self.send(*(self.walked(n, 3000 if n > 7 else 1500) for n in range(1, 64)))
        self.assertIn("Fewer steps than usual", self.page("/steps"))

    def test_a_day_with_too_little_data_isnt_low_and_changes_no_usual(self):
        self.send(*(self.walked(n, 3000) for n in range(3, 64)), self.walked(2, 40, hours=2))
        text = self.page("/steps")
        self.assertIn("Sun 40 Some may be missing", text)
        self.assertIn("Mon – Nothing recorded", text)
        self.assertIn("Steps are about the same as usual", text)
        self.assertEqual(self.coach.circle(self.circle).overview.usual_steps(timezone.utc, date(2026, 12, 13)), (3000, True))

    def test_few_steps_on_a_day_with_enough_data_do_count(self):
        self.send(*(self.walked(n, 300) for n in range(1, 64)))
        self.assertNotIn("Some may be missing", self.page("/steps"))

    def test_with_a_watch_it_goes_by_how_long_it_was_worn(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 64)), self.wore(1, 7), *(self.wore(n, 8) for n in range(2, 8)))
        text = self.page("/steps")
        self.assertIn("Mon 3,000 Some may be missing", text)
        self.assertEqual(text.count("Some may be missing"), 1)

    def test_days_before_the_first_watch_go_by_the_steps(self):
        self.send(*(self.walked(n, 3000) for n in range(1, 64)), self.wore(1, 8))
        self.assertNotIn("Some may be missing", self.page("/steps"))

    def test_sleep(self):
        self.send(*(self.slept(n, 7) for n in range(7, 20)), *(self.slept(n, 6.25) for n in range(1, 7)), self.slept(0, 2))
        text = self.page("/sleep")
        self.assertIn("Sleep is shorter than usual", text)
        self.assertIn("Tue 2h 00 Some may be missing", text)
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
        self.assertIn("Blood oxygen (SpO2) 93–98% today", self.page())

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
            self.assertNotRegex(self.page(chart).lower(), "wrong|danger|warning|stroke|diabet|disease|emergency")


class GlucoseTests(Overviews):
    """The approved wireframe `cg-c-glu` (#326)."""

    def setUp(self):
        super().setUp()
        self.turn_glucose(True)

    def drawn(self):
        """The upright chart."""
        return self.sade.get(f"{self.at}/glucose").find(r'(<svg viewBox="0 0 320 .*?</svg>)')

    def said(self):
        """What a screen reader says of it."""
        return re.search(r'aria-label="([^"]+)"', self.drawn())[1]

    def written(self):
        """The numbers on it, without the days' names."""
        return [t for t in re.findall(r"<text[^>]*>([^<]+)</text>", self.drawn()) if t not in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")]

    def test_each_days_lowest_and_highest_and_the_newest_reading(self):
        self.send(self.glucose(0, 88, 121, 104), self.glucose(2, 96), self.glucose(6, 82, 138), self.glucose(7, 61))
        self.assertIn("Glucose 104 mg/dL, today at 7:50 am", self.page())
        text = self.page("/glucose")
        self.assertIn("Mum’s glucose", text)
        for line in ("Each day’s lowest and highest reading, in mg/dL.", "Shaded: 70 to 140.", "Newest reading: 104, today at 7:50 am.",
                     "Lying on the sensor can make a reading too low."):
            self.assertIn(line, text)
        self.assertEqual(self.said(), "Lowest and highest glucose a day, in mg/dL, with 70 to 140 shaded: Wednesday 82 to 138; Thursday no reading; "
                                      "Friday no reading; Saturday no reading; Sunday 96; Monday no reading; Tuesday 88 to 121")
        self.assertEqual(self.written(), ["138", "82", "?", "?", "?", "96", "?", "121", "88"])
        self.assertEqual(self.drawn().count('class="band"'), 1)
        # For large text, newest first.
        self.assertIn("Tue 88 to 121 Mon No reading Sun 96", text)
        rows = self.sade.get(f"{self.at}/glucose").find(r'<div class="week"><div class="bars ranges">(.*?)<div class="tile">')
        # An empty day is grey, without the shaded range, which could be taken for its readings.
        self.assertEqual([rows.count(f'class="{c}"') for c in ("band", "gap")], [3, 4])

    def test_a_day_the_sensor_cut_off_is_200_or_more(self):
        self.send(self.glucose(1, 80, 200), self.glucose(0, 199.98))
        self.assertIn("Monday 80 to 200 or more; Tuesday 200 or more", self.said())
        self.assertEqual(self.written()[-3:], ["200+", "80", "200+"])
        self.assertIn("Newest reading: 200 or more, today at 7:40 am.", self.page("/glucose"))

    def test_a_sensor_that_reads_higher_is_shown_as_it_is(self):
        self.send(self.glucose(0, 90, 263, source="com.example.sensor"))
        self.assertIn("Tuesday 90 to 263", self.said())
        self.assertNotIn("or more", self.page("/glucose"))

    def test_all_of_it_stays_on_the_chart(self):
        self.send(self.glucose(0, 31, 402, source="com.example.sensor"))
        top, height = map(float, re.search(r'class="mark" x="[^"]+" y="([^"]+)" width="[^"]+" height="([^"]+)"', self.drawn()).groups())
        self.assertGreaterEqual(top, 16)
        # The number under it is clear of the day's name.
        self.assertLessEqual(top + height + 13, 190 - 4 - 11)

    def test_two_sensors_are_never_mixed_and_a_change_hides_no_day(self):
        self.send(self.glucose(1, 90, 100, 110), self.glucose(0, 95, hour=6), self.glucose(0, 80, 120, source="com.example.sensor"))
        self.assertIn("Monday 90 to 110; Tuesday 80 to 120", self.said())

    def test_the_newest_reading_is_of_any_sensor_or_meter(self):
        # The meter has fewer readings that day, so the bar is the sensor's.
        self.send(self.glucose(0, 88, 121, 104), self.glucose(0, 150, hour=13, source="com.example.meter"))
        self.assertIn("Glucose 150 mg/dL, today at 1:40 pm", self.page())
        self.assertIn("Newest reading: 150, today at 1:40 pm.", self.page("/glucose"))
        self.assertIn("Tuesday 88 to 121", self.said())
        self.assertEqual(self.ask(self.phone, "GET", "/today?zone=UTC")[1]["glucose"]["mg_dl"], 150)

    def test_only_while_it_is_on(self):
        self.send(self.glucose(0, 100))
        self.turn_glucose(False)
        self.assertNotIn("Glucose", self.page())
        page = self.sade.get(f"{self.at}/glucose")
        self.assertEqual(page.status, 410)
        self.assertIn("Glucose is turned off", page.text)

    def test_only_with_a_reading_in_the_days_shown(self):
        self.send(self.glucose(7, 100))
        self.assertNotIn("Glucose", self.page())
        self.assertEqual(self.sade.get(f"{self.at}/glucose").status, 410)

    def test_everyone_in_the_circle_and_nobody_else_sees_it(self):
        self.send(self.glucose(0, 100))
        for who in (self.sade, self.kemi, self.folake):
            self.assertIn(f'href="{self.at}/glucose"', who.get(self.at).html)
            self.assertEqual(who.get(f"{self.at}/glucose").status, 200)
        for who in (self.browser(self.coach.new_person("zz-account", admin=True)), self.browser(self.caregiver(allowed=False))):
            self.assertEqual(who.get(f"{self.at}/glucose").status, 404)

    def test_nothing_says_what_a_reading_means(self):
        self.send(self.glucose(0, 55, 200), *(self.glucose(n, 100) for n in range(1, 7)))
        for chart in ("", "/glucose"):
            text = self.page(chart).lower().replace("lying on the sensor can make a reading too low.", "")
            self.assertNotRegex(text, r"\b(good|bad|low|lower|high|higher|normal|usual|fine|target|doctor|above|below|wrong|danger|diabetes)\b")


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
        self.assertIn("Steps 3,000 Yesterday", self.page())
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
