import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.harness import FITBIT, LINGO, PHONE, Server, sample, steps

CST = timezone(timedelta(hours=-6))
LAGOS = timezone(timedelta(hours=1))


def at(hour, minute=0, day=8, tz=CST):
    return datetime(2026, 12, day, hour, minute, tzinfo=tz)


def one_of_each():
    """One synthetic record of every type the app syncs."""
    return [
        steps("st", at(7), 1200),
        sample("heart_rate", "hr", at(7), at(7, 2), series=[
            {"time": "2026-12-08T13:00:00Z", "bpm": 70}, {"time": "2026-12-08T13:01:00Z", "bpm": 80},
            {"time": "2026-12-08T13:02:00Z", "bpm": 90}]),
        sample("resting_heart_rate", "rhr", at(6), bpm=61),
        sample("hrv", "hrv", at(5), rmssd_ms=32.5),
        sample("sleep", "sl", at(0, 30), at(6, 45), stages=[
            {"start": "2026-12-08T06:30:00Z", "end": "2026-12-08T07:00:00Z", "stage": "light"},
            {"start": "2026-12-08T07:00:00Z", "end": "2026-12-08T08:00:00Z", "stage": "deep"}]),
        sample("exercise", "ex", at(17), at(17, 30), exercise_type=79),
        sample("calories_burned", "cal", at(7), at(8), kcal=95.5),
        sample("blood_glucose", "bg", at(6, 55), source=LINGO, mg_dl=104.0),
    ]


class Api:
    def __init__(self, test, server, token):
        self.test, self.s, self.token = test, server, token

    def upload(self, *records, deleted=(), zone=None):
        body = {"samples": list(records), "deleted": list(deleted)}
        if zone:
            body["zone"] = zone
        status, answer = self.s.call("POST", "/samples", body, token=self.token)
        self.test.assertEqual(status, 200, answer)
        return answer

    def get(self, path):
        status, answer = self.s.call("GET", path, token=self.token)
        self.test.assertEqual(status, 200, answer)
        return answer

    def samples(self, kind):
        return self.get(f"/samples?type={kind}")["samples"]


def connect(test, s):
    return Api(test, s, s.pair())


class HealthTypeTests(unittest.TestCase):
    def test_every_type_is_stored_with_its_value_source_and_offset(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            self.assertEqual(api.upload(*one_of_each())["stored"], 8)
            expected = {
                "steps": 1200, "heart_rate": 80.0, "resting_heart_rate": 61, "hrv": 32.5,
                "sleep": 375.0, "exercise": 30.0, "calories_burned": 95.5, "blood_glucose": 104.0,
            }
            for kind, value in expected.items():
                with self.subTest(kind):
                    [stored] = api.samples(kind)
                    self.assertEqual(stored["value"], value)
                    self.assertEqual(stored["source"], LINGO if kind == "blood_glucose" else FITBIT)
                    self.assertEqual(stored["start_offset"], -21600)

    def test_type_details_are_kept(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(*one_of_each())
            [hr] = api.samples("heart_rate")
            self.assertEqual([p["bpm"] for p in hr["detail"]["series"]], [70, 80, 90])
            [sleep] = api.samples("sleep")
            self.assertEqual([p["stage"] for p in sleep["detail"]["stages"]], ["light", "deep"])
            self.assertEqual(api.samples("exercise")[0]["detail"], {"exercise_type": 79})

    def test_single_moment_types_have_no_end_and_interval_types_need_one(self):
        with Server() as s:
            token = s.pair()
            with_end = sample("blood_glucose", "bg", at(6), at(7), source=LINGO, mg_dl=100.0)
            no_end = sample("sleep", "sl", at(0), stages=[])
            for bad in (with_end, no_end):
                with self.subTest(bad["type"]):
                    self.assertEqual(s.call("POST", "/samples", {"samples": [bad]}, token=token)[0], 400)

    def test_a_sample_missing_its_value_is_refused(self):
        with Server() as s:
            token = s.pair()
            for record in one_of_each():
                kind = record["type"]
                for field in ("count", "series", "bpm", "rmssd_ms", "stages", "exercise_type", "kcal", "mg_dl"):
                    record.pop(field, None)
                if kind == "sleep":
                    continue  # stages are optional detail; sleep's value is its length
                with self.subTest(kind):
                    self.assertEqual(s.call("POST", "/samples", {"samples": [record]}, token=token)[0], 400)

    def test_reuploads_of_every_type_are_ignored(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(*one_of_each())
            api.upload(*one_of_each())
            for kind in ("steps", "heart_rate", "resting_heart_rate", "hrv", "sleep", "exercise",
                         "calories_burned", "blood_glucose"):
                with self.subTest(kind):
                    self.assertEqual(len(api.samples(kind)), 1)

    def test_records_without_an_id_fall_back_to_source_type_and_start(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            first = sample("blood_glucose", None, at(9), source=LINGO, mg_dl=110.0)
            again = sample("blood_glucose", None, at(9), source=LINGO, mg_dl=112.0)
            other_source = sample("blood_glucose", None, at(9), source=PHONE, mg_dl=90.0)
            hrv_same_start = sample("hrv", None, at(9), source=LINGO, rmssd_ms=30.0)
            api.upload(first, again, other_source, hrv_same_start)
            self.assertEqual(sorted(g["value"] for g in api.samples("blood_glucose")), [90.0, 112.0])
            self.assertEqual(len(api.samples("hrv")), 1)

    def test_a_rewritten_record_replaces_the_old_one(self):
        # Fitbit rewrites sleep records hours later under the same id.
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(sample("sleep", "sl", at(0, 30), at(6, 0), stages=[]))
            api.upload(sample("sleep", "sl", at(0, 30), at(6, 45), stages=[]))
            self.assertEqual([x["value"] for x in api.samples("sleep")], [375.0])

    def test_a_record_sent_with_its_own_deletion_is_kept(self):
        # Fitbit deletes a night and writes it again under the same id: an upload carrying both means it exists now.
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(sample("sleep", "sl", at(0, 30), at(6, 45), stages=[]), deleted=["sl"])
            self.assertEqual([x["value"] for x in api.samples("sleep")], [375.0])

    def test_deletions_apply_to_any_type(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(*one_of_each())
            api.upload(deleted=["sl", "bg"])
            self.assertEqual(api.samples("sleep"), [])
            self.assertEqual(api.samples("blood_glucose"), [])
            self.assertEqual(len(api.samples("hrv")), 1)

    def test_samples_from_two_time_zones_keep_their_own_offsets(self):
        # Breakfast glucose in Chicago, then dinner glucose after flying to Lagos.
        with Server(start=at(23, day=9, tz=LAGOS).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            chicago = sample("blood_glucose", "a", at(8), source=LINGO, offset=-6 * 3600, mg_dl=95.0)
            lagos = sample("blood_glucose", "b", at(19, day=9, tz=LAGOS), source=LINGO, offset=3600, mg_dl=120.0)
            api.upload(chicago, lagos)
            stored = api.samples("blood_glucose")
            self.assertEqual(
                [(g["start"], g["start_offset"]) for g in stored],
                [("2026-12-08T14:00:00.000Z", -21600), ("2026-12-09T18:00:00.000Z", 3600)],
            )
            # Local wall-clock time is recoverable from each sample's own offset: 08:00 and 19:00.
            local = [datetime.fromisoformat(g["start"]) + timedelta(seconds=g["start_offset"]) for g in stored]
            self.assertEqual([t.hour for t in local], [8, 19])

    def test_an_unknown_type_is_refused(self):
        with Server() as s:
            token = s.pair()
            self.assertEqual(s.call("POST", "/samples", {"samples": [sample("mood", "m", at(9), score=3)]},
                                    token=token)[0], 400)
            self.assertEqual(s.call("GET", "/samples?type=mood", token=token)[0], 400)


class StatusTests(unittest.TestCase):
    def test_status_shows_the_newest_sample_per_type_and_source(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            self.assertEqual(api.get("/status"), {"revision": "unknown", "last_upload": None, "types": []})
            api.upload(steps("f1", at(7), 100), steps("f2", at(9), 100), steps("p1", at(8), 50, source=PHONE),
                       sample("sleep", "sl", at(0, 30), at(6, 45), stages=[]),
                       sample("blood_glucose", "bg1", at(16), source=LINGO, mg_dl=100.0),
                       sample("blood_glucose", "bg2", at(16, 5), source=LINGO, mg_dl=101.0))
            status = api.get("/status")
            self.assertEqual(status["last_upload"], "2026-12-09T02:00:00.000Z")
            self.assertEqual(
                [(t["type"], t["source"], t["newest"], t["count"]) for t in status["types"]],
                [
                    ("steps", PHONE, "2026-12-08T14:15:00.000Z", 1),
                    ("steps", FITBIT, "2026-12-08T15:15:00.000Z", 2),
                    # Sessions count from when they ended: that is when the user woke.
                    ("sleep", FITBIT, "2026-12-08T12:45:00.000Z", 1),
                    ("blood_glucose", LINGO, "2026-12-08T22:05:00.000Z", 2),
                ],
            )

    def test_last_upload_moves_with_every_upload_even_an_empty_one(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(steps("f1", at(7), 100))
            s.clock.advance(minutes=15)
            api.upload()
            self.assertEqual(api.get("/status")["last_upload"], "2026-12-09T02:15:00.000Z")


class TodayGlucoseTests(unittest.TestCase):
    def test_today_has_no_glucose_before_any_arrives(self):
        with Server() as s:
            self.assertIsNone(connect(self, s).get("/today?zone=America/Chicago")["glucose"])

    def test_today_shows_the_newest_glucose_with_its_own_time(self):
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            api.upload(sample("blood_glucose", "old", at(16), source=LINGO, mg_dl=140.0),
                       sample("blood_glucose", "new", at(17), source=LINGO, mg_dl=200.0),
                       sample("blood_glucose", "older", at(15), source=LINGO, mg_dl=90.0))
            self.assertEqual(
                api.get("/today?zone=America/Chicago")["glucose"],
                {"mg_dl": 200.0, "time": "2026-12-08T23:00:00.000Z", "source": LINGO},
            )


class UploadContractTests(unittest.TestCase):
    """The app's encoder test produces exactly fixtures/upload.json; here the server ingests it."""

    def test_the_apps_upload_is_ingested_and_its_zone_becomes_today(self):
        body = json.loads((Path(__file__).parent / "fixtures" / "upload.json").read_text())
        # 20:00 Chicago on the 8th is 02:00 UTC on the 9th: only the phone's zone makes "today" the 8th.
        with Server(start=at(20).astimezone(timezone.utc)) as s:
            api = connect(self, s)
            status, answer = s.call("POST", "/samples", body, token=api.token)
            self.assertEqual((status, answer), (200, {"stored": 9, "deleted": 1}))
            today = api.get("/today")
            self.assertEqual((today["date"], today["steps"], today["glucose"]["mg_dl"]), ("2026-12-08", 1200, 200.0))
            self.assertEqual(
                sorted({t["type"] for t in api.get("/status")["types"]}),
                sorted(["steps", "heart_rate", "resting_heart_rate", "hrv", "sleep", "exercise",
                        "calories_burned", "blood_glucose"]),
            )


class MigrationTests(unittest.TestCase):
    def test_a_database_from_the_steps_only_server_keeps_working(self):
        import sqlite3
        import tempfile
        from coach.server import Coach
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "coach.db"
            old = sqlite3.connect(db)
            old.executescript("""
                CREATE TABLE sample (key TEXT PRIMARY KEY, record_id TEXT, type TEXT NOT NULL, source TEXT NOT NULL,
                    start_utc TEXT NOT NULL, end_utc TEXT, start_offset INTEGER, end_offset INTEGER,
                    value REAL NOT NULL, received_at TEXT NOT NULL);
                INSERT INTO sample VALUES ('a', 'a', 'steps', 'fit', '2026-12-08T14:00:00.000Z',
                    '2026-12-08T14:15:00.000Z', -21600, -21600, 1200, '2026-12-08T15:00:00.000Z');
            """)
            old.close()
            coach = Coach(db, clock=lambda: at(20).astimezone(timezone.utc))
            coach.circle().data.record_consent("cloud_and_circle", True, "1", "Amara", coach.clock())
            try:
                call = lambda method, path, body=None, headers=None: coach.handle(
                    method, path, headers or {}, json.dumps(body).encode() if body is not None else b"")
                _, paired = call("POST", "/pair", {"code": coach.new_pairing_code()})
                auth = {"Authorization": f"Bearer {paired['token']}"}
                status, _ = call("POST", "/samples", {"samples": [sample("sleep", "sl", at(0), at(6), stages=[])]}, auth)
                self.assertEqual(status, 200)
                self.assertEqual(call("GET", "/today?zone=America/Chicago", headers=auth)[1]["steps"], 1200)
                self.assertEqual(call("GET", "/samples?type=sleep", headers=auth)[1]["samples"][0]["value"], 360.0)
            finally:
                coach.close()


if __name__ == "__main__":
    unittest.main()
