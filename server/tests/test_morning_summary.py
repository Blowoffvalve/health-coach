"""The morning summary: once a day after waking, model-written from last night's sleep, overnight glucose and
yesterday's calories and steps, with the clinician flags added whatever the model wrote."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import LINGO, PHONE, Server, sample, steps
from tests.test_meals import MAN, Api
from tests.test_notifications import Rules, prompt
from tests.test_sleep_quiet import SLEEP, session, upload


def utc(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def glucose(values, source=LINGO):
    """Glucose samples from {time: mg/dL}."""
    return [sample("blood_glucose", f"g-{source}-{t.isoformat()}", t, source=source, offset=0, mg_dl=v)
            for t, v in values.items()]


def every_5_min(start, end, value):
    """{time: value} every 5 min from `start` up to `end`; `value` a number, or a function of the index."""
    out, t, i = {}, start, 0
    while t < end:
        out[t] = value(i) if callable(value) else value
        t, i = t + timedelta(minutes=5), i + 1
    return out


# Yesterday's dinner at 19:00 on a flat 100: up 10 every 5 min to 160 at 19:30, back down to 100 by 20:00.
DINNER = {utc(19, 5 * k, day=7): 100 + 10 * min(k, 12 - k) for k in range(1, 12)}
# Yesterday from 09:00 on 100, with dinner's rise; overnight from 23:00 alternating 95 and 105 (mean 100, CV 5%), as
# far as Lingo has sent it, up to 04:45: 70 readings overnight.
DAY = {**every_5_min(utc(9, day=7), utc(23, day=7), 100), **DINNER}
OVERNIGHT = every_5_min(utc(23, day=7), utc(4, 50), lambda i: 95 if i % 2 == 0 else 105)
NIGHT = session("night", utc(23, day=7), utc(6, 30))

QUIET_FACTS = {
    "date": "2026-12-08",
    "sleep": {"asleep_minutes": 450, "from": "23:00", "to": "06:30"},
    "overnight_glucose": {"readings": 70, "from": "23:00", "to": "04:45", "mean_mg_dl": 100,
                          "time_in_70_140_pct": 100, "cv_pct": 5.0, "lowest_mg_dl": 95},
    "yesterday": {"eaten_kcal": 1200, "target_kcal": 1726, "steps": 8000,
                  "biggest_meal_rise": {"meal_at": "19:00", "rise_mg_dl": 60, "peak_mg_dl": 160,
                                        "peak_clipped": False, "back_to_baseline_min": 55}},
}


class MorningSummary(unittest.TestCase):
    """The phone's zone is UTC, so local times are the UTC ones. The clock starts at 05:00 on the 8th; yesterday's
    meal (1200 kcal by the fake model, against the profile's 1726 target) and 8000 steps are already logged."""

    def setUp(self):
        self.s = self.enterContext(Server(start=utc(5)))
        self.api = Api(self, self.s)
        self.token = self.api.token
        self.api.ok("PUT", "/profile", MAN)
        self.api.meal(time=utc(19, day=7), zone="UTC")
        upload(self.s, self.token, steps("yesterday", utc(12, day=7), 8000, offset=0))

    def run_until(self, until, uploads=()):
        """Ticks every 5 min up to `until`, uploading each (at, records) as the clock passes `at`."""
        pending = sorted(uploads, key=lambda u: u[0])
        while self.s.clock.now < until:
            while pending and pending[0][0] <= self.s.clock.now:
                upload(self.s, self.token, *pending.pop(0)[1])
            self.s.coach.tick()
            self.s.clock.advance(minutes=5)

    def summaries(self):
        """Summaries sent, over every day, as (time sent, title, body, screen)."""
        out = []
        for day in ("2026-12-08", "2026-12-09"):
            out += [(m["time"], m["title"], m["body"], m["screen"]) for m in self.s.call(
                "GET", f"/notifications?zone=UTC&date={day}", token=self.token)[1]["notifications"]
                    if m["kind"] == "summary"]
        return out

    def woke_at_0630(self, extra=()):
        """The night 23:00-06:30 lands at 07:00 with steps since 06:40, after glucose up to 04:45."""
        self.run_until(utc(11), [(utc(5), glucose(DAY)),
                                 (utc(7), [NIGHT, steps("up", utc(6, 40), 300, source=PHONE, offset=0)]),
                                 (utc(6, 55), glucose(OVERNIGHT) + list(extra))])


class TimingAndContent(MorningSummary):
    def test_once_after_waking_written_by_the_model_from_the_nights_and_yesterdays_numbers(self):
        # Up since 06:40: it goes as soon as the night lands, as for the weigh-in.
        self.run_until(utc(11), [(utc(5), glucose(DAY) + glucose(OVERNIGHT)),
                                 (utc(7), [NIGHT, steps("up", utc(6, 40), 300, source=PHONE, offset=0)])])
        self.assertEqual(self.summaries(), [("2026-12-08T07:00:00.000Z", "Your morning summary",
                                             self.s.model.summary, "home")])
        self.assertEqual(len(self.s.model.summaries), 1)
        facts = self.s.model.summaries[0]
        self.assertEqual(facts["overnight_glucose"]["to"], "04:45")
        self.assertEqual(facts, QUIET_FACTS)

    def test_it_waits_for_the_nights_sleep_to_land(self):
        # Up at 07:20 (steps after the set 07:00 wake); the night 23:00-07:10 lands at 08:10, and the
        # summary goes then, with the night in it.
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.run_until(utc(11), [(utc(5), glucose(DAY) + glucose(OVERNIGHT)),
                                 (utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)]),
                                 (utc(8, 10), [session("night", utc(23, day=7), utc(7, 10))])])
        self.assertEqual([sent for sent, _, _, _ in self.summaries()], ["2026-12-08T08:10:00.000Z"])
        self.assertEqual(self.s.model.summaries[0]["sleep"], {"asleep_minutes": 490, "from": "23:00", "to": "07:10"})

    def test_it_goes_at_once_when_the_night_lands_and_the_user_is_up_whatever_other_prompts_wait_for(self):
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        night = session("night", utc(23, day=7), utc(7))
        self.run_until(utc(9), [(utc(7, 25), [night, steps("up", utc(7, 5), 300, offset=0)])])
        self.assertEqual([t for t, *_ in self.summaries()], ["2026-12-08T07:25:00.000Z"])

    def test_without_the_night_it_goes_two_hours_after_the_user_was_up(self):
        # Steps from 07:20 show the user up: two hours on, 09:20, it goes without the night.
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.run_until(utc(11), [(utc(5), glucose(DAY) + glucose(OVERNIGHT)),
                                 (utc(7, 35), [steps("up", utc(7, 20), 400, offset=0)])])
        self.assertEqual([sent for sent, _, _, _ in self.summaries()], ["2026-12-08T09:20:00.000Z"])
        facts = self.s.model.summaries[0]
        self.assertIsNone(facts["sleep"])
        # The set night, 23:00 to 07:00, is the overnight stretch.
        self.assertEqual((facts["overnight_glucose"]["from"], facts["overnight_glucose"]["readings"]), ("23:00", 70))

    def test_a_late_wake_defers_it_and_it_still_waits_for_the_night(self):
        # Sleeping in: no steps until 09:20 (uploaded 09:35), the night 23:00-09:10 lands at 09:50. The wait for the
        # night counts from 09:20, when the user was up, not the set 07:00: it goes at 09:50, with the night.
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.run_until(utc(12), [(utc(9, 35), [steps("up", utc(9, 20), 400, offset=0)]),
                                 (utc(9, 50), [session("night", utc(23, day=7), utc(9, 10))])])
        self.assertEqual([sent for sent, _, _, _ in self.summaries()], ["2026-12-08T09:50:00.000Z"])
        self.assertEqual(self.s.model.summaries[0]["sleep"]["to"], "09:10")

    def test_sleeping_in_until_the_afternoon_still_gets_it(self):
        # Up at 13:00, no night from the Fitbit: two hours on, at 15:00, without it.
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.run_until(utc(17), [(utc(13, 15), [steps("late", utc(13), 400, offset=0)])])
        self.assertEqual([sent for sent, _, _, _ in self.summaries()], ["2026-12-08T15:00:00.000Z"])

    def test_not_without_signs_of_waking(self):
        self.api.ok("PUT", "/settings/sleep", {**SLEEP, "zone": "UTC"})
        self.run_until(utc(23))
        self.assertEqual(self.summaries(), [])

    def test_without_glucose_or_meals_the_facts_say_so(self):
        upload(self.s, self.token, *glucose({utc(12, day=1) - timedelta(days=3): 100}))  # a sensor that has been quiet for a while
        self.s.clock.now = utc(5, day=9)
        self.run_until(utc(11, day=9), [(utc(7, day=9), [session("night2", utc(23), utc(6, 30, day=9)),
                                                         steps("up", utc(6, 40, day=9), 300, offset=0)])])
        facts = self.s.model.summaries[-1]
        self.assertIsNone(facts["overnight_glucose"])
        self.assertEqual(facts["yesterday"], {"eaten_kcal": 0, "target_kcal": 1726, "steps": 0,
                                              "biggest_meal_rise": None})

    def test_without_a_watch_or_sensor_it_doesnt_say_their_readings_havent_arrived(self):
        self.s.model.summary_fail = True
        self.s.clock.now += timedelta(days=40)
        morning = self.s.clock.now
        upload(self.s, self.token, steps("y", morning - timedelta(hours=17), 8000, source=PHONE, offset=0))
        self.api.ok("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": "UTC"})
        self.run_until(morning + timedelta(hours=6), [(morning + timedelta(hours=2, minutes=20),
                       [steps("up", morning + timedelta(hours=2, minutes=5), 300, source=PHONE, offset=0)])])
        facts = self.s.model.summaries[-1]
        self.assertFalse({"sleep", "overnight_glucose"} & facts.keys())
        day = f"{morning:%Y-%m-%d}"
        [body] = [m["body"] for m in self.s.call("GET", f"/notifications?zone=UTC&date={day}", token=self.token)[1]["notifications"]
                  if m["kind"] == "summary"]
        self.assertTrue(body.startswith("Yesterday: "), body)

    def test_the_template_goes_when_the_model_fails(self):
        self.s.model.summary_fail = True
        self.woke_at_0630()
        self.assertEqual(self.summaries(), [(
            "2026-12-08T07:00:00.000Z", "Your morning summary",
            "Slept 7 h 30 min (23:00-06:30). Overnight glucose averaged 100 mg/dL, 100% in 70-140, variability 5% "
            "(readings up to 04:45 so far). Yesterday: 1200 kcal eaten against a 1726 target, 8000 steps. Biggest rise "
            "after a meal: +60 mg/dL after 19:00, back to baseline in 55 min.", "home")])

    def test_model_text_that_fails_the_tone_check_is_replaced_by_the_template(self):
        self.s.model.summary = "You overate yesterday. Skip breakfast to make up for it."
        self.woke_at_0630()
        (_, _, body, _), = self.summaries()
        self.assertTrue(body.startswith("Slept 7 h 30 min"), body)

    def test_the_model_is_asked_once_even_when_the_days_cap_holds_the_summary_back(self):
        # Ten walks already sent today: the summary waits (all day, if need be) without asking the model each tick.
        walks = Rules()
        walks.proposals = [prompt("walk", f"walk:{n}") for n in range(10)]
        self.s.coach.rules.append(walks)
        self.woke_at_0630()
        self.assertEqual(self.summaries(), [])
        self.assertEqual(len(self.s.model.summaries), 1)


class ClinicianFlags(MorningSummary):
    """Each rule on synthetic glucose that meets it, and on glucose that just misses it."""

    def flags(self, values):
        """The flags' text in the summary sent after `values` are uploaded with the night's glucose ("" for none)."""
        self.woke_at_0630(glucose(values))
        (_, _, body, _), = self.summaries()
        # The flags are added after whatever the model wrote, so they can't be left out.
        self.assertTrue(body.startswith(self.s.model.summary), body)
        return body.removeprefix(self.s.model.summary).strip()

    def test_a_low_while_awake_is_flagged(self):
        # Yesterday afternoon, a slow slide to 62 and back.
        low = {utc(14, 5 * k, day=7): v for k, v in enumerate([85, 78, 72, 66, 62, 64, 70, 80])}
        self.assertEqual(self.flags(low), (
            "Glucose read 62 mg/dL at 14:20 yesterday, under 70 and not from lying on the sensor. Worth telling your "
            "clinician, and sooner if you felt shaky, sweaty or unwell."))

    def test_a_single_reading_under_70_is_noise(self):
        self.assertEqual(self.flags({utc(14, day=7): 64}), "")

    def test_70_is_not_a_low_and_a_low_older_than_30_hours_is_not_flagged_again(self):
        old = {utc(0, 5 * k, day=7): v for k, v in enumerate([80, 66, 62, 64, 80])}  # 31 h before 07:00
        self.assertEqual(self.flags({**old, utc(14, day=7): 70, utc(14, 5, day=7): 70}), "")

    def test_a_fast_drop_while_awake_is_flagged(self):
        drop = {utc(14, 5 * k, day=7): v for k, v in enumerate([100, 75, 58, 60, 98])}
        self.assertTrue(self.flags(drop).startswith("Glucose read "))

    def test_a_fast_drop_in_the_night_that_stays_low_over_an_hour_is_flagged(self):
        stays = {utc(1, 55): 100, **every_5_min(utc(2), utc(3, 15), 62), utc(3, 15): 98}
        self.assertTrue(self.flags(stays).startswith("Glucose read "))

    def test_a_compression_low_in_the_night_is_not(self):
        # At 02:00, a drop from 100 to 58 in ten minutes while asleep, then straight back: lying on the sensor.
        drop = {utc(1, 55): 100, utc(2, 0): 75, utc(2, 5): 58, utc(2, 10): 60, utc(2, 15): 98, utc(2, 20): 100}
        self.assertEqual(self.flags(drop), "")

    def test_a_slow_low_in_the_night_is_flagged(self):
        # A slow slide through the night is a real low, asleep or not.
        slide = {utc(2, 5 * k): v for k, v in enumerate([90, 86, 82, 78, 74, 71, 68, 66, 67, 70, 75])}
        self.assertTrue(self.flags(slide).startswith("Glucose read "))

    def test_repeated_readings_over_250_are_flagged_and_one_alone_is_not(self):
        self.assertEqual(self.flags({utc(20, 30, day=7): 255}), "")

    def test_a_peak_at_200_is_marked_clipped(self):
        # Lingo through Health Connect stops at 200: dinner's peak is "200 or more".
        self.woke_at_0630(glucose({utc(19, 30, day=7): 200}))
        rise = self.s.model.summaries[0]["yesterday"]["biggest_meal_rise"]
        self.assertEqual((rise["peak_mg_dl"], rise["peak_clipped"]), (200, True))

    def test_the_template_says_a_clipped_peak_is_a_lower_bound(self):
        self.s.model.summary_fail = True
        self.woke_at_0630(glucose({utc(19, 30, day=7): 200}))
        self.assertIn("+100 mg/dL or more after 19:00", self.summaries()[0][2])

    def test_the_flags_go_in_the_message_but_not_to_the_model(self):
        self.woke_at_0630(glucose({utc(20, 30, day=7): 255, utc(20, 35, day=7): 262}))
        self.assertNotIn("flags", self.s.model.summaries[0])
        self.assertIn("over 250", self.summaries()[0][2])

    def test_two_readings_over_250(self):
        self.assertEqual(self.flags({utc(20, 30, day=7): 255, utc(20, 35, day=7): 262}),
                         "Glucose read over 250 mg/dL 2 times in the last day. Please contact your clinician about it.")

    def test_fasting_trending_at_126_or_more_is_flagged(self):
        # 03:00-06:00 at 130 on the 5th and 6th, 120 on the 7th: a median of 130. This morning's 03:00-04:45 so far
        # (95-105) is under 2 h of readings, not a morning yet: counted, it would bring the median down to 120.
        fasting = {**every_5_min(utc(3, day=5), utc(6, day=5), 130), **every_5_min(utc(3, day=6), utc(6, day=6), 130),
                   **every_5_min(utc(3, day=7), utc(6, day=7), 120)}
        self.assertEqual(self.flags(fasting), (
            "Overnight (fasting) glucose has been 126 mg/dL or more on recent mornings (a median of 130 over the last 3). "
            "Please book a check with your clinician."))

    def test_fasting_under_126_on_most_recent_mornings_is_not(self):
        # 130 on the 5th, 120 on the 6th and 7th.
        fasting = every_5_min(utc(3, day=5), utc(6, day=5), 130)
        for day in (6, 7):
            fasting.update(every_5_min(utc(3, day=day), utc(6, day=day), 120))
        self.assertEqual(self.flags(fasting), "")


if __name__ == "__main__":
    unittest.main()
