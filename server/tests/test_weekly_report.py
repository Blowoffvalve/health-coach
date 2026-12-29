"""The weekly report: every Monday after waking, this week against the week before (weight, eating against the target,
steps, sleep, glucose), and the budget recalibrated from the real weight trend, never below 1,500."""
import unittest
from datetime import date, datetime, timedelta, timezone

from tests.harness import PHONE, Server, sample, steps
from tests.test_meals import Api
from tests.test_sleep_quiet import SLEEP, session, upload
from tests.test_morning_summary import every_5_min, glucose
from tests.test_budget import burned
from coach.model import MealItem

# The report goes on Monday 14 Dec 2026. "This week" is Mon 7 - Sun 13 Dec, the week before Mon 30 Nov - Sun 6 Dec.
MONDAY = date(2026, 12, 14)


def utc(day: date, hour=0, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)


def days_before(n):
    """The `n` days before MONDAY, oldest first."""
    return [MONDAY - timedelta(days=k) for k in range(n, 0, -1)]


THIS_WEEK = days_before(7)
WEEK_BEFORE = days_before(14)[:7]


class WeeklyReport(unittest.TestCase):
    """The phone's zone is UTC. The clock starts at 05:00 on Monday; the set night is 23:00-07:00. No profile, so a
    day's burn is Fitbit's alone."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(MONDAY, 5)))
        self.api = Api(self, self.s)
        self.token = self.api.token
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})

    def eat(self, day, kcal, hour=13):
        self.s.model.items = [MealItem("egusi soup with eba", kcal)]
        self.api.meal(time=utc(day, hour), zone="UTC")

    def weigh(self, day, kg):
        self.api.ok("POST", "/weights", {"weight_kg": kg, "zone": "UTC", "time": utc(day, 7).isoformat()})

    def burn(self, days, kcal):
        """Fitbit's total calories, `kcal` for each whole day."""
        upload(self.s, self.token, *[burned(f"burn-{d}", utc(d), utc(d + timedelta(days=1)), kcal) for d in days])

    def wake_up(self):
        """Steps from 07:10 on Monday reach the server at 07:30: the user is up."""
        self.s.clock.now = utc(MONDAY, 7, 30)
        upload(self.s, self.token, steps("up", utc(MONDAY, 7, 10), 300, source=PHONE, offset=0))

    def reports(self, day=MONDAY):
        sent = self.s.call("GET", f"/notifications?zone=UTC&date={day}", token=self.token)[1]["notifications"]
        return [(m["time"], m["title"], m["body"]) for m in sent if m["kind"] == "weekly"]

    def run_until(self, until):
        while self.s.clock.now < until:
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)


def rise(peak_steps):
    """A day's glucose from 12:00 to 16:00 on a flat 100, rising 10 every 5 min after the 13:00 meal for
    `peak_steps` readings, then back down to 100."""
    def value(i):
        k = i - 12  # 13:00 is the 13th reading
        return 100 + 10 * max(0, min(k, 2 * peak_steps - k))
    return value


class TimingAndContent(WeeklyReport):
    def log_two_weeks(self):
        # The week before: 2,000 kcal a day, 5,000 steps, 7 h nights, a meal rise to 150 (+50); 90.0 kg on Wednesday.
        # This week: 1,800 kcal a day, 6,000 steps, 7 h 30 min nights, a rise to 140 (+40); 89.5 kg on Wednesday.
        # Both weeks burn 2,500 a day: a 2,000 target.
        records = []
        for week, kcal, walked, wake, peak in ((WEEK_BEFORE, 2000, 5000, 0, 5), (THIS_WEEK, 1800, 6000, 30, 4)):
            for d in week:
                self.eat(d, kcal)
                records.append(steps(f"steps-{d}", utc(d, 10), walked, offset=0))
                records.append(session(f"night-{d}", utc(d - timedelta(days=1), 23), utc(d, 6, wake)))
                records += glucose(every_5_min(utc(d, 12), utc(d, 16), rise(peak)))
        upload(self.s, self.token, *records)
        self.burn(WEEK_BEFORE + THIS_WEEK, 2500)
        self.weigh(WEEK_BEFORE[2], 90.0)
        self.weigh(THIS_WEEK[2], 89.5)

    def test_monday_after_waking_every_metric_against_the_week_before(self):
        self.log_two_weeks()
        self.run_until(utc(MONDAY, 7, 30))
        self.assertEqual(self.reports(), [], "not before the user is up")
        self.wake_up()
        self.run_until(utc(MONDAY, 12))
        self.assertEqual(self.reports(), [(
            "2026-12-14T07:30:00.000Z", "Your weekly report",
            "7-13 Dec, with the week before in brackets. "
            "Weight: 89.5 kg on average (90.0), down 0.5 kg. "
            "Eaten: 1,800 kcal a day against a 2,000 target, 7 days logged (2,000 against 2,000, 7 days). "
            "Steps: 6,000 a day (5,000). "
            "Sleep: 7 h 30 min a night (7 h 0 min). "
            "Glucose: 100% in 70-140 (98%), mean 103 mg/dL (105), variability 9% (12%). "
            "After meals: +40 mg/dL on average over 7 meals (+50 over 7). "
            "Target unchanged: it recalibrates from your weight once there are 2 weeks of weigh-ins, at least 3.")])

    def test_a_weight_from_a_scale_counts_as_a_typed_one_does(self):
        self.log_two_weeks()
        upload(self.s, self.token, sample("weight", "w", utc(THIS_WEEK[3], 7), offset=0, kg=88.5))
        self.wake_up()
        self.run_until(utc(MONDAY, 12))
        self.assertIn("Weight: 89.0 kg on average (90.0), down 1.0 kg.", self.reports()[0][2])

    def test_only_on_mondays(self):
        self.log_two_weeks()
        self.s.clock.now = utc(MONDAY + timedelta(days=1), 7, 30)
        upload(self.s, self.token, steps("tue", utc(MONDAY + timedelta(days=1), 7, 10), 300, source=PHONE, offset=0))
        self.run_until(utc(MONDAY + timedelta(days=1), 12))
        self.assertEqual(self.reports(MONDAY + timedelta(days=1)), [])

    def test_without_glucose_this_week_the_week_before_still_shows_in_full(self):
        upload(self.s, self.token, *glucose(every_5_min(utc(WEEK_BEFORE[0], 12), utc(WEEK_BEFORE[0], 16), rise(5))))
        self.wake_up()
        self.run_until(utc(MONDAY, 8))
        (_, _, body), = self.reports()
        self.assertIn("Glucose: none (98% in 70-140, mean 105, variability 12%).", body)

    def test_with_nothing_logged_it_says_so(self):
        self.wake_up()
        self.run_until(utc(MONDAY, 8))
        self.assertEqual([body for _, _, body in self.reports()], [
            "7-13 Dec, with the week before in brackets. "
            "Weight: none (none). Eaten: none logged (none). Steps: none (none). "
            "Target unchanged: it recalibrates from your weight once there are 2 weeks of weigh-ins, at least 3."])


FOUR_WEEKS = days_before(28)  # Mon 16 Nov - Sun 13 Dec


class Recalibration(WeeklyReport):
    """Worked examples over the four weeks before the report: one meal a day, Fitbit's burn each day, a weigh-in each
    morning losing (or gaining) the same each day. The burn that explains the trend is what was eaten plus 7,700 kcal
    for each kg lost; the correction is that less the estimated burn, at most 150 kcal/day a week."""

    def four_weeks(self, eaten, burn, kg_a_day, logged_days=FOUR_WEEKS):
        for d in logged_days:
            self.eat(d, eaten)
        self.burn(FOUR_WEEKS, burn)
        for k, d in enumerate(FOUR_WEEKS):
            self.weigh(d, round(90 - kg_a_day * k, 2))

    def report(self):
        self.wake_up()
        self.run_until(utc(MONDAY, 8))
        self.s.clock.now = utc(MONDAY, 8)
        (_, _, body), = self.reports()
        return body[body.index("Target"):]

    def today(self, burned_by_8):
        """Today's budget at 08:00, with Fitbit's `burned_by_8` kcal since midnight: 3x that is the day's raw burn."""
        upload(self.s, self.token, burned("today", utc(MONDAY), utc(MONDAY, 8), burned_by_8))
        return self.api.ok("GET", "/today?zone=UTC")["budget"]

    def test_weight_falling_slower_than_predicted_lowers_the_target_by_at_most_150_a_week(self):
        # 2,000 eaten, 2,500 burned: a 500 kcal/day deficit should lose 0.45 kg a week. Weight falls 0.02 kg a day
        # (0.14 a week), which 2,000 + 0.02 x 7,700 = 2,154 explains: 346 under the estimate, so -150 this week.
        self.four_weeks(eaten=2000, burn=2500, kg_a_day=0.02)
        self.assertEqual(self.report(),
                         "Target: 150 kcal a day lower from today (2,000 to 1,850 on a day like last week). "
                         "Weight fell 0.14 kg a week, where eating 2,000 kcal a day against an estimated burn of "
                         "2,500 would lose 0.45.")
        # Fitbit's 2,400 today, corrected by -150, is a 2,250 burn: less the 500 deficit, a 1,750 target.
        self.assertEqual(self.today(burned_by_8=800), {"eaten": 0, "target": 1750, "remaining": 1750,
                                                       "basis": "fitbit", "burn": 2250})
        self.assertEqual(self.api.ok("GET", "/settings/budget")["burn_correction"], -150)
        # Yesterday's budget stays as it was.
        self.assertEqual(self.api.ok("GET", f"/meals?zone=UTC&date={THIS_WEEK[-1]}")["budget"]["target"], 2000)

    def test_weight_falling_faster_than_predicted_raises_the_target(self):
        # 0.1 kg a day (0.70 a week) is 2,000 + 770 = 2,770 burned: 270 over the estimate, so +150 this week.
        self.four_weeks(eaten=2000, burn=2500, kg_a_day=0.1)
        self.assertEqual(self.report(),
                         "Target: 150 kcal a day higher from today (2,000 to 2,150 on a day like last week). Weight "
                         "fell 0.70 kg a week, where eating 2,000 kcal a day against an estimated burn of 2,500 would "
                         "lose 0.45.")
        self.assertEqual(self.today(burned_by_8=800)["target"], 2050)

    def test_close_to_the_prediction_the_target_stays(self):
        # 0.06 kg a day is 2,000 + 462 = 2,462: 38 under the estimate, too little to act on.
        self.four_weeks(eaten=2000, burn=2500, kg_a_day=0.06)
        self.assertEqual(self.report(),
                         "Target unchanged: weight fell 0.42 kg a week, close to the 0.45 that eating 2,000 kcal a day "
                         "against an estimated burn of 2,500 would lose.")
        self.assertEqual(self.today(burned_by_8=800)["target"], 1900)

    def test_a_correction_never_takes_the_target_below_1500(self):
        # Burn 2,100, deficit 500: a 1,600 target. Weight rises 0.01 kg a day: 2,000 - 77 = 1,923 explains it, 177
        # under the estimate, so -150; 1,450 would be under 1,500, even with the floor setting at 1,200.
        self.api.ok("PUT", "/settings/budget", {"floor": 1200})
        self.four_weeks(eaten=2000, burn=2100, kg_a_day=-0.01)
        self.assertEqual(self.report(),
                         "Target: 100 kcal a day lower from today (1,600 to 1,500 on a day like last week, as low as "
                         "recalibrating goes). Weight rose 0.07 kg a week, where eating 2,000 kcal a day against an "
                         "estimated burn of 2,100 would lose 0.09.")
        self.assertEqual(self.today(burned_by_8=700)["target"], 1500)

    def test_it_keeps_moving_week_by_week_from_where_it_got_to(self):
        self.four_weeks(eaten=2000, burn=2500, kg_a_day=0.02)
        self.report()
        # A week on, the same trend: -150 again, to -300.
        next_monday = MONDAY + timedelta(days=7)
        week = [MONDAY + timedelta(days=k) for k in range(7)]
        self.s.clock.now = utc(next_monday, 5)
        for d in week:
            self.eat(d, 2000)
            self.weigh(d, round(90 - 0.02 * (28 + (d - MONDAY).days), 2))
        self.burn(week, 2500)
        self.s.clock.now = utc(next_monday, 7, 30)
        upload(self.s, self.token, steps("up2", utc(next_monday, 7, 10), 300, source=PHONE, offset=0))
        self.run_until(utc(next_monday, 8))
        (_, _, body), = self.reports(next_monday)
        # The estimate it now compares with is the corrected one: 2,500 - 150 = 2,350, which would lose 0.32 kg a week.
        self.assertEqual(body[body.index("Target"):],
                         "Target: 150 kcal a day lower from today (1,850 to 1,700 on a day like last week). "
                         "Weight fell 0.14 kg a week, where eating 2,000 kcal a day against an estimated burn of "
                         "2,350 would lose 0.32.")
        self.assertEqual(self.api.ok("GET", "/settings/budget")["burn_correction"], -300)

    def test_too_few_days_of_meals_logged_leaves_it(self):
        self.four_weeks(eaten=2000, burn=2500, kg_a_day=0.02, logged_days=FOUR_WEEKS[::3])
        self.assertEqual(self.report(),
                         "Target unchanged: meals were logged on 10 of the last 28 days, and recalibrating needs at "
                         "least half.")

    def test_without_any_burn_it_speaks_of_measured_calories_only_to_someone_with_a_watch(self):
        for d in FOUR_WEEKS:
            self.eat(d, 2000)
            self.weigh(d, 90)
        report = self.report()
        self.assertEqual(report, "Target unchanged: there is no burn estimate to recalibrate (no profile).")
        self.s.clock.now = utc(MONDAY + timedelta(days=7), 5)
        for d in THIS_WEEK:
            self.eat(d + timedelta(days=7), 2000)
        upload(self.s, self.token, steps("fitbit", utc(MONDAY + timedelta(days=7), 7, 10), 300, offset=0))
        self.run_until(utc(MONDAY + timedelta(days=7), 8))
        self.assertIn("Sleep: none (none).", self.reports(MONDAY + timedelta(days=7))[0][2])
        self.assertNotIn("Glucose", self.reports(MONDAY + timedelta(days=7))[0][2])
        self.assertIn("(no profile, no measured calories)", self.reports(MONDAY + timedelta(days=7))[0][2])

    def test_weekly_weigh_ins_are_enough(self):
        # The app asks once a week (issue #48): three Monday weigh-ins over the four weeks, falling 0.14 kg a week, as in
        # the slower-than-predicted example, lower the target by the same 150.
        for d in FOUR_WEEKS:
            self.eat(d, 2000)
        self.burn(FOUR_WEEKS, 2500)
        for k, d in enumerate(FOUR_WEEKS[7::7]):
            self.weigh(d, round(90 - 0.14 * k, 2))
        self.assertTrue(self.report().startswith("Target: 150 kcal a day lower from today"))

    def test_without_two_weeks_of_weigh_ins_it_leaves_it(self):
        # Weigh-ins every day of the last 13 days: not yet two weeks.
        for d in FOUR_WEEKS:
            self.eat(d, 2000)
        self.burn(FOUR_WEEKS, 2500)
        for d in days_before(13):
            self.weigh(d, 90)
        self.assertEqual(self.report(), "Target unchanged: it recalibrates from your weight once there are 2 weeks "
                                        "of weigh-ins, at least 3.")
        self.assertEqual(self.api.ok("GET", "/settings/budget")["burn_correction"], 0)


if __name__ == "__main__":
    unittest.main()
