import base64
import contextlib
import io
import json
import threading
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coach.model import MealItem, Revision
from tests.harness import Server, sample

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

    def test_a_birth_year_can_be_given_instead_of_an_age(self):
        # The server keeps the year, so the age goes up by itself: 35 in 2026 (target 1726) is 36 in 2027, 5 kcal x 1.2
        # less burned a day.
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            by_year = {k: v for k, v in MAN.items() if k != "age"} | {"birth_year": 1991}
            self.assertEqual(api.ok("PUT", "/profile", by_year), MAN)
            self.assertEqual(api.budget()["target"], 1726)
            s.clock.advance(days=30)
            self.assertEqual((api.ok("GET", "/profile")["age"], api.budget()["target"]), (36, 1720))
            # An app that sends both means the year; one that sends the age it was shown changes nothing.
            self.assertEqual(api.ok("PUT", "/profile", {**MAN, "age": 20, "birth_year": 1991})["age"], 36)
            self.assertEqual(api.ok("PUT", "/profile", {**MAN, "age": 36})["age"], 36)
            for bad in (1900, 2015, "1991", 1991.5, None):
                self.assertEqual(s.call("PUT", "/profile", {**MAN, "birth_year": bad}, token=api.token)[0], 400, bad)

    def test_saving_the_profile_with_the_same_weight_isnt_a_new_weighing(self):
        # An older app shows 80.1 kg as 177 lb, and sends 177 lb back when only the height was changed.
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("POST", "/weights", {"weight_kg": 80.1, "zone": "UTC"})
            s.clock.advance(hours=1)
            self.assertEqual(api.ok("PUT", "/profile", {**MAN, "height_cm": 181, "weight_kg": 177 * 0.45359237})["weight_kg"], 80.1)
            self.assertEqual(api.ok("PUT", "/profile", {**MAN, "weight_kg": 80.1})["weight_kg"], 80.1)
            # A small correction is one.
            self.assertEqual(api.ok("PUT", "/profile", {**MAN, "weight_kg": 80})["weight_kg"], 80)
            self.assertEqual([w["weight_kg"] for w in api.ok("GET", "/weights")["weights"]], [80.1, 80])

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


class ReEstimateTests(unittest.TestCase):
    """The user says what the estimate got wrong, as often as it takes, and the same meal is estimated again."""

    def setUp(self):
        self.s = self.enterContext(Server(start=at(13).astimezone(timezone.utc)))
        self.api = Api(self, self.s)
        self.api.ok("PUT", "/profile", MAN)

    def again(self, meal_id, note, **body):
        return self.s.call("POST", f"/meals/{meal_id}/estimate", {"note": note, "zone": "America/Chicago", **body},
                           token=self.api.token)

    def test_a_note_replaces_the_estimate_and_the_budget_follows(self):
        meal = self.api.meal("lunch", at(12, 10))["meal"]
        self.s.model.items = [MealItem("efo riro with beef", 500), MealItem("pounded yam", 550)]
        status, answer = self.again(meal["id"], " it's efo riro, not egusi ", photo=PHOTO, mime="image/jpeg")
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["meal"]["items"], [{"name": "efo riro with beef", "kcal": 500},
                                                   {"name": "pounded yam", "kcal": 550}])
        self.assertEqual((answer["meal"]["total_kcal"], answer["budget"]["eaten"]), (1050, 1050))
        self.assertEqual((answer["meal"]["id"], answer["meal"]["time"], answer["meal"]["caption"]),
                         (meal["id"], meal["time"], "lunch"))
        self.assertEqual((meal["notes"], answer["meal"]["notes"]), ([], ["it's efo riro, not egusi"]))
        self.assertEqual(answer["meal"]["estimate_ms"], 3000)
        self.assertEqual([m["total_kcal"] for m in self.api.meals()["meals"]], [1050])

    def test_the_model_gets_the_photo_the_caption_the_last_estimate_and_every_note_so_far(self):
        meal = self.api.meal("lunch")["meal"]
        first = tuple(self.s.model.items)
        self.s.model.items = [MealItem("efo riro", 500)]
        self.again(meal["id"], "it's efo riro", photo=PHOTO, mime="image/jpeg")
        self.again(meal["id"], "only half a bowl", photo=PHOTO, mime="image/jpeg")
        self.assertEqual(self.s.model.seen, [(base64.b64decode(PHOTO), "image/jpeg", "lunch")] * 3)
        self.assertEqual(self.s.model.revisions, [
            None,
            Revision(first, ("it's efo riro",)),
            Revision((MealItem("efo riro", 500),), ("it's efo riro", "only half a bowl")),
        ])

    def test_it_works_without_the_photo(self):
        meal = self.api.meal()["meal"]
        self.assertEqual(self.again(meal["id"], "it's ofada rice")[0], 200)
        self.assertEqual(self.s.model.seen[-1], (None, None, None))

    def test_edits_not_saved_yet_are_what_the_model_starts_from(self):
        meal = self.api.meal()["meal"]
        self.again(meal["id"], "add two pieces of beef", items=[{"name": "ofe nsala", "kcal": 400}])
        self.assertEqual(self.s.model.revisions[-1].items, (MealItem("ofe nsala", 400),))

    def test_a_repeated_note_is_kept_once(self):
        # The answer got lost on the way to the phone, and the user sent it again.
        meal = self.api.meal()["meal"]
        self.again(meal["id"], "it's efo riro")
        self.assertEqual(self.again(meal["id"], "it's efo riro")[1]["meal"]["notes"], ["it's efo riro"])

    def test_when_the_model_fails_the_meal_stays_as_it_was(self):
        meal = self.api.meal()["meal"]
        self.s.model.fail = True
        self.assertEqual(self.again(meal["id"], "it's efo riro", items=[{"name": "x", "kcal": 1}])[0], 502)
        self.assertEqual(self.api.meals()["meals"], [{k: v for k, v in meal.items() if k != "estimate_ms"}])

    def test_a_bad_request_never_reaches_the_model(self):
        meal = self.api.meal()["meal"]
        for note, body in (("", {}), ("  ", {}), (None, {}), (5, {}), ("x" * 501, {}), ("ok", {"photo": "not base64!"}),
                           ("ok", {"photo": PHOTO, "mime": "text/html"}), ("ok", {"items": "rice"})):
            with self.subTest(note=note, body=body):
                self.assertEqual(self.again(meal["id"], note, **body)[0], 400)
        self.assertEqual(self.again("nope", "it's efo riro")[0], 404)
        self.assertEqual(len(self.s.model.seen), 1)

    def test_a_meal_deleted_meanwhile_stays_deleted(self):
        meal = self.api.meal()["meal"]
        self.s.model.during = lambda: self.api.ok("DELETE", f"/meals/{meal['id']}")
        self.assertEqual(self.again(meal["id"], "it's efo riro")[0], 404)
        self.assertEqual(self.api.budget()["eaten"], 0)

    def test_the_same_again_keeps_the_notes(self):
        meal = self.api.meal()["meal"]
        self.again(meal["id"], "it's efo riro")
        copy = self.api.ok("POST", "/meals", {"same_as": meal["id"], "zone": "America/Chicago"})["meal"]
        self.assertEqual(copy["notes"], ["it's efo riro"])

    def test_meals_logged_before_notes_existed_have_none(self):
        meal = self.api.meal()["meal"]
        with self.s.coach.store.transaction() as db:
            db.execute("UPDATE meal SET notes = NULL, not_eaten = NULL")
        [old] = self.api.meals()["meals"]
        self.assertEqual((old["notes"], old["not_eaten"]), ([], []))
        self.assertEqual(self.again(meal["id"], "ofada rice")[1]["meal"]["notes"], ["ofada rice"])


class DidntEatTests(unittest.TestCase):
    """"Didn't eat this": an item taken off an estimate stays off, whatever is corrected later, until it's put back."""

    EGUSI, YAM = {"name": "egusi soup", "kcal": 650}, {"name": "pounded yam", "kcal": 550}

    def setUp(self):
        self.s = self.enterContext(Server(start=at(13).astimezone(timezone.utc)))
        self.api = Api(self, self.s)
        self.api.ok("PUT", "/profile", MAN)
        self.meal = self.api.meal()["meal"]

    def edit(self, **body):
        return self.api.ok("PUT", f"/meals/{self.meal['id']}", {"zone": "America/Chicago", **body})

    def again(self, note, **body):
        return self.api.ok("POST", f"/meals/{self.meal['id']}/estimate", {"note": note, **body})["meal"]

    def test_taking_an_item_off_recounts_the_meal_and_the_budget_without_the_model(self):
        self.assertEqual(self.meal["not_eaten"], [])
        answer = self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.assertEqual((answer["meal"]["items"], answer["meal"]["not_eaten"]), ([self.EGUSI], [self.YAM]))
        self.assertEqual((answer["meal"]["total_kcal"], answer["budget"]["eaten"]), (650, 650))
        self.assertEqual(len(self.s.model.seen), 1)

    def test_putting_it_back_undoes_it(self):
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        answer = self.edit(items=[self.EGUSI, self.YAM], not_eaten=[])
        self.assertEqual((answer["meal"]["not_eaten"], answer["budget"]["eaten"]), ([], 1200))

    def test_a_later_correction_tells_the_model_what_wasnt_eaten(self):
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.s.model.items = [MealItem("efo riro", 500)]
        meal = self.again("it's efo riro")
        self.assertEqual(self.s.model.revisions[-1],
                         Revision((MealItem("egusi soup", 650),), ("it's efo riro",), (MealItem("pounded yam", 550),)))
        self.assertEqual(meal["not_eaten"], [self.YAM])

    def test_an_item_that_comes_back_is_no_longer_listed_as_not_eaten(self):
        # The user's words brought it back, or they added it again by hand under "Correct this meal".
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.s.model.items = [MealItem("egusi soup", 650), MealItem("Pounded yam", 300)]
        self.assertEqual(self.again("I did eat some of the yam")["not_eaten"], [])
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.assertEqual(self.edit(items=[self.EGUSI, self.YAM])["meal"]["not_eaten"], [])

    def test_the_model_cant_bring_an_item_back_unless_the_new_note_names_it(self):
        self.again("I had the yam too")
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.s.model.items = [MealItem("egusi soup with beef", 700), MealItem("Pounded yam, 1 wrap", 550)]
        meal = self.again("the soup has beef")
        self.assertEqual((meal["items"], meal["total_kcal"]), ([{"name": "egusi soup with beef", "kcal": 700}], 700))
        self.assertEqual(meal["not_eaten"], [self.YAM])

    def test_an_item_that_comes_back_with_its_share_counts_as_back(self):
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.s.model.items = [MealItem("egusi soup", 650), MealItem("pounded yam, 1/3 of the bowl", 180)]
        meal = self.again("I did have a third of the yam")
        self.assertEqual((meal["total_kcal"], meal["not_eaten"]), (830, []))

    def test_an_answer_with_only_what_wasnt_eaten_changes_nothing(self):
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        self.s.model.items = [MealItem("pounded yam", 550)]
        status, _ = self.s.call("POST", f"/meals/{self.meal['id']}/estimate", {"note": "a big bowl"}, token=self.api.token)
        self.assertEqual((status, self.api.budget()["eaten"]), (502, 650))

    def test_one_of_two_items_with_the_same_name_stays_off(self):
        self.edit(items=[self.EGUSI, self.YAM], not_eaten=[self.YAM])
        self.assertEqual(self.again("the soup has beef")["not_eaten"], [self.YAM])
        self.assertEqual(self.edit(total_kcal=900)["meal"]["not_eaten"], [self.YAM])

    def test_the_same_again_keeps_it_off(self):
        self.edit(items=[self.EGUSI], not_eaten=[self.YAM])
        copy = self.api.ok("POST", "/meals", {"same_as": self.meal["id"], "zone": "America/Chicago"})["meal"]
        self.assertEqual((copy["items"], copy["not_eaten"]), ([self.EGUSI], [self.YAM]))

    def test_a_bad_list_changes_nothing(self):
        for bad in ("yam", [{"name": "", "kcal": 1}], [{"name": "yam", "kcal": -1}], None):
            status, _ = self.s.call("PUT", f"/meals/{self.meal['id']}", {"items": [self.EGUSI], "not_eaten": bad},
                                    token=self.api.token)
            self.assertEqual(status, 400, bad)
        self.assertEqual(self.api.budget()["eaten"], 1200)


class MarkedPhotoTests(unittest.TestCase):
    """The user circles what they ate on the photo: the phone sends the copy with the marks and says it's marked."""

    def test_the_model_is_told_the_photo_is_marked_for_the_estimate_and_each_correction(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            photo = {"photo": PHOTO, "mime": "image/jpeg"}
            meal = api.ok("POST", "/meals", {**photo, "marked": True})["meal"]
            api.ok("POST", f"/meals/{meal['id']}/estimate", {**photo, "marked": True, "note": "it's efo riro"})
            api.ok("POST", f"/meals/{meal['id']}/estimate", {"note": "half of it"})  # the photo is gone by now
            api.ok("POST", "/meals", photo)
            self.assertEqual(s.model.marked, [True, True, False, False])

    def test_marks_without_a_photo_mean_nothing(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            Api(self, s).ok("POST", "/meals", {"caption": "rice", "marked": True})
            self.assertEqual(s.model.marked, [False])

    def test_marked_must_be_true_or_false(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.assertEqual(s.call("POST", "/meals", {"photo": PHOTO, "marked": "yes"}, token=api.token)[0], 400)
            self.assertEqual(s.model.seen, [])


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

    def test_typed_calories_for_a_photo_are_stored_as_they_are_and_nothing_is_estimated(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            for i, (words, called) in enumerate((({}, "Photo"), ({"caption": None}, "Photo"), ({"caption": "Jollof rice"}, "Jollof rice"))):
                body = {"id": f"m{i}", "photo": PHOTO, "mime": "image/jpeg", "marked": False, "total_kcal": 640, "time": at(12, 10).isoformat(), **words}
                for _ in range(2):
                    meal = api.ok("POST", "/meals", body)["meal"]
                self.assertEqual((meal["items"], meal["total_kcal"]), ([{"name": called, "kcal": 640}], 640))
            self.assertEqual((s.model.seen, api.budget()["eaten"]), ([], 3 * 640))
            # "Photo" says nothing about what it was, so it isn't offered to log again.
            self.assertEqual([m["id"] for m in api.ok("GET", "/meals/recent")["meals"]], ["m2"])

    def test_what_the_app_sends_for_typed_calories_is_stored(self):
        # The app's MealQueueTest checks that it sends exactly these.
        for case in json.loads((Path(__file__).parent / "fixtures" / "typed_calories.json").read_text()):
            with self.subTest(case["what"]), Server(start=at(13).astimezone(timezone.utc)) as s:
                meal = Api(self, s).ok("POST", "/meals", {"id": self.ID, **case["sent"]})["meal"]
                # An item has at most 5,000; the total stands above it, as one typed when correcting a meal does.
                self.assertEqual((meal["items"], meal["total_kcal"], s.model.seen), ([{"name": case["stored"], "kcal": min(case["kcal"], 5000)}], case["kcal"], []))

    def test_any_total_a_correction_can_set_can_be_logged_again_for_a_photo(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            first = api.ok("POST", "/meals", {"caption": "Party platter"})["meal"]
            api.ok("PUT", f"/meals/{first['id']}", {"total_kcal": 10000})
            [offered] = api.ok("GET", "/meals/recent")["meals"]
            meal = api.ok("POST", "/meals", {"id": self.ID, "photo": PHOTO, "mime": "image/jpeg", "total_kcal": offered["total_kcal"]})["meal"]
            self.assertEqual(meal["total_kcal"], 10000)
            # What is stored can be saved again as it is.
            api.ok("PUT", f"/meals/{self.ID}", {"items": meal["items"], "total_kcal": meal["total_kcal"]})

    def test_typed_calories_go_through_also_without_ai(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            s.agree(1, ai_photos=False)
            self.assertEqual(self.queued(api)[0], 403)
            self.assertEqual(api.ok("POST", "/meals", {"id": self.ID, "photo": PHOTO, "mime": "image/jpeg", "total_kcal": 500})["meal"]["total_kcal"], 500)

    def test_the_target_for_a_later_day_is_sent_ahead(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            self.assertIsNone(api.meals()["later_target"])
            api.ok("PUT", "/profile", MAN)
            # Measured calories make today's higher; tomorrow's is from the profile.
            api.ok("POST", "/samples", {"samples": [sample("calories_burned", "c", at(0), at(13), kcal=3000)]})
            day = api.meals()
            self.assertEqual((day["later_target"], day["zone"]), (1726, "America/Chicago"))
            self.assertGreater(day["budget"]["target"], 1726)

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


class LateCorrectionTests(unittest.TestCase):
    """A correction made without a connection arrives later, maybe more than once. The change made last wins (#181)."""

    def setUp(self):
        self.s = self.enterContext(Server(start=at(13).astimezone(timezone.utc)))
        self.api = Api(self, self.s)
        self.api.ok("POST", "/meals", {"id": "m", "photo": PHOTO, "zone": "America/Chicago", "time": at(12).isoformat()})

    def call(self, method, path, body=None):
        return self.s.call(method, path, body, token=self.api.token)

    def edit(self, made, **body):
        return self.call("PUT", "/meals/m", {"zone": "America/Chicago", "changed_at": made.isoformat(), **body})

    def again(self, made, note="it's efo riro", **body):
        return self.call("POST", "/meals/m/estimate", {"note": note, "changed_at": made.isoformat(), **body})

    def meal(self):
        [meal] = self.api.ok("GET", "/meals?zone=America/Chicago&date=2026-12-08")["meals"]
        return meal

    def test_what_the_app_sends_is_stored(self):
        # The app's CorrectionsTest checks that it sends exactly these.
        for case in json.loads((Path(__file__).parent / "fixtures" / "corrections.json").read_text()):
            with self.subTest(case["what"]), Server(start=at(13).astimezone(timezone.utc)) as s:
                api = Api(self, s)
                api.ok("POST", "/meals", {"id": "m", "photo": PHOTO, "zone": "America/Chicago", "time": at(12).isoformat()})
                s.clock.advance(days=3)
                meal = api.ok(*case["request"].split(), case["sent"])["meal"]
                self.assertEqual({k: meal[k] for k in case["meal"]}, case["meal"])

    def test_a_time_that_was_valid_when_it_was_set_is_taken_days_later(self):
        set_at, last_night = at(13, 5), at(20, day=7)
        self.s.clock.advance(days=5)
        self.assertEqual(self.edit(set_at, time=last_night.isoformat())[0], 200)
        self.assertEqual(self.edit(set_at, time=at(20, day=6).isoformat())[0], 400)
        # Later than when it was set, though not than now.
        self.assertEqual(self.edit(set_at, time=at(14).isoformat())[0], 400)
        # The rest was changed on another day: the time still goes by when it was set.
        body = {"total_kcal": 500, "time": last_night.isoformat()}
        self.assertEqual(self.edit(at(9, day=11), **body)[0], 400)
        self.assertEqual(self.edit(at(9, day=11), **body, time_changed_at=set_at.isoformat())[0], 200)

    def test_an_older_change_doesnt_undo_a_newer_one(self):
        self.s.clock.advance(hours=3)
        self.assertEqual(self.edit(at(15), total_kcal=500)[0], 200)
        self.assertEqual(self.edit(at(14), total_kcal=900)[0], 409)
        self.assertEqual(self.again(at(14))[0], 409)
        self.assertEqual(self.call("DELETE", f"/meals/m?changed_at={at(14).astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")[0], 409)
        self.assertEqual((self.meal()["total_kcal"], len(self.s.model.seen)), (500, 1))
        # The same once more, as its answer was lost.
        self.assertEqual(self.edit(at(15), total_kcal=500)[0], 200)
        # An app from before this doesn't say when: it is now.
        self.api.ok("PUT", "/meals/m", {"total_kcal": 700})
        self.assertEqual(self.edit(at(15, 59), total_kcal=900)[0], 409)

    def test_a_phone_whose_clock_is_ahead_doesnt_keep_out_later_changes(self):
        self.assertEqual(self.edit(at(13, day=20), total_kcal=500)[0], 200)
        self.s.clock.advance(minutes=1)
        self.assertEqual(self.edit(at(13, 1), total_kcal=600)[0], 200)

    def test_a_repeated_new_estimate_doesnt_ask_the_model_twice(self):
        self.s.model.items = [MealItem("efo riro", 400)]
        first = self.again(at(13), id="ask")[1]["meal"]
        again = self.again(at(13), id="ask")
        self.assertEqual((again[0], again[1]["meal"]["items"], again[1]["meal"]["notes"]), (200, first["items"], ["it's efo riro"]))
        # Also once the owner has changed it since.
        self.s.clock.advance(minutes=5)
        self.edit(at(13, 5), total_kcal=450)
        self.assertEqual(self.again(at(13), id="ask")[1]["meal"]["total_kcal"], 450)
        self.assertEqual(len(self.s.model.seen), 2)
        self.assertEqual(self.again(at(13, 5), id="another")[0], 200)
        self.assertEqual(len(self.s.model.seen), 3)

    def test_an_estimate_asked_for_again_while_the_model_is_busy_waits(self):
        seen = []
        self.s.model.during = lambda: seen.append(self.again(at(13), id="ask")[0])
        self.assertEqual(self.again(at(13), id="ask")[0], 200)
        self.assertEqual((seen, len(self.s.model.seen)), ([503], 2))

    def test_calories_changed_while_the_model_is_busy_stay(self):
        self.s.clock.advance(minutes=1)
        self.s.model.during = lambda: self.edit(at(13, 1), total_kcal=450)
        self.assertEqual(self.again(at(13), id="ask")[0], 409)
        self.assertEqual((self.meal()["total_kcal"], self.meal()["notes"]), (450, []))

    def test_a_failed_estimate_can_be_asked_for_again(self):
        self.s.model.fail = True
        self.assertEqual(self.again(at(13), id="ask")[0], 502)
        self.s.model.fail = False
        self.assertEqual(self.again(at(13), id="ask")[0], 200)

    def test_notes_of_requests_it_replaces_come_first_and_only_once(self):
        self.again(at(13), "it's efo riro", id="a")
        # The answer to that was lost, and the owner has said more since.
        meal = self.again(at(13), "with beef", id="b", earlier_notes=["it's efo riro"])[1]["meal"]
        self.assertEqual(meal["notes"], ["it's efo riro", "with beef"])
        for bad in ("x", [1], [""], ["x" * 501]):
            self.assertEqual(self.again(at(13), id="c", earlier_notes=bad)[0], 400, bad)
        self.assertEqual(self.again(at(13), id="not an id")[0], 400)

    def test_a_meal_deleted_before_its_upload_was_answered_doesnt_come_back(self):
        # The phone gave up waiting, and the owner deleted the meal while the model was still busy.
        gone = []
        self.s.model.during = lambda: gone.append(self.call("DELETE", "/meals/late?changed_at=2026-12-08T19:00:00Z")[0])
        upload = {"id": "late", "photo": PHOTO, "zone": "America/Chicago"}
        self.assertEqual(self.call("POST", "/meals", upload)[0], 409)
        self.assertEqual((gone, self.call("POST", "/meals", upload)[0]), ([404], 409))
        self.assertEqual([m["id"] for m in self.api.meals()["meals"]], ["m"])
        self.assertEqual(self.call("DELETE", "/meals/late?changed_at=2026-12-08T19:00:00Z")[0], 404)

    def test_a_meal_corrected_before_it_was_sent_is_stored_as_corrected(self):
        rice, stew = {"name": "rice", "kcal": 400}, {"name": "stew", "kcal": 300}
        meal = self.api.ok("POST", "/meals", {"id": "r", "caption": "Rice and stew", "items": [rice], "not_eaten": [stew]})["meal"]
        self.assertEqual((meal["items"], meal["not_eaten"], meal["total_kcal"]), ([rice], [stew], 400))
        meal = self.api.ok("POST", "/meals", {"id": "t", "caption": "Rice and stew", "items": [rice, stew], "total_kcal": 650})["meal"]
        self.assertEqual((meal["items"], meal["total_kcal"]), ([rice, stew], 650))
        self.assertEqual(self.call("POST", "/meals", {"id": "u", "caption": "x", "items": [{"name": ""}]})[0], 400)
        self.assertEqual(len(self.s.model.seen), 1)


class EstimateTimingTests(unittest.TestCase):
    """How long the model takes to estimate a meal: the ~15 s target is checked against these."""

    def test_a_logged_meal_says_how_long_its_estimate_took(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            s.model.takes = 7.25
            self.assertEqual(api.meal()["meal"]["estimate_ms"], 7250)

    def test_every_estimates_time_goes_to_the_log_with_no_food_in_it(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            with contextlib.redirect_stdout(io.StringIO()) as log:
                s.model.takes = 6
                api.meal("jollof")
                s.model.fail, s.model.takes = True, 25
                s.call("POST", "/meals", {"photo": PHOTO}, token=api.token)
            self.assertEqual(log.getvalue().splitlines(),
                             ["meal estimate: 6.0 s, ok", "meal estimate: 25.0 s, failed: model unavailable"])
            self.assertEqual(s.call("GET", "/estimates", token=api.token)[0], 404)


class DeletedMealTests(unittest.TestCase):
    """A deleted meal keeps only its id and when it was deleted."""

    def test_its_food_is_gone_from_the_database_files_and_a_retry_doesnt_bring_it_back(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            # Enough meals that the table spans many pages, corrected so that some rows were rewritten and moved.
            for n in range(120):
                s.model.items = [MealItem(f"SECRETdish{n} " + "x" * (n % 60), 300)]
                api.ok("POST", "/meals", {"id": f"m{n}", "caption": f"SECRETwords{n}", "zone": "UTC"})
            for n in range(0, 120, 3):
                s.model.items = [MealItem(f"SECRETagain{n} " + "y" * 150, 300)]
                api.ok("POST", f"/meals/m{n}/estimate", {"note": f"SECRETnote{n}"})
                api.ok("PUT", f"/meals/m{n}", {"items": [], "not_eaten": [{"name": f"SECREToff{n}", "kcal": 5}]})
            for n in range(120):
                api.ok("DELETE", f"/meals/m{n}")
            stored = b"".join(p.read_bytes() for p in Path(s.path).parent.iterdir())
            self.assertEqual(stored.count(b"SECRET"), 0)
            again = s.call("POST", "/meals", {"id": "m1", "caption": "SECRETwords1", "zone": "UTC"}, token=api.token)
            self.assertEqual((again[0], api.meals("UTC")["meals"], api.budget("UTC")["eaten"]), (409, [], 0))

    def test_a_meal_deleted_while_meals_are_listed_or_corrected_breaks_neither(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            stop, answers = threading.Event(), []

            def ask():
                while not stop.is_set():
                    for method, path, body in (("GET", "/meals?zone=UTC", None), ("GET", "/meals/recent", None),
                                               ("PUT", f"/meals/m{len(answers) % 60}", {"total_kcal": 5})):
                        try:
                            answers.append(s.call(method, path, body, token=api.token)[0])
                        except Exception as e:  # the server dropped the connection
                            answers.append(repr(e))
            asking = [threading.Thread(target=ask) for _ in range(4)]
            for t in asking:
                t.start()
            for n in range(60):
                api.ok("POST", "/meals", {"id": f"m{n}", "caption": "rice", "zone": "UTC"})
                api.ok("DELETE", f"/meals/m{n}")
            stop.set()
            for t in asking:
                t.join()
            self.assertEqual(set(answers), {200, 404})

    def test_food_deleted_while_another_process_reads_is_wiped_once_it_has_finished(self):
        with Server(start=at(13).astimezone(timezone.utc)) as s:
            api = Api(self, s)
            api.ok("POST", "/meals", {"id": "m", "caption": "SECRETwords", "zone": "UTC"})
            reader = sqlite3.connect(s.path, isolation_level=None)
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM meal").fetchall()
            api.ok("DELETE", "/meals/m")
            reader.close()
            s.coach.tick()
            self.assertNotIn(b"SECRET", b"".join(p.read_bytes() for p in Path(s.path).parent.iterdir()))


if __name__ == "__main__":
    unittest.main()
