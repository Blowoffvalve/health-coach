"""Changes worth mentioning to the doctor, on the owner's page: when there is one, leaving its days out (#138), and
counting them again (#199)."""
import json
import re
import sqlite3
import unittest
from contextlib import closing
from datetime import date, timedelta

from coach import nudges
from coach.blood_pressure import Day, Target
from tests.test_blood_pressure import Pressure
from tests.test_missed_doses import FCM
from tests.test_overview import MIDNIGHT, Overviews

TODAY = date(2026, 12, 8)  # a Tuesday
WORTH = "Worth mentioning to the doctor"
# Diseases, danger, and anything that sounds like a verdict.
NEVER = r"wrong|danger|warning|serious|urgent|risk|abnormal|problem|worr|emergency|ambulance|disease|illness|infection|failure|stroke|diabet|dement|depress|apn"


def days(values):
    """How many days ago -> what was measured, as dates."""
    return {TODAY - timedelta(days=ago): value for ago, value in values.items()}


class StepsRule(unittest.TestCase):
    def nudge(self, recent, normal=lambda day: 4000):
        """`recent`: how many days ago -> steps, None for a day without enough data."""
        walked = days({ago: normal(TODAY - timedelta(days=ago)) for ago in range(1, 90)} | recent)
        return nudges.steps(TODAY, {day: n for day, n in walked.items() if n is not None})

    def test_40_percent_fewer_for_3_days(self):
        n = self.nudge({1: 2400, 2: 2400, 3: 2400})
        self.assertEqual([(r.day.day, r.value, r.usual) for r in n.days], [(5, 2400, 4000), (6, 2400, 4000), (7, 2400, 4000)])
        self.assertAlmostEqual(n.change, -0.4)

    def test_a_little_less_or_for_2_days_only_is_none(self):
        self.assertIsNone(self.nudge({1: 2401, 2: 2400, 3: 2400}))
        self.assertIsNone(self.nudge({1: 2400, 2: 2400}))

    def test_each_day_is_against_its_own_weekday(self):
        # Quiet from Friday to Sunday, every week.
        quiet = lambda day: 1000 if day.weekday() in (4, 5, 6) else 6000
        self.assertIsNone(self.nudge({}, quiet))
        self.assertIsNone(self.nudge({1: 6000, 2: 1000, 3: 1000, 4: 1000}, quiet))
        self.assertIsNotNone(self.nudge({1: 3000, 2: 500, 3: 500}, quiet))

    def test_with_too_few_of_that_weekday_there_is_none(self):
        # Compared with all days, the quiet weekend of someone new would be called a change.
        new = days({ago: 1000 if (TODAY - timedelta(days=ago)).weekday() in (4, 5, 6) else 6000 for ago in range(2, 23)})
        self.assertIsNone(nudges.steps(TODAY - timedelta(days=1), new))

    def test_days_missing_in_between_neither_count_nor_end_it(self):
        self.assertIsNone(self.nudge({1: 1000, 2: None, 3: 1000}))
        n = self.nudge({1: 1000, 2: None, 3: 1000, 4: 1000})
        self.assertEqual((len(n.days), n.is_running), (3, False))

    def test_it_ends_once_a_day_is_as_usual_or_the_days_are_over_a_week_ago(self):
        self.assertIsNone(self.nudge({1: 3900, 2: 1000, 3: 1000, 4: 1000}))
        self.assertIsNone(self.nudge({**dict.fromkeys(range(1, 6), None), 6: 1000, 7: 1000, 8: 1000}))

    def test_a_longer_change_is_followed_back(self):
        self.assertEqual(len(self.nudge({ago: 1000 for ago in range(1, 13)}).days), 12)


class HeartRule(unittest.TestCase):
    def nudge(self, recent, since=28):
        return nudges.heart(TODAY, days({ago: 60 for ago in range(max(recent) + 1, since + 1)} | recent))

    def test_10_more_for_5_days(self):
        n = self.nudge({ago: 70 for ago in range(1, 6)})
        self.assertEqual((len(n.days), n.usual, n.change), (5, 60, 10))
        self.assertIsNone(self.nudge({**{ago: 70 for ago in range(1, 6)}, 3: 69}))
        self.assertIsNone(self.nudge({ago: 75 for ago in range(1, 5)}))
        self.assertIsNone(self.nudge({ago: 45 for ago in range(1, 6)}))

    def test_with_too_few_days_there_is_none(self):
        self.assertIsNone(self.nudge({ago: 90 for ago in range(1, 6)}, since=5))


class SleepRule(unittest.TestCase):
    def nudge(self, recent, is_over=True):
        return nudges.sleep(TODAY, days({ago: 7.5 for ago in range(7, 29)} | recent), is_over)

    def test_an_hour_shorter_on_average_over_5_nights(self):
        n = self.nudge({0: 5.5, 1: 6.5, 3: 7.5, 4: 6.5, 6: 6.5})
        self.assertEqual((len(n.days), n.usual, n.change), (5, 7.5, -1))
        self.assertIsNone(self.nudge({0: 6, 1: 6.5, 3: 7.5, 4: 6.5, 6: 6.5}))
        self.assertIsNone(self.nudge({0: 4, 1: 4, 3: 4, 4: 4}))

    def test_a_night_still_going_on_doesnt_look_short(self):
        nights = {0: 3, **{ago: 6.6 for ago in range(1, 7)}}
        self.assertIsNone(self.nudge(nights, is_over=False))
        self.assertIsNotNone(self.nudge(nights))


class WeightRule(unittest.TestCase):
    def nudge(self, weights):
        return nudges.weight(TODAY, days(weights))

    def test_2_kg_either_way_within_2_weeks(self):
        self.assertAlmostEqual(self.nudge({0: 72.1, 14: 70.1}).change, 2)
        self.assertAlmostEqual(self.nudge({1: 70, 5: 71, 9: 72.5, 13: 72}).change, -2.5)
        self.assertIsNone(self.nudge({0: 71.9, 14: 70}))
        self.assertIsNone(self.nudge({0: 74, 15: 70}))
        self.assertIsNone(self.nudge({0: 70}))
        self.assertIsNone(self.nudge({}))

    def test_an_old_change_is_none(self):
        self.assertIsNone(self.nudge({15: 74, 20: 70}))


class PressureRule(unittest.TestCase):
    def nudge(self, *averages, target=Target(130, 80)):
        """`averages`: a day each, None for one without a reading."""
        return nudges.pressure([Day(TODAY - timedelta(days=ago), *(a or ())) for ago, a in enumerate(averages)], target)

    def test_above_the_target_on_most_days_measured(self):
        high, fine = (138, 78), (129, 78)
        n = self.nudge(high, high, None, high, fine, fine, None)
        self.assertEqual((n.days, n.measured), (3, 5))
        self.assertIsNone(self.nudge(high, high, fine, fine))
        self.assertIsNone(self.nudge(fine, fine, fine))

    def test_either_number_counts_and_one_at_the_target_doesnt(self):
        self.assertIsNotNone(self.nudge((120, 81), (131, 70), (120, 70)))
        self.assertIsNone(self.nudge(*[(130, 80)] * 7))

    def test_fewer_than_3_days_or_no_target_is_none(self):
        self.assertIsNone(self.nudge((150, 90), (150, 90)))
        self.assertIsNone(self.nudge(*[(150, 90)] * 7, target=None))
        self.assertIsNone(self.nudge(*[None] * 7))


class PressurePageTests(Pressure):
    def measured(self, *days_ago, upper=138):
        for ago in days_ago:
            self.watch(upper, 78, timedelta(days=ago))

    def set_target(self):
        self.sade.post(f"{self.here}/target", systolic="130", diastolic="80")

    def test_without_a_confirmed_target_there_is_none(self):
        self.measured(*range(7))
        self.assertNotIn("doctor", self.sade.get(self.at).text)
        self.set_target()
        self.assertIn(WORTH, self.sade.get(self.at).text)

    def test_it_comes_when_the_target_page_says_it_does(self):
        said = self.sade.get(f"{self.here}/target").find(r"measured on at least (\d+) days in a week, and is above the target on most of them, we’ll say it’s worth mentioning")
        least = int(said)
        self.set_target()
        self.measured(*range(least - 1))
        self.assertNotIn(WORTH, self.sade.get(self.at).text)
        self.measured(least - 1)
        self.assertIn(WORTH, self.sade.get(self.at).text)
        # Above it on half of the days, then on most.
        self.measured(*range(least, 2 * least), upper=120)
        self.assertNotIn(WORTH, self.sade.get(self.at).text)
        self.measured(2 * least)
        self.assertIn(WORTH, self.sade.get(self.at).text)

    def test_everyone_in_the_circle_sees_it_with_the_way_to_the_chart(self):
        self.measured(*range(6)), self.measured(6, upper=120), self.set_target()
        for who in (self.sade, self.tayo, self.folake):
            page = who.get(self.at)
            self.assertIn(f"{WORTH} Blood pressure was above the target on 6 of the last 7 days. See blood pressure", page.text)
            self.assertIn(f'class="b o" href="{self.here}"', page.html)

    def test_days_without_a_reading_are_left_out_of_the_count(self):
        self.measured(0, 2, 5), self.measured(3, upper=120), self.set_target()
        self.assertIn("In the last 7 days, blood pressure was above the target on 3 of the 4 days it was measured.", self.sade.get(self.at).text)

    def test_the_chart_has_every_reading_it_rests_on(self):
        self.measured(0, 1, 6), self.set_target()
        self.watch(142, 78, timedelta(days=1, hours=1))
        self.assertIn(WORTH, self.sade.get(self.at).text)
        page = self.sade.get(self.here)
        self.assertIn('aria-label="Wednesday 138 over 78, Monday 140 over 78, Tuesday 138 over 78"', page.html)
        self.assertIn("Above the target on 3 of 3 days", page.text)

    def test_readings_from_before_the_chart_bring_up_nothing(self):
        self.measured(0, 1, *range(7, 14)), self.set_target()
        self.assertNotIn(WORTH, self.sade.get(self.at).text)

    def test_turned_off_there_is_none(self):
        self.measured(*range(7)), self.set_target()
        self.sade.post(f"{self.at}/features", module="blood_pressure", on="0")
        self.assertNotIn(WORTH, self.sade.get(self.at).text)

    def test_it_names_no_disease_and_claims_no_danger(self):
        self.measured(*range(7)), self.set_target()
        card = self.sade.get(self.at).find(r'<div class="card">(<strong>Worth.*?)</div>')
        self.assertNotRegex(card.lower(), NEVER + "|hypertens|too high")
        # The guideline's own words are about "adults with high blood pressure", so the rest of the chart is checked.
        chart = self.sade.get(self.here).text.lower().replace("for most adults with high blood pressure", "")
        self.assertNotRegex(chart, NEVER + "|hypertens|high blood pressure|too high")
        self.assertNotRegex(self.sade.get(f"{self.here}/target").text.lower(), NEVER + "|hypertens|high blood pressure")

    def test_nobody_is_sent_anything(self):
        self.sade.post("/get-alerts", endpoint=FCM + "sade", zone="UTC")
        self.measured(*range(7)), self.set_target()
        self.assertIn(WORTH, self.sade.get(self.at).text)
        for _ in range(3):
            self.coach.tick()
            self.coach.send_pushes()
            self.s.clock.advance(minutes=30)
        with closing(sqlite3.connect(self.s.path)) as db:
            for title, body in db.execute("SELECT title, body FROM notification"):
                self.assertNotRegex(f"{title} {body}".lower(), "doctor|target|above")
        self.assertEqual(self.s.web_push.sent, [])


class Nudged(Overviews):
    def fewer_steps(self):
        """Saturday to Monday."""
        self.send(*(self.walked(n, 4000 if n > 3 else 2000 + n) for n in range(1, 64)))

    def all_of_them(self):
        self.fewer_steps()
        self.send(*(self.rested(n, 60 if n > 5 else 72) for n in range(1, 28)), *(self.slept(n, 8 if n > 6 else 6) for n in range(28)))
        self.weighed(10, 80), self.weighed(5, 79), self.weighed(1, 77.5)


class PageTests(Nudged):
    def test_nothing_is_said_without_a_change(self):
        self.send(*(self.walked(n, 4000) for n in range(1, 64)))
        self.assertNotIn("doctor", self.page())
        self.assertNotIn("doctor", self.page("/steps"))

    def test_the_overview_has_a_line_and_a_button_for_each(self):
        self.all_of_them()
        page = self.sade.get(self.at)
        for line in (WORTH, "Steps were lower than usual for 3 days in a row.", "Resting heart rate was higher than usual for 5 days in a row.",
                     "Sleep was shorter than usual over the last 7 days.", "Weight is 2.5 kg less than on 28 November."):
            self.assertIn(line, page.text)
        for chart in ("steps", "heart-rate", "sleep", "weight"):
            self.assertIn(f'class="b o" href="{self.at}/{chart}"', page.html)

    def test_everyone_in_the_circle_sees_it(self):
        self.fewer_steps()
        for who in (self.sade, self.kemi, self.folake):
            self.assertIn(WORTH, who.get(self.at).text)
        self.assertIn("your usual Saturday, Sunday and Monday", self.folake.get(f"{self.at}/steps").text)

    def test_the_steps_chart(self):
        self.fewer_steps()
        page = self.sade.get(f"{self.at}/steps")
        for said in ("Fewer steps than usual for 3 days in a row", "About 50% fewer than Mum’s usual Saturday, Sunday and Monday.", "Striped: well below usual.",
                     "There can be many ordinary reasons, like bad weather or a trip. If it goes on, it’s worth mentioning to the doctor.",
                     "Leave these days out"):
            self.assertIn(said, page.text)
        self.assertEqual(page.html.count('class="part lo"'), 3)

    def test_the_other_charts(self):
        self.all_of_them()
        for chart, *said in (("/heart-rate", "Resting heart rate higher than usual for 5 days in a row", "About 12 beats a minute more than Mum’s usual 60."),
                             ("/sleep", "Shorter sleep than usual over the last 7 days", "About 2 h a night less than Mum’s usual 8 h, on average over 7 nights."),
                             ("/weight", "Weight is 2.5 kg less than on 28 November", "77.5 kg yesterday. 80.0 kg on 28 November.")):
            for words in (*said, "ordinary reasons", "it’s worth mentioning to the doctor"):
                self.assertIn(words, self.page(chart))

    def test_a_weight_from_today_or_yesterday_says_so(self):
        self.weighed(1, 80), self.weighed(0, 77.5)
        self.assertIn("Weight is 2.5 kg less than yesterday.", self.page())
        chart = self.page("/weight")
        self.assertIn("Weight is 2.5 kg less than yesterday", chart)
        self.assertIn("77.5 kg today. 80.0 kg yesterday.", chart)

    def test_a_watch_that_stopped_sending_is_said_above_it(self):
        self.fewer_steps()
        # The phone has been back long enough to have sent what the watch had.
        for _ in range(8):
            self.s.clock.advance(minutes=30)
            self.send()
        text = self.page()
        self.assertLess(text.index("Mum’s watch or band isn’t sending readings"), text.index(WORTH))

    def test_days_with_too_little_data_cause_none(self):
        self.send(*(self.walked(n, 4000) for n in range(4, 64)), *(self.walked(n, 40, hours=2) for n in range(1, 4)))
        self.assertNotIn(WORTH, self.page())

    def test_it_names_no_disease_and_claims_no_danger(self):
        self.all_of_them()
        for chart in ("", "/steps", "/heart-rate", "/sleep", "/weight"):
            self.assertNotRegex(self.page(chart).lower(), NEVER)

    def test_nobody_is_sent_anything(self):
        self.sade.post("/get-alerts", endpoint=FCM + "sade", zone="UTC")
        self.all_of_them()
        self.assertIn(WORTH, self.page())
        told = lambda: self.stored("SELECT kind, title, body FROM notification")
        for _ in range(3):
            self.coach.tick()
            self.coach.send_pushes()
            self.s.clock.advance(minutes=30)
        for _, title, body in told():
            self.assertNotRegex(f"{title} {body}".lower(), "doctor|than usual|fewer|lower")
        self.assertEqual([kind for kind, *_ in told() if "alert" in kind], [])
        self.assertEqual(self.s.web_push.sent, [])

    def stored(self, sql):
        with closing(sqlite3.connect(self.s.path)) as db:
            return db.execute(sql).fetchall()


class LeftOut(Nudged):
    def give(self, chart, who=None):
        """Taps the button on the chart's page."""
        who = who or self.sade
        return who.post(f"{self.at}{chart}/reason", days=self.sade.get(self.at + chart).find(r'name="days" value="([^"]*)"'))

    def left_out(self, about="steps"):
        return self.coach.circle(self.circle).overview.explained(about)


class LeaveOutTests(LeftOut):
    def test_it_ends_the_nudge_for_those_days(self):
        self.all_of_them()
        for chart in ("/steps", "/heart-rate", "/sleep", "/weight"):
            things = "weights" if chart == "/weight" else "days"
            self.assertIn(f"Leave these {things} out", self.page(chart))
            self.assertIn(f"These {things} are left out They won’t be brought up again. OK Undo", self.give(chart).text)
            self.assertNotIn(f"Leave these {things} out", self.page(chart))
        self.assertNotIn(WORTH, self.page())
        self.assertIn("Mon 2,001 Left out", self.page("/steps"))
        self.assertIn("Steps 2,001 Yesterday. Left out", self.page())
        self.assertIn('class="out"', self.sade.get(self.at).html)
        self.assertIn("Weight 77.5 kg Yesterday. Left out", self.page())
        self.assertIn("77.5 kg yesterday, left out", self.sade.get(self.at).html)

    def test_leaving_out_one_thing_leaves_the_others(self):
        self.all_of_them()
        self.give("/steps")
        text = self.page()
        self.assertNotIn("Steps were lower", text)
        self.assertIn("Resting heart rate was higher than usual", text)

    def test_the_days_are_left_out_of_what_is_usual(self):
        # In 4 weeks from now, the last 8 weeks have 3 of these Mondays with 1,000 steps and 2 with 4,000.
        circle = self.coach.circle(self.circle)
        self.send(*(self.walked(n, 4000 if n > 21 else 1000) for n in range(1, 64)))
        usual = lambda: circle.overview.usual_steps(circle.zone, TODAY + timedelta(days=27))[0]
        self.assertEqual(usual(), 1000)
        self.give("/steps")
        self.assertEqual(usual(), 4000)
        self.send(*(self.slept(n, 4 if n < 7 else 8 if n < 18 else 7) for n in range(28)))
        on_home = lambda: self.ask(self.phone, "GET", "/activity?zone=UTC")[1]["sleep"]["usual"]
        self.assertEqual(on_home(), 7 * 60)
        self.give("/sleep")
        self.assertEqual(on_home(), 8 * 60)

    def test_new_days_can_be_brought_up_again(self):
        self.fewer_steps()
        self.give("/steps")
        for n in range(3):
            self.assertNotIn(WORTH, self.page())
            self.s.clock.advance(days=1)
            self.send(self.walked(-n, 1500))
        self.s.clock.advance(minutes=1)
        self.assertIn("Steps were lower than usual for 3 days in a row", self.page())

    def test_the_record_says_who_and_which_days(self):
        self.fewer_steps()
        self.give("/steps"), self.give_again()
        text = self.page("/changes")
        self.assertIn("You left out days from Mum’s steps From 5 December 2026 to yesterday. Today", text)
        self.assertEqual(text.count("left out"), 1)
        self.assertIn("left out days from your steps", self.folake.get(f"{self.at}/changes").text)

    def give_again(self):
        self.sade.post(f"{self.at}/steps/reason", days="2026-12-05,2026-12-06,2026-12-07")

    def test_only_who_may_change_things_can(self):
        self.fewer_steps()
        self.assertNotIn("Leave these", self.kemi.get(f"{self.at}/steps").text)
        self.assertEqual(self.give("/steps", self.kemi).status, 403)
        self.assertIn(WORTH, self.page())
        self.assertEqual(self.give("/steps", self.folake).status, 200)
        self.assertNotIn(WORTH, self.page())

    def test_days_that_make_no_sense_are_refused(self):
        for given in ("", "yesterday", "2026-12-09", "2026-10-01", "2026-12-07,2020-01-01"):
            self.assertEqual(self.sade.post(f"{self.at}/steps/reason", days=given).status, 400)
        self.assertEqual(self.coach.circle(self.circle).overview.explained("steps"), set())


class CountAgainTests(LeftOut):
    BUTTON = "Count these days again"

    def undo(self, page, who=None):
        """Taps "Undo" on the page after the tap."""
        return (who or self.sade).post(page.find(r'action="([^"]*/left-out/\d+)"'))

    def boxes(self, chart="/steps", who=None):
        """The address behind each "Count these days again"."""
        return re.findall(r'href="([^"]*/left-out/\d+)"', (who or self.sade).get(self.at + chart).html)

    def tap(self, *days, chart="/steps"):
        """A page that showed these days: how many days ago."""
        return self.sade.post(f"{self.at}{chart}/reason", days=",".join(str(TODAY - timedelta(days=n)) for n in days))

    def ago(self, *days):
        return {TODAY - timedelta(days=n) for n in days}

    def forget_days(self):
        """Makes every entry like those from before #199, with only the first and last day."""
        with closing(sqlite3.connect(self.s.path)) as db, db:
            for entry, new in db.execute("SELECT id, new_value FROM settings_change WHERE setting = 'reason'").fetchall():
                db.execute("UPDATE settings_change SET new_value = ? WHERE id = ?",
                           (json.dumps({k: v for k, v in json.loads(new).items() if k != "days"}), entry))

    def test_undo_brings_everything_back_as_it_was(self):
        self.all_of_them()
        charts = ("", "/steps", "/heart-rate", "/sleep", "/weight")
        before = [self.page(chart) for chart in charts]
        for chart in charts[1:]:
            page = self.undo(self.give(chart))
            self.assertEqual(page.status, 200)
            self.assertIn("ordinary reasons", page.text)
        self.assertEqual([self.page(chart) for chart in charts], before)

    def test_the_usual_comes_back_too(self):
        circle = self.coach.circle(self.circle)
        self.send(*(self.walked(n, 4000 if n > 21 else 1000) for n in range(1, 64)))
        usual = lambda: circle.overview.usual_steps(circle.zone, TODAY + timedelta(days=27))[0]
        page = self.give("/steps")
        self.assertEqual(usual(), 4000)
        self.undo(page)
        self.assertEqual(usual(), 1000)

    def test_the_box_says_who_and_which_days_and_asks_first(self):
        self.fewer_steps()
        self.give("/steps")
        said = "left out the days from 5 December to yesterday, when"
        page = self.sade.get(f"{self.at}/steps")
        self.assertIn(f"You {said} Mum walked less than usual. {self.BUTTON}", page.text)
        self.assertIn("last 8 weeks. Days left out don’t count towards it.", page.text)
        self.assertEqual(page.html.count('class="part lo"'), 3)
        self.assertRegex(self.folake.get(f"{self.at}/steps").text, f"{said} you walked less than usual")
        asked = self.sade.get(self.boxes()[0])
        self.assertIn(f"Count these days again? ‹ Back You {said} Mum walked less than usual. If you count them, we may suggest mentioning "
                      "this to the doctor. Yes, count them again No, leave them out", asked.text)
        self.assertEqual(self.left_out(), self.ago(1, 2, 3))
        self.undo(asked)
        self.assertEqual((self.left_out(), self.boxes()), (set(), []))

    def test_the_other_boxes(self):
        self.all_of_them()
        for chart, said in (("/heart-rate", "You left out the days from 3 December to yesterday, when Mum’s resting heart rate was higher than usual."),
                            ("/sleep", "You left out the days from 2 December to today, when Mum slept less than usual.")):
            self.give(chart)
            self.assertIn(said, self.page(chart))
            self.assertIn("a night. Days left out" if chart == "/sleep" else "Days left out don’t count towards it.", self.page(chart))

    def test_weights(self):
        self.weighed(18, 80), self.weighed(10, 80), self.weighed(5, 79), self.weighed(1, 77.5)
        self.give("/weight", self.folake)
        page = self.page("/weight")
        # The newest is left out, so nothing is said about a change.
        self.assertIn("Mum’s weight", page)
        self.assertEqual(page.count("Typed in Left out"), 3)
        self.assertRegex(page, "left out the weights from 28 November to yesterday. Count these weights again From the last 8 weeks. "
                               "Weights left out aren’t compared with the others.")
        self.assertIn("Weight 77.5 kg Yesterday. Left out", self.page())
        asked = self.sade.get(self.boxes("/weight")[0])
        self.assertIn("Count these weights again?", asked.text)
        self.assertIn("If you count them, we may suggest mentioning the change to the doctor.", asked.text)
        self.assertIn("Weight is 2.5 kg less than on 28 November", self.undo(asked).text)
        self.assertNotIn("Left out", self.page("/weight"))
        text = self.page("/changes")
        self.assertIn("You counted some of Mum’s weights again From 28 November 2026 to yesterday.", text)
        self.assertIn("left out some of their weights", text)

    def test_what_the_owner_left_out_reads_well_for_others(self):
        self.fewer_steps()
        self.give("/steps", self.folake)
        self.assertIn("Mum left out the days from 5 December to yesterday, when they walked less than usual.", self.page("/steps"))
        self.assertIn("You left out the days from 5 December to yesterday, when you walked less than usual.", self.folake.get(f"{self.at}/steps").text)

    def test_other_taps_stay_left_out_next_to_it_and_in_between(self):
        self.fewer_steps()
        self.tap(2, 3, 5), self.tap(1, 4, 6)
        first, second = self.boxes()
        self.sade.post(first)
        self.assertEqual(self.left_out(), self.ago(1, 4, 6))
        self.assertEqual(self.boxes(), [second])
        self.sade.post(second)
        self.assertEqual(self.left_out(), set())

    def test_taps_from_before_this_change_keep_apart(self):
        self.fewer_steps()
        # The second tap's first and last day are on either side of the first tap. The third is in between of those, and has its days.
        self.tap(3, 4, 5), self.tap(1, 6, 7), self.forget_days(), self.tap(2)
        boxes = self.boxes()
        for box, days in zip(boxes, ((3, 4, 5), (1, 6, 7), (2,)), strict=True):
            self.sade.post(box)
            self.assertEqual(self.left_out(), self.ago(*{1, 2, 3, 4, 5, 6, 7} - set(days)))
            self.tap(*days)

    def test_undo_counts_only_what_that_tap_added(self):
        self.fewer_steps()
        self.tap(2, 3)
        self.undo(self.tap(1, 2, 3))
        self.assertEqual(self.left_out(), self.ago(2, 3))
        # Nothing was added, so there is nothing to undo.
        page = self.tap(2, 3)
        self.assertIn("These days are left out", page.text)
        self.assertNotIn("Undo", page.text)

    def test_one_day(self):
        self.fewer_steps()
        self.assertIn("This day is left out It won’t be brought up again.", self.tap(1).text)
        self.assertIn("You left out yesterday, when Mum walked less than usual. Count this day again", self.page("/steps"))
        self.assertIn("Yes, count it again No, leave it out", self.sade.get(self.boxes()[0]).text)

    def test_from_before_this_change(self):
        self.fewer_steps()
        self.give("/steps"), self.forget_days()
        self.assertIn("You left out days from Mum’s steps", self.page("/changes"))
        self.undo(self.sade.get(self.boxes()[0]))
        self.assertEqual(self.left_out(), set())
        self.assertIn(WORTH, self.page())

    def test_partly_off_the_chart_all_its_days_count_again(self):
        self.fewer_steps()
        self.tap(*range(7, 12))
        self.assertIn("the days from 27 November to 1 December", self.page("/steps"))
        self.sade.post(self.boxes()[0])
        self.assertEqual(self.left_out(), set())

    def test_wholly_off_the_chart_it_is_refused(self):
        self.fewer_steps()
        # Already off it when it was left out: no "Undo" either.
        self.assertNotIn("Undo", self.tap(8, 9).text)
        box = self.tap(6, 7).find(r'action="([^"]*/left-out/\d+)"')
        self.assertEqual(self.boxes(), [box])
        self.s.clock.advance(days=2)
        self.send(self.walked(0, 4000))
        self.assertEqual(self.boxes(), [])
        for answer in (self.sade.get(box), self.sade.post(box)):
            self.assertEqual(answer.status, 400)
        self.assertEqual(self.left_out(), self.ago(6, 7, 8, 9))

    def test_an_undone_tap_is_over_and_the_days_can_be_left_out_again(self):
        self.fewer_steps()
        self.give("/steps")
        box = self.boxes()[0]
        self.sade.post(box)
        self.give("/steps")
        # A page left open, with the first tap.
        for answer in (self.sade.get(box), self.sade.post(box), self.sade.post(f"{self.at}/steps/left-out/999999")):
            self.assertEqual(answer.status, 410)
        self.assertEqual(self.left_out(), self.ago(1, 2, 3))
        self.assertEqual(len(self.boxes()), 1)
        self.assertNotIn(box, self.boxes())

    def test_a_tap_is_undone_only_on_its_own_chart(self):
        self.all_of_them()
        self.give("/steps")
        entry = self.boxes()[0].rsplit("/", 1)[1]
        self.assertEqual(self.sade.post(f"{self.at}/sleep/left-out/{entry}").status, 410)
        self.assertEqual(self.left_out(), self.ago(1, 2, 3))

    def test_who_cant_change_anything_sees_it_without_a_button(self):
        self.fewer_steps()
        self.give("/steps")
        text = self.kemi.get(f"{self.at}/steps").text
        self.assertIn("left out the days from 5 December to yesterday, when Aunty walked less than usual.", text)
        self.assertNotIn("Count these", text)
        box = self.boxes()[0]
        self.assertEqual([self.kemi.get(box).status, self.kemi.post(box).status], [403, 403])
        self.assertEqual(self.left_out(), self.ago(1, 2, 3))
        self.assertEqual(self.folake.post(box).status, 200)
        self.assertEqual(self.left_out(), set())

    def test_the_record_says_who_counted_them_again(self):
        self.fewer_steps()
        self.undo(self.give("/steps"), self.folake)
        self.assertIn("Mum counted days from their steps again From 5 December 2026 to yesterday.", self.page("/changes"))

    def test_nobody_is_sent_anything(self):
        self.sade.post("/get-alerts", endpoint=FCM + "sade", zone="UTC")
        self.fewer_steps()
        told = lambda: self.coach.store.read("SELECT count(*) FROM notification")
        before = told()
        self.undo(self.give("/steps"))
        self.assertEqual(told(), before)
        self.coach.send_pushes()
        self.assertEqual(self.s.web_push.sent, [])


if __name__ == "__main__":
    unittest.main()
