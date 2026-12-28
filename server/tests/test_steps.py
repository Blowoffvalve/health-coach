import unittest
from datetime import datetime, timedelta, timezone

from tests.harness import PHONE, Server, sample, steps

CST = timezone(timedelta(hours=-6))


def at(hour, minute=0, day=8):
    return datetime(2026, 12, day, hour, minute, tzinfo=CST)


class StepTests(unittest.TestCase):
    def upload(self, s, token, *records, deleted=()):
        status, body = s.call("POST", "/samples", {"samples": list(records), "deleted": list(deleted)}, token=token)
        self.assertEqual(status, 200, body)
        return body

    def today(self, s, token, zone="America/Chicago"):
        status, body = s.call("GET", f"/today?zone={zone}", token=token)
        self.assertEqual(status, 200, body)
        return body

    def test_uploaded_steps_add_up_to_todays_total(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("a", at(7), 1200), steps("b", at(8), 800))
            self.assertEqual(self.today(s, token)["steps"], 2000)

    def test_reuploading_the_same_records_does_not_change_the_total(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            batch = [steps("a", at(7), 1200), steps("b", at(8), 800)]
            self.upload(s, token, *batch)
            self.upload(s, token, *batch)
            self.upload(s, token, batch[1])
            self.assertEqual(self.today(s, token)["steps"], 2000)

    def test_records_without_an_id_are_deduplicated_by_source_type_and_start(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            record = steps(None, at(7), 1200)
            self.upload(s, token, record)
            self.upload(s, token, record)
            self.assertEqual(self.today(s, token)["steps"], 1200)

    def test_a_changed_record_replaces_its_old_count(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("a", at(7), 1200))
            self.upload(s, token, steps("a", at(7), 1500))
            self.assertEqual(self.today(s, token)["steps"], 1500)

    def test_a_record_written_again_under_a_new_id_replaces_the_old_one(self):
        # Its deletion never arrives when the phone starts over in between, as after pairing or moving to a new phone.
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("old", at(7), 1200), steps("b", at(8), 800))
            self.upload(s, token, steps("new", at(7), 1300))
            self.assertEqual(self.today(s, token)["steps"], 2100)
            _, body = s.call("GET", "/samples?type=steps", token=token)
            self.assertEqual({r["id"] for r in body["samples"]}, {"new", "b"})

    def test_only_the_same_app_type_and_time_is_replaced(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("a", at(7), 1200), steps("longer", at(7), 100, minutes=30),
                        steps("phone", at(7), 50, source=PHONE), sample("calories_burned", "kcal", at(7), at(7, 15), kcal=20))
            self.upload(s, token, steps("later", at(7, 15), 10))
            for kind, ids in (("steps", {"a", "longer", "phone", "later"}), ("calories_burned", {"kcal"})):
                _, body = s.call("GET", f"/samples?type={kind}", token=token)
                self.assertEqual({r["id"] for r in body["samples"]}, ids)

    def test_a_single_moment_written_again_replaces_the_old_one(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            for i, bpm in (("old", 61), ("new", 62)):
                self.upload(s, token, sample("resting_heart_rate", i, at(6), bpm=bpm))
            _, body = s.call("GET", "/samples?type=resting_heart_rate", token=token)
            self.assertEqual([(r["id"], r["value"]) for r in body["samples"]], [("new", 62)])

    def test_two_records_sent_together_for_one_time_both_stay(self):
        # The phone has both now, so neither is left over.
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("a", at(7), 1200), steps("b", at(7), 300))
            self.assertEqual(self.today(s, token)["steps"], 1500)

    def test_another_circles_record_for_the_same_time_stays(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            mine, theirs = s.pair(), s.pair(s.coach.new_circle())
            self.upload(s, theirs, steps("theirs", at(7), 700))
            self.upload(s, mine, steps("mine", at(7), 1200))
            self.assertEqual(self.today(s, theirs)["steps"], 700)

    def test_a_record_deleted_in_health_connect_leaves_the_total(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("a", at(7), 1200), steps("b", at(8), 800))
            self.upload(s, token, deleted=["a"])
            self.assertEqual(self.today(s, token)["steps"], 800)

    def test_today_is_the_day_in_the_phones_current_zone(self):
        # 23:30 Chicago on the 7th is 05:30 UTC on the 8th; at 09:00 Chicago on the 8th it is yesterday.
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("late", at(23, 30, day=7), 300), steps("a", at(7), 1200))
            body = self.today(s, token)
            self.assertEqual((body["date"], body["steps"]), ("2026-12-08", 1200))
            # Same instant seen from Lagos (UTC+1) is 16:00 on the 8th: the 05:30 UTC record counts too.
            self.assertEqual(self.today(s, token, zone="Africa/Lagos")["steps"], 1500)

    def test_steps_counted_by_both_fitbit_and_the_phone_are_not_added_together(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("f1", at(7), 1200), steps("f2", at(8), 800),
                        steps("p1", at(7), 900, source=PHONE), steps("p2", at(8), 700, source=PHONE))
            self.assertEqual(self.today(s, token)["steps"], 2000)

    def test_a_batch_with_a_bad_sample_is_refused_whole(self):
        with Server(start=at(9).astimezone(timezone.utc)) as s:
            token = s.pair()
            bad = steps("b", at(8), 800)
            bad["start"] = "8am"
            status, _ = s.call("POST", "/samples", {"samples": [steps("a", at(7), 1200), bad]}, token=token)
            self.assertEqual(status, 400)
            self.assertEqual(self.today(s, token)["steps"], 0)

    def test_an_unknown_zone_is_refused(self):
        with Server() as s:
            self.assertEqual(s.call("GET", "/today?zone=Mars/Base", token=s.pair())[0], 400)

    def test_evening_steps_still_count_after_utc_midnight(self):
        # 20:00 Chicago on the 8th is already 02:00 UTC on the 9th.
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            token = s.pair()
            self.upload(s, token, steps("a", at(7), 1200), steps("b", at(19), 600))
            body = self.today(s, token)
            self.assertEqual((body["date"], body["steps"]), ("2026-12-08", 1800))

