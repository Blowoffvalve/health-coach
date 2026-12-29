"""What measured a record, whose device is whose, and that a watch, band or sensor is mentioned only to someone who has one (#163)."""
import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import FITBIT, LINGO, PHONE, Server, sample, steps
from tests.test_not_up import NotUp
from tests.test_notifications import Rules, prompt
from tests.test_overview import Overviews

SAMSUNG = "com.sec.android.app.shealth"
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
FITBIT_DELAYS = "Fitbit steps, heart rate and calories within minutes; sleep, HRV and resting heart rate ~15 min after you wake"


class Devices(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=NOW, rules=[]))
        self.token = self.s.pair()

    def send(self, *records):
        status, answer = self.s.call("POST", "/samples", {"zone": "UTC", "samples": list(records)}, token=self.token)
        self.assertEqual(status, 200, answer)

    def get(self, path):
        status, answer = self.s.call("GET", path, token=self.token)
        self.assertEqual(status, 200, answer)
        return answer

    def walked(self, source, device=None, ago=timedelta(hours=1), key="s"):
        record = steps(key, NOW - ago, 500, source=source, offset=0)
        return record if device is None else {**record, "device_type": device}

    def has_watch(self):
        return self.get("/settings/sleep")["has_watch"]


class RecordTests(Devices):
    def test_what_measured_a_record_is_kept(self):
        for device in ("watch", "band", "phone", "scale", "unknown"):
            self.send(self.walked(SAMSUNG, device))
            self.assertEqual([r["device_type"] for r in self.get("/samples?type=steps")["samples"]], [device])

    def test_a_record_that_doesnt_say_or_says_something_new_is_unknown(self):
        # Refused, the phone would send it again for ever.
        for said in ({}, {"device_type": None}, {"device_type": "ring"}, {"device_type": ["watch"]}):
            with self.subTest(said):
                self.send({**self.walked(SAMSUNG), **said})
                self.assertEqual(self.get("/samples?type=steps")["samples"][0]["device_type"], "unknown")


class WhoseTests(Devices):
    def test_a_watch_or_band_is_theirs_once_it_has_sent_something(self):
        self.assertFalse(self.has_watch())
        self.send(self.walked(SAMSUNG, "phone"), self.walked(PHONE, key="p"), self.walked(SAMSUNG, key="u"), self.walked(SAMSUNG, "scale", key="k"))
        self.assertFalse(self.has_watch())
        for device in ("watch", "band"):
            self.send(self.walked(SAMSUNG, device))
            self.assertTrue(self.has_watch())

    def test_a_fitbit_that_names_no_type_counts_by_its_app(self):
        self.send(self.walked(FITBIT, "phone"))
        self.assertFalse(self.has_watch())
        for app in (FITBIT, "com.fitbit.FitbitMobile"):
            self.send(self.walked(app))
            self.assertTrue(self.has_watch())

    def test_a_weight_in_the_fitbit_app_isnt_a_watch(self):
        # Typed in there, or from a scale.
        self.send(sample("weight", "k", NOW - timedelta(hours=1), offset=0, kg=80.4))
        self.assertFalse(self.has_watch())

    def test_it_is_theirs_until_30_days_without_anything_and_again_with_the_next_reading(self):
        self.send(self.walked(SAMSUNG, "watch", ago=timedelta(0)))
        self.s.clock.advance(days=29, hours=23)
        self.assertTrue(self.has_watch())
        self.s.clock.advance(hours=1)
        self.assertFalse(self.has_watch())
        self.send(steps("n", self.s.clock.now, 5, source=SAMSUNG) | {"device_type": "watch"})
        self.assertTrue(self.has_watch())


class WordingTests(Devices):
    def test_how_late_readings_are_is_said_only_of_devices_they_have(self):
        self.send(self.walked(PHONE))
        self.assertEqual((self.get("/status")["delays"], self.get("/today")["steps_delay"]), ([], None))
        self.send(self.walked(SAMSUNG, "watch", key="w"))  # nobody has measured how late it is
        self.assertEqual((self.get("/status")["delays"], self.get("/today")["steps_delay"]), ([], None))
        self.send(self.walked(FITBIT, key="f"), sample("blood_glucose", "g", NOW - timedelta(hours=3), source=LINGO, mg_dl=100))
        self.assertEqual(self.get("/status")["delays"], [FITBIT_DELAYS, "Lingo glucose ~3 h"])
        self.assertEqual(self.get("/today")["steps_delay"], "5–20 min")
        self.s.call("PUT", "/settings/modules", {"glucose": False}, token=self.token)
        self.assertEqual(self.get("/status")["delays"], [FITBIT_DELAYS])

    def test_after_30_days_a_device_is_gone_from_the_sync_status(self):
        self.send(self.walked(FITBIT), sample("blood_glucose", "g", NOW, source=LINGO, mg_dl=100))
        self.assertTrue(self.get("/status")["has_watch"])
        self.s.clock.advance(days=31)
        self.send(steps("p", self.s.clock.now - timedelta(hours=1), 5, source=PHONE))
        status = self.get("/status")
        self.assertEqual((status["has_watch"], status["delays"], [t["source"] for t in status["types"]]), (False, [], [PHONE]))

    def test_today_says_whether_they_have_a_watch(self):
        self.assertFalse(self.get("/today")["has_watch"])
        self.send(self.walked(FITBIT))
        self.assertTrue(self.get("/today")["has_watch"])


class PageTests(Overviews):
    def test_the_features_page_names_what_a_watch_measures_only_with_one(self):
        said = lambda: self.folake.get("/people/mine/features").text
        self.send(steps("p", self.at_hour(0, 9), 500, source=SAMSUNG) | {"device_type": "phone"})
        self.assertIn("Always on: steps and reminders.", said())
        self.send(self.wore(0, 1))
        self.assertIn("Always on: steps, sleep, heart rate and reminders.", said())


class UsualTests(Overviews):
    def test_a_heart_rate_the_phone_measured_doesnt_make_days_go_by_a_watch(self):
        once = [{**r, "source": SAMSUNG, "device_type": "phone"} for r in self.wore(1, 1)]
        self.send(*(self.walked(n, 3000) for n in range(1, 64)), once)
        self.assertNotIn("Some may be missing", self.page("/steps"))


class NotUpTests(NotUp):
    def heart_of(self, ago, **device):
        at = self.s.clock.now - ago
        self.send({**sample("heart_rate", f"h{at}", at, at + timedelta(minutes=1), source=SAMSUNG, offset=0,
                            series=[{"time": at.isoformat(), "bpm": 60}]), **device})

    def test_a_heart_rate_the_phone_measured_isnt_a_watch(self):
        self.heart_of(timedelta(days=1), device_type="phone")
        self.pushes(9)
        self.assertNotIn("atch", self.told("sade"))

    def test_a_watch_whose_delay_nobody_measured_is_never_said_to_be_off_the_wrist(self):
        # Its readings may only be late.
        self.heart_of(timedelta(hours=5), device_type="watch")
        self.pushes(9)
        self.assertNotIn("atch", self.told("sade"))

    def test_nor_is_a_fitbit_that_measures_no_heart_rate(self):
        self.send(steps("f", self.s.clock.now - timedelta(days=1), 500, offset=0))
        self.pushes(9)
        self.assertNotIn("atch", self.told("sade"))


class TimingTests(Devices):
    def quiet_for(self, source, **device):
        """How many minutes after a sleep session ends the coach stays quiet, with no steps since."""
        rules = Rules()
        ends = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
        with Server(start=ends, rules=[rules]) as s:
            token = s.pair()
            night = sample("sleep", "n", ends - timedelta(hours=7), ends, source=source, offset=0, stages=[])
            self.assertEqual(s.call("POST", "/samples", {"zone": "UTC", "samples": [{**night, **device}]}, token=token)[0], 200)
            for minutes in range(0, 400, 10):
                rules.proposals = [prompt("walk", f"walk:{minutes}", "A short walk?")]
                s.coach.tick()
                if s.call("GET", "/notifications?zone=UTC", token=token)[1]["notifications"]:
                    return minutes
                s.clock.advance(minutes=10)

    def test_the_quiet_after_a_night_is_as_long_as_its_device_needs(self):
        self.assertEqual(self.quiet_for(FITBIT), 120)
        self.assertEqual(self.quiet_for(SAMSUNG, device_type="watch"), 180)

    def test_how_old_burn_may_be_depends_on_its_device(self):
        self.s.call("PUT", "/profile", {"sex": "male", "age": 40, "height_cm": 175, "weight_kg": 80}, token=self.token)
        basis = lambda: self.get("/today")["budget"]["basis"]
        burned = lambda source: sample("calories_burned", source, NOW - timedelta(hours=10), NOW - timedelta(hours=4), source=source, kcal=900)
        self.send(burned(FITBIT))
        self.assertEqual(basis(), "profile")
        self.send({**burned(SAMSUNG), "device_type": "watch"})
        self.assertEqual(basis(), "fitbit")


if __name__ == "__main__":
    unittest.main()
