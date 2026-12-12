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

    def meals(self, zone="America/Chicago"):
        return self.ok("GET", f"/meals?zone={zone}")

    def budget(self, zone="America/Chicago"):
        return self.ok("GET", f"/today?zone={zone}")["budget"]


class ProfileTests(unittest.TestCase):
    def test_profile_sets_the_daily_target(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            self.assertEqual(api.budget(), {"eaten": 0, "target": 1726, "remaining": 1726, "basis": "profile", "burn": 2226})
            self.assertEqual(api.ok("GET", "/profile"), MAN)

    def test_target_never_goes_below_the_1500_floor(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", SMALL_WOMAN)
            self.assertEqual(api.budget()["target"], 1500)

    def test_before_onboarding_there_is_no_target(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.assertEqual(api.budget(), {"eaten": 0, "target": None, "remaining": None, "basis": None, "burn": None})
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
            self.assertEqual(answer["budget"], {"eaten": 1200, "target": 1726, "remaining": 526, "basis": "profile", "burn": 2226})
            self.assertEqual(api.budget(), answer["budget"])

    def test_meals_add_up_and_remaining_can_go_negative(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            api.meal()
            s.model.items = [MealItem("jollof rice", 700)]
            api.meal()
            self.assertEqual(api.budget(), {"eaten": 1900, "target": 1726, "remaining": -174, "basis": "profile", "burn": 2226})

    def test_when_the_model_call_fails_no_meal_is_saved(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            s.model.fail = True
            status, answer = s.call("POST", "/meals", {"photo": PHOTO, "zone": "America/Chicago"}, token=api.token)
            self.assertEqual(status, 502)
            self.assertIn("error", answer)
            self.assertEqual(api.budget()["eaten"], 0)

    def test_a_meal_without_a_photo_or_a_description_is_refused_before_calling_the_model(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for bad in ({}, {"photo": ""}, {"photo": "not base64!"}, {"caption": "   "},
                        {"photo": "not base64!", "caption": "rice"}):
                self.assertEqual(s.call("POST", "/meals", bad, token=api.token)[0], 400, bad)
            self.assertEqual(s.model.seen, [])

    def test_the_photo_and_caption_reach_the_model(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.meal(caption="  egusi and semo ")
            self.assertEqual(s.model.seen, [(base64.b64decode(PHOTO), "image/jpeg", "egusi and semo")])

    def test_a_description_alone_is_estimated_without_a_photo(self):
        # No plate left to photograph: "2 wraps of eba with egusi" is enough for an estimate.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            answer = api.ok("POST", "/meals", {"caption": " 2 wraps of eba with egusi ", "zone": "America/Chicago",
                                               "time": at(12, 10).isoformat()})
            self.assertEqual(s.model.seen, [(None, None, "2 wraps of eba with egusi")])
            self.assertEqual(answer["meal"]["caption"], "2 wraps of eba with egusi")
            self.assertEqual(answer["meal"]["time"], "2026-12-08T12:10:00-06:00")
            self.assertEqual(answer["meal"]["total_kcal"], 1200)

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


class MealCorrectionTests(unittest.TestCase):
    """Fixing what the model got wrong, deleting, and setting the time of a meal logged late."""

    def test_todays_meals_are_listed_oldest_first_with_the_budget(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            lunch = api.meal(caption="lunch")["meal"]
            breakfast = api.meal(caption="breakfast", time=at(8))["meal"]
            api.meal(caption="last night", time=at(21, day=7))
            listed = api.meals()
            self.assertEqual(listed["date"], "2026-12-08")
            self.assertEqual([m["id"] for m in listed["meals"]], [breakfast["id"], lunch["id"]])
            del breakfast["estimate_ms"]  # how long the model took is only in the answer to the upload
            self.assertEqual(listed["meals"][0], breakfast)
            self.assertEqual(listed["budget"], {"eaten": 2400, "target": 1726, "remaining": -674, "basis": "profile", "burn": 2226})

    def test_correcting_the_items_recounts_the_total_and_the_budget(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            meal = api.meal()["meal"]
            items = [{"name": "egusi soup", "kcal": 650}, {"name": "pounded yam, 1 wrap", "kcal": 300}]
            answer = api.ok("PUT", f"/meals/{meal['id']}", {"items": items, "zone": "America/Chicago"})
            self.assertEqual(answer["meal"]["items"], items)
            self.assertEqual(answer["meal"]["total_kcal"], 950)
            self.assertEqual(answer["budget"], {"eaten": 950, "target": 1726, "remaining": 776, "basis": "profile", "burn": 2226})
            self.assertEqual(api.meals()["meals"], [answer["meal"]])

    def test_correcting_only_the_total_keeps_the_items(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            meal = api.meal()["meal"]
            answer = api.ok("PUT", f"/meals/{meal['id']}", {"total_kcal": 800})
            self.assertEqual((answer["meal"]["items"], answer["meal"]["total_kcal"]), (meal["items"], 800))
            self.assertEqual(api.budget()["eaten"], 800)

    def test_a_bad_correction_changes_nothing(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            meal = api.meal()["meal"]
            for bad in ({"items": [{"name": "", "kcal": 100}]}, {"items": [{"name": "rice", "kcal": -5}]},
                        {"items": "rice"}, {"total_kcal": "800"}, {"total_kcal": 20000},
                        {"items": [{"name": "rice", "kcal": 100}], "total_kcal": True}):
                self.assertEqual(s.call("PUT", f"/meals/{meal['id']}", bad, token=api.token)[0], 400, bad)
            self.assertEqual(api.budget()["eaten"], 1200)
            self.assertEqual(s.call("PUT", "/meals/nope", {"total_kcal": 5}, token=api.token)[0], 404)

    def test_a_meal_moved_to_last_night_leaves_todays_budget(self):
        # Logged at 00:20 on the 9th, but eaten at 23:40 on the 8th: it belongs to the 8th.
        with Server(start=at(0, 20, day=9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            meal = api.meal()["meal"]
            self.assertEqual(api.budget()["eaten"], 1200)
            answer = api.ok("PUT", f"/meals/{meal['id']}", {"time": at(23, 40, day=8).isoformat(),
                                                              "zone": "America/Chicago"})
            self.assertEqual(answer["meal"]["time"], "2026-12-08T23:40:00-06:00")
            self.assertEqual(answer["budget"]["eaten"], 0)
            self.assertEqual(api.meals()["meals"], [])
            s.clock.advance(hours=-1)  # back on the 8th, the meal counts there
            self.assertEqual(api.budget()["eaten"], 1200)

    def test_a_meal_moved_to_last_night_is_listed_on_yesterday_and_can_be_moved_back(self):
        with Server(start=at(0, 20, day=9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            meal = api.meal()["meal"]
            api.ok("PUT", f"/meals/{meal['id']}", {"time": at(23, 40, day=8).isoformat(), "zone": "America/Chicago"})
            yesterday = api.ok("GET", "/meals?zone=America/Chicago&date=2026-12-08")
            self.assertEqual(yesterday["date"], "2026-12-08")
            self.assertEqual([m["id"] for m in yesterday["meals"]], [meal["id"]])
            self.assertEqual(yesterday["budget"], {"eaten": 1200, "target": 1726, "remaining": 526, "basis": "profile", "burn": 2226})
            api.ok("PUT", f"/meals/{meal['id']}", {"time": at(0, 5, day=9).isoformat(), "zone": "America/Chicago"})
            self.assertEqual(api.ok("GET", "/meals?zone=America/Chicago&date=2026-12-08")["meals"], [])
            self.assertEqual([m["id"] for m in api.meals()["meals"]], [meal["id"]])

    def test_a_listed_day_must_be_a_date_no_later_than_today(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for bad in ("2026-12-09", "yesterday", "2026-13-01"):
                status, _ = s.call("GET", f"/meals?zone=America/Chicago&date={bad}", token=api.token)
                self.assertEqual(status, 400, bad)
            self.assertEqual(api.ok("GET", "/meals?zone=America/Chicago&date=2026-11-30")["meals"], [])

    def test_a_meal_moved_earlier_today_stays_in_today(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            first = api.meal(caption="first")["meal"]
            late = api.meal(caption="logged late")["meal"]
            api.ok("PUT", f"/meals/{late['id']}", {"time": at(7, 30).isoformat()})
            meals = api.meals()["meals"]
            self.assertEqual([(m["id"], m["time"]) for m in meals],
                             [(late["id"], "2026-12-08T07:30:00-06:00"), (first["id"], "2026-12-08T13:00:00-06:00")])
            self.assertEqual(api.budget()["eaten"], 2400)

    def test_a_meal_can_only_move_to_earlier_today_or_yesterday(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            meal = api.meal()["meal"]
            for bad in (at(13, 30), at(23, 59, day=6), "at lunch", "2026-12-08T09:00:00"):
                time = bad if isinstance(bad, str) else bad.isoformat()
                status, _ = s.call("PUT", f"/meals/{meal['id']}", {"time": time, "zone": "America/Chicago"},
                                   token=api.token)
                self.assertEqual(status, 400, bad)
            api.ok("PUT", f"/meals/{meal['id']}", {"time": at(0, 0, day=7).isoformat(), "zone": "America/Chicago"})

    def test_a_deleted_meal_leaves_the_list_and_the_budget(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            keep = api.meal()["meal"]
            s.model.items = [MealItem("jollof rice", 700)]
            gone = api.meal()["meal"]
            answer = api.ok("DELETE", f"/meals/{gone['id']}?zone=America/Chicago")
            self.assertEqual(answer["budget"], {"eaten": 1200, "target": 1726, "remaining": 526, "basis": "profile", "burn": 2226})
            self.assertEqual([m["id"] for m in api.meals()["meals"]], [keep["id"]])
            self.assertEqual(s.call("DELETE", f"/meals/{gone['id']}", token=api.token)[0], 404)
            self.assertEqual(s.call("PUT", f"/meals/{gone['id']}", {"total_kcal": 5}, token=api.token)[0], 404)


class OfflineUploadTests(unittest.TestCase):
    """A meal captured offline is sent later with an id the phone chose, maybe more than once: it counts once."""

    ID = "3f2b8c1e-6a4d-4e2f-9b7a-0c1d2e3f4a5b"

    def queued(self, api, meal_id=ID, time=None):
        body = {"id": meal_id, "photo": PHOTO, "mime": "image/jpeg", "zone": "America/Chicago",
                "time": (time or at(12, 10)).isoformat()}
        return api.s.call("POST", "/meals", body, token=api.token)

    def test_a_meal_sent_twice_is_stored_once_and_estimated_once(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("PUT", "/profile", MAN)
            status, first = self.queued(api)
            self.assertEqual(status, 200, first)
            self.assertEqual((first["meal"]["id"], first["meal"]["time"]), (self.ID, "2026-12-08T12:10:00-06:00"))
            status, again = self.queued(api)
            self.assertEqual(status, 200, again)
            self.assertEqual(again["meal"]["id"], self.ID)
            self.assertEqual(again["budget"], {"eaten": 1200, "target": 1726, "remaining": 526, "basis": "profile", "burn": 2226})
            self.assertEqual(len(s.model.seen), 1)
            self.assertEqual(len(api.meals()["meals"]), 1)

    def test_a_retry_after_a_correction_keeps_the_correction(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.queued(api)
            api.ok("PUT", f"/meals/{self.ID}", {"total_kcal": 900})
            self.assertEqual(self.queued(api)[1]["meal"]["total_kcal"], 900)

    def test_a_retry_of_a_deleted_meal_does_not_bring_it_back(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.queued(api)
            api.ok("DELETE", f"/meals/{self.ID}")
            self.assertEqual(self.queued(api)[0], 409)
            self.assertEqual((api.budget()["eaten"], len(s.model.seen)), (0, 1))

    def test_a_meal_deleted_while_its_first_upload_was_still_being_estimated_is_not_reported_as_logged(self):
        # Upload A is with the model; retry B gets through first, and the user deletes the meal. A must not say 200.
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            s.model.during = lambda: (self.queued(api), api.ok("DELETE", f"/meals/{self.ID}"))
            self.assertEqual(self.queued(api)[0], 409)
            self.assertEqual(api.budget()["eaten"], 0)

    def test_a_malformed_id_is_refused(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for bad in ("", "has space", "x" * 65, "a/b"):
                self.assertEqual(self.queued(api, meal_id=bad)[0], 400, bad)
            self.assertEqual(s.model.seen, [])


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
