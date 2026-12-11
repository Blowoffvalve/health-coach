import base64
import unittest
from datetime import datetime, timedelta, timezone

from coach.model import MealItem
from tests.harness import Server

CST = timezone(timedelta(hours=-6))


def at(hour, minute=0, day=8, tz=CST):
    return datetime(2026, 12, day, hour, minute, tzinfo=tz)


# Worked examples (Mifflin-St Jeor x 1.2 sedentary, minus 500):
# man, 35, 180 cm, 90 kg: BMR 10*90 + 6.25*180 - 5*35 + 5 = 1855; x1.2 = 2226; -500 = 1726.
MAN = {"sex": "male", "age": 35, "height_cm": 180, "weight_kg": 90}
# woman, 60, 155 cm, 55 kg: BMR 550 + 968.75 - 300 - 161 = 1057.75; x1.2 = 1269; -500 = 769 -> floor 1500.
SMALL_WOMAN = {"sex": "female", "age": 60, "height_cm": 155, "weight_kg": 55}

PHOTO = base64.b64encode(b"\xff\xd8 not really a jpeg").decode()


class Api:
    def __init__(self, test, server):
        self.test, self.s, self.token = test, server, server.pair()

    def ok(self, method, path, body=None):
        status, answer = self.s.call(method, path, body, token=self.token)
        self.test.assertEqual(status, 200, answer)
        return answer

    def meal(self, caption=None, time=None, zone="America/Chicago"):
        body = {"photo": PHOTO, "mime": "image/jpeg", "caption": caption, "zone": zone}
        if time:
            body["time"] = time.isoformat()
        return self.ok("POST", "/meals", body)

    def budget(self, zone="America/Chicago"):
        return self.ok("GET", f"/today?zone={zone}")["budget"]


class ProfileTests(unittest.TestCase):
    def test_profile_sets_the_daily_target(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            self.assertEqual(api.budget(), {"eaten": 0, "target": 1726, "remaining": 1726})
            self.assertEqual(api.ok("GET", "/profile"), MAN)

    def test_target_never_goes_below_1500(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", SMALL_WOMAN)
            self.assertEqual(api.budget()["target"], 1500)

    def test_before_onboarding_there_is_no_target(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.assertEqual(api.budget(), {"eaten": 0, "target": None, "remaining": None})
            self.assertEqual(api.ok("GET", "/profile")["sex"], None)

    def test_a_profile_with_a_missing_or_silly_field_is_refused(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for bad in ({**MAN, "sex": "x"}, {**MAN, "age": None}, {**MAN, "height_cm": 18}, {**MAN, "weight_kg": "90"}):
                self.assertEqual(s.call("PUT", "/profile", bad, token=api.token)[0], 400, bad)
            self.assertEqual(api.budget()["target"], None)


class MealTests(unittest.TestCase):
    def test_a_meal_photo_comes_back_itemised_and_counts_against_the_budget(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            answer = api.meal(caption="2 wraps of pounded yam")
            self.assertEqual(answer["meal"]["items"], [{"name": "egusi soup", "kcal": 650},
                                                      {"name": "pounded yam", "kcal": 550}])
            self.assertEqual(answer["meal"]["total_kcal"], 1200)
            self.assertEqual(answer["meal"]["caption"], "2 wraps of pounded yam")
            self.assertEqual(answer["meal"]["time"], "2026-12-08T13:00:00-06:00")
            self.assertEqual(answer["budget"], {"eaten": 1200, "target": 1726, "remaining": 526})
            self.assertEqual(api.budget(), answer["budget"])

    def test_meals_add_up_and_remaining_can_go_negative(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            api.meal()
            s.model.items = [MealItem("jollof rice", 700)]
            api.meal()
            self.assertEqual(api.budget(), {"eaten": 1900, "target": 1726, "remaining": -174})

    def test_when_the_model_call_fails_no_meal_is_saved(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            s.model.fail = True
            status, answer = s.call("POST", "/meals", {"photo": PHOTO, "zone": "America/Chicago"}, token=api.token)
            self.assertEqual(status, 502)
            self.assertIn("error", answer)
            self.assertEqual(api.budget()["eaten"], 0)

    def test_a_meal_without_a_photo_is_refused_before_calling_the_model(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for bad in ({}, {"photo": ""}, {"photo": "not base64!"}):
                self.assertEqual(s.call("POST", "/meals", bad, token=api.token)[0], 400, bad)
            self.assertEqual(s.model.seen, [])

    def test_the_photo_and_caption_reach_the_model(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.meal(caption="  egusi and semo ")
            self.assertEqual(s.model.seen, [(base64.b64decode(PHOTO), "image/jpeg", "egusi and semo")])

    def test_a_meal_counts_on_the_day_it_was_eaten_in_the_phones_zone(self):
        # 23:30 in Chicago on the 7th is 05:30 UTC on the 8th: it belongs to the 7th there.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            answer = api.meal(time=at(23, 30, day=7))
            self.assertEqual(answer["meal"]["time"], "2026-12-07T23:30:00-06:00")
            self.assertEqual(answer["budget"]["eaten"], 0)
            api.meal(time=at(0, 15))
            self.assertEqual(api.budget()["eaten"], 1200)
            # Seen from Lagos (UTC+1) it is already 20:00 on the 8th, and both meals fall on the 8th there.
            self.assertEqual(api.budget(zone="Africa/Lagos")["eaten"], 2400)

    def test_without_a_zone_today_follows_the_phones_last_upload(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("POST", "/samples", {"zone": "America/Chicago", "samples": []})
            answer = api.ok("POST", "/meals", {"photo": PHOTO})
            self.assertEqual(answer["meal"]["time"], "2026-12-08T13:00:00-06:00")


class EstimateTimingTests(unittest.TestCase):
    """How long the model takes to estimate a meal: the ~15 s target is checked against these."""

    def test_a_logged_meal_says_how_long_its_estimate_took(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            s.model.takes = 7.25
            self.assertEqual(api.meal()["meal"]["estimate_ms"], 7250)

    def test_every_estimate_is_timed_including_failures(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            s.model.takes = 6
            api.meal()
            s.clock.advance(minutes=5)
            s.model.fail, s.model.takes = True, 25
            s.call("POST", "/meals", {"photo": PHOTO}, token=api.token)
            timings = api.ok("GET", "/estimates")
            self.assertEqual(timings["recent"], [
                {"time": "2026-12-08T19:05:00.000Z", "ms": 25000, "ok": False, "error": "model unavailable"},
                {"time": "2026-12-08T19:00:00.000Z", "ms": 6000, "ok": True, "error": None},
            ])
            self.assertEqual((timings["count"], timings["failed"]), (2, 1))

    def test_summary_gives_median_90th_percentile_and_slowest(self):
        # Nearest-rank percentiles over [4, 8, 12, 20] s: median is the 2nd (8 s), 90th the 4th (20 s).
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for seconds in (12, 4, 20, 8):
                s.model.takes = seconds
                api.meal()
            timings = api.ok("GET", "/estimates")
            self.assertEqual((timings["median_ms"], timings["p90_ms"], timings["max_ms"]), (8000, 20000, 20000))
            self.assertEqual(timings["over_15s"], 1)

    def test_failed_estimates_are_left_out_of_the_percentiles(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            s.model.takes = 5
            api.meal()
            s.model.fail, s.model.takes = True, 25
            s.call("POST", "/meals", {"photo": PHOTO}, token=api.token)
            timings = api.ok("GET", "/estimates")
            self.assertEqual((timings["median_ms"], timings["max_ms"], timings["over_15s"]), (5000, 5000, 0))

    def test_before_any_estimate_the_summary_is_empty(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.assertEqual(api.ok("GET", "/estimates"), {
                "count": 0, "failed": 0, "median_ms": None, "p90_ms": None, "max_ms": None, "over_15s": 0,
                "recent": []})


if __name__ == "__main__":
    unittest.main()
