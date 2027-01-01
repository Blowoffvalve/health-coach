"""Circles: nothing in one is visible from another, two can use the same ids, and the database itself refuses bad data."""
import base64
import re
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from coach import schema
from coach.engine import Candidate
from coach.server import ROUTES, _hash
from tests.harness import LINGO, Server, Stream, sample, steps, wav
from tests.test_meals import MAN, Api

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
ZONE = "Africa/Lagos"
WEIGHT = {"id": "same-id", "weight_kg": 123.4}
SLEEP = {"bedtime": "22:22", "wake": "06:06", "wind_down_check": "zz-lamp"}

# What an app says about a phone with everything as it should be.
REPORT = {"health": {"steps": True, "sleep": True, "heart_rate": True}, "background": True, "battery_exempt": True, "notifications": True,
          "installs": True, "version": 34, "update": None, "phone": {"maker": "Google", "model": "Pixel 8", "android": "16"}}


class CircleApi(Api):
    """The app of one circle's owner."""

    def __init__(self, test, server, circle=None):
        self.test, self.s, self.token = test, server, server.pair(circle)


def fill(api):
    """Puts something behind every route of one circle, each recognisable (`MARKS`). Call at 13:00 and 15:00 UTC."""
    ago = lambda **k: NOW - timedelta(**k)
    # A rise nobody logged: 100 until 12:00, then up 10 every 5 min.
    glucose = [sample("blood_glucose", f"g{i}", ago(hours=4) + timedelta(minutes=5 * i), source=LINGO,
                      mg_dl=100 + 10 * max(0, min(i - 12, 9))) for i in range(24)]
    api.ok("POST", "/samples", {"zone": ZONE, "samples": [steps("same-id", ago(hours=6), 7654), *glucose]})
    api.ok("PUT", "/profile", MAN)
    api.ok("POST", "/meals", {"id": "same-id", "caption": "zz-suya", "zone": ZONE})
    api.ok("POST", "/weights", {**WEIGHT, "zone": ZONE})
    api.ok("PUT", "/settings/budget", {"deficit": 321})
    api.ok("PUT", "/settings/meal-windows", {"windows": [{"name": "zz-brunch", "start": "10:10", "end": "11:11"}]})
    api.ok("PUT", "/settings/walk-times", {"times": ["17:17"]})
    api.ok("PUT", "/settings/sleep", SLEEP)
    api.ok("PUT", "/settings/modules", {"walk": True})
    api.ok("POST", "/bugs", {"id": "same-id", "text": "zz-bug"})
    medication = api.s.coach.circle(api.s.coach.store.own_circle(api.s.coach.store.phone(_hash(api.token))[0])).medication
    medicine = medication.add(medication._data.owner_id, "zz-pill", "5 mg", 1, "tablet", ("15:00",))
    medication.confirm(medicine, medication._data.owner_id, medication.find(medicine).lines)
    # As if it was due an hour ago (14:00 UTC, 15:00 in ZONE).
    medication._data.add("dose", medicine_id=medicine, due_local="2026-12-08T14:00", due_utc="2026-12-08T14:00:00.000Z", amount=1, reminders=1,
                         reminded_at="2026-12-08T14:00:00.000Z")
    api.ok("POST", "/notifications/phone", {"key": "data_stall:same", "title": "zz-stall", "body": "zz-stall"})
    api.ok("POST", "/notifications/test", {})


MARKS = ("zz-", "7654", "123.4", "321", "17:17", "22:22", ZONE)
# What each GET route is asked. A new one fails test_every_route_is_checked until it is here.
READS = {
    "/today": "/today", "/setup": "/setup", "/status": "/status", "/samples": "/samples?type=steps", "/notifications": "/notifications",
    "/meals": "/meals", "/meals/recent": "/meals/recent", "/weights": "/weights", "/reminders": "/reminders",
    "/rises": "/rises", "/bugs": "/bugs", "/profile": "/profile", "/settings/budget": "/settings/budget",
    "/settings/meal-windows": "/settings/meal-windows", "/settings/walk-times": "/settings/walk-times",
    "/settings/sleep": "/settings/sleep", "/settings/modules": "/settings/modules",
    "/settings/changes": "/settings/changes", "/consent": "/consent", "/home": "/home", "/activity": "/activity",
    "/charts": "/charts",
    "/phone/move": "/phone/move", "/medicines": "/medicines", "/blood-pressure/say": "/blood-pressure/say",
}
# What the other routes are sent, aimed at the other circle's ids, and the status they answer.
WRITES = {
    ("POST", "/notifications/test"): ("/notifications/test", {}, 200),
    ("POST", "/notifications/phone"): ("/notifications/phone", {"key": "data_stall:same", "title": "mine", "body": "mine"}, 200),
    ("POST", "/notifications/delivered"): ("/notifications/delivered", {"id": 10**6}, 200),
    ("POST", "/turn-on"): ("/turn-on", {}, 200),
    ("POST", "/days-off"): ("/days-off", {"add": True}, 200),
    ("POST", "/samples"): ("/samples", {"zone": "UTC", "samples": [], "deleted": ["same-id"]}, 200),
    ("POST", "/meals/<id>/estimate"): ("/meals/same-id/estimate", {"note": "more rice"}, 404),
    ("PUT", "/meals/<id>"): ("/meals/same-id", {"total_kcal": 1}, 404),
    ("DELETE", "/meals/<id>"): ("/meals/same-id", None, 404),
    ("POST", "/meals"): ("/meals", {"same_as": "same-id"}, 404),
    ("POST", "/weights"): ("/weights", {"id": "same-id", "weight_kg": 60}, 200),
    ("POST", "/blood-pressure/say"): ("/blood-pressure/say", {"audio": base64.b64encode(wav()).decode()}, 200),
    ("POST", "/blood-pressure/said"): ("/blood-pressure/said", {"systolic": 111, "diastolic": 71, "at": NOW.isoformat()}, 200),
    ("POST", "/phone/unlocks"): ("/phone/unlocks", {"time": NOW.isoformat()}, 200),
    ("POST", "/phone/report"): ("/phone/report", REPORT, 200),
    ("POST", "/phone/move"): ("/phone/move", {}, 200),
    ("POST", "/phone/move/pick"): ("/phone/move/pick", {"number": 47}, 200),
    ("POST", "/reminders/<id>/done"): ("/reminders/choose-features/done", {}, 404),
    ("POST", "/caregivers/<id>/stop"): ("/caregivers/1/stop", {}, 404),
    ("POST", "/rises/declined"): ("/rises/declined", {"start": (NOW - timedelta(hours=3)).isoformat()}, 200),
    ("POST", "/bugs"): ("/bugs", {"id": "same-id", "text": "mine"}, 200),
    ("POST", "/medicines/sync"): ("/medicines/sync", {"answers": [{"dose": "1-202612081400", "taken": True, "at": NOW.isoformat()}]}, 200),
    ("POST", "/doses/<id>/taken"): ("/doses/1-202612081400/taken", {}, 404),
    ("POST", "/doses/<id>/undo"): ("/doses/1-202612081400/undo", {}, 404),
    ("POST", "/alerts/<id>/answer"): ("/alerts/1/answer", {"answer": "check"}, 403),
    ("POST", "/consent"): ("/consent", {"answers": [{"about": "ai_speech", "agreed": False}]}, 200),
    ("PUT", "/profile"): ("/profile", {**MAN, "weight_kg": 61}, 200),
    ("PUT", "/settings/budget"): ("/settings/budget", {"deficit": 100}, 200),
    ("PUT", "/settings/meal-windows"): ("/settings/meal-windows", {"windows": []}, 200),
    ("PUT", "/settings/walk-times"): ("/settings/walk-times", {"times": []}, 200),
    ("PUT", "/settings/modules"): ("/settings/modules", {"walk": False}, 200),
    ("PUT", "/settings/home"): ("/settings/home", {"home": "full"}, 200),
    ("PUT", "/settings/sleep"): ("/settings/sleep", {"bedtime": "23:00", "wake": "07:00"}, 200),
    # Last: then nothing else answers.
    ("POST", "/turn-off"): ("/turn-off", {}, 200),
}


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=NOW))
        self.mine = CircleApi(self, self.s)
        self.theirs = CircleApi(self, self.s, self.s.coach.new_circle())
        fill(self.theirs)

    def read_all(self, api):
        return {route: api.ok("GET", path) for route, path in READS.items()}

    def test_every_route_is_checked(self):
        self.assertEqual({(method, path) for method, path, *_ in ROUTES},
                         {("GET", r) for r in READS} | set(WRITES))

    def test_the_other_circles_data_is_there_to_be_found(self):
        # Otherwise the tests below would pass on an empty circle.
        found = self.read_all(self.theirs)
        for mark in MARKS:
            self.assertIn(mark, repr(found))
        self.assertTrue(found["/rises"]["rises"])

    def test_no_route_reads_another_circles_data(self):
        for route, answer in self.read_all(self.mine).items():
            for mark in MARKS:
                with self.subTest(route, mark=mark):
                    self.assertNotIn(mark, repr(answer))
        empty = self.read_all(self.mine)
        self.assertEqual((empty["/rises"]["rises"], empty["/status"]["types"], empty["/status"]["last_upload"]), ([], [], None))

    def test_no_route_changes_or_answers_another_circles_data(self):
        before = self.read_all(self.theirs)
        for (method, route), (path, body, expected) in WRITES.items():
            with self.subTest(f"{method} {route}"):
                status, answer = self.s.call(method, path, body, token=self.mine.token)
                self.assertEqual(status, expected, answer)
                self.assertFalse([m for m in MARKS if m in repr(answer)], answer)
                self.assertEqual(self.read_all(self.theirs), before)

    def test_the_stream_carries_only_the_circles_own_messages(self):
        with Stream(self.s, self.mine.token) as mine, Stream(self.s, self.theirs.token) as theirs:
            self.assertEqual(mine.backlog(), [])
            self.assertIn("test", [m["kind"] for m in theirs.backlog()])
            self.theirs.ok("POST", "/notifications/test", {})
            own = self.mine.ok("POST", "/notifications/test", {})
            self.assertEqual(mine.message()["id"], own["id"])

    def test_a_read_only_token_sees_its_own_circle(self):
        code = self.s.coach.new_pairing_code(read_only=True)
        token = self.s.call("POST", "/pair", {"code": code})[1]["token"]
        self.assertEqual(self.s.call("GET", "/meals", token=token)[1]["meals"], [])


class SameIdTests(unittest.TestCase):
    def test_two_circles_hold_the_same_ids_side_by_side(self):
        with Server(start=NOW) as s:
            a, b = CircleApi(self, s), CircleApi(self, s, s.coach.new_circle())
            for api in (a, b):
                fill(api)
            a.ok("PUT", "/meals/same-id", {"total_kcal": 111})
            a.ok("POST", "/samples", {"samples": [steps("same-id", NOW - timedelta(hours=6), 1000)]})
            for api, kcal, count in ((a, 111, 1000), (b, 1200, 7654)):
                self.assertEqual([(m["id"], m["total_kcal"]) for m in api.meals(ZONE)["meals"]], [("same-id", kcal)])
                self.assertEqual(api.ok("GET", "/today")["steps"], count)
                self.assertEqual(api.ok("GET", "/settings/meal-windows")["windows"][0]["name"], "zz-brunch")
                self.assertEqual([x["title"] for x in api.ok("GET", "/bugs")["bugs"]], ["zz-bug"])

    def test_the_scheduler_prompts_each_circle_once_with_the_same_key(self):
        rule = lambda state: [Candidate("meal_prompt", "meal_prompt:same", "Lunch?", "Lunch?", "camera")]
        with Server(start=NOW, rules=[rule]) as s:
            a, b = CircleApi(self, s), CircleApi(self, s, s.coach.new_circle())
            self.assertEqual(len(s.coach.tick()), 2)
            self.assertEqual(s.coach.tick(), [])
            for api in (a, b):
                self.assertEqual(len(api.ok("GET", "/notifications")["notifications"]), 1)

    def test_one_circles_failure_doesnt_stop_the_others_prompts(self):
        def rule(state):
            if state.walk_times:
                raise ValueError("broken")
            return [Candidate("walk", "walk:x", "Walk?", "Walk?")]
        with Server(start=NOW, rules=[rule]) as s:
            a, b = CircleApi(self, s), CircleApi(self, s, s.coach.new_circle())
            a.ok("PUT", "/settings/walk-times", {"times": ["12:00"]})
            self.assertEqual(len(s.coach.tick()), 1)
            self.assertEqual(len(b.ok("GET", "/notifications")["notifications"]), 1)

    def test_both_circles_can_have_the_same_to_do(self):
        with Server(start=NOW) as s:
            apis = [CircleApi(self, s), CircleApi(self, s, s.coach.new_circle())]
            for circle, _ in s.coach.store.circles():
                s.coach.circle(circle).data.add("to_do", id="check", title="Check", body="Check", due_utc=schema.utc_text(NOW))
            apis[0].ok("POST", "/reminders/check/done")
            self.assertEqual([[r["id"] for r in api.ok("GET", "/reminders")["reminders"]] for api in apis], [[], ["check"]])


# Whole-number columns that aren't yes/no. A new INTEGER column must be put here or be checked to be 0 or 1.
NUMBERS = {"days", "number", "app_version", "update_version", "systolic", "diastolic", "typed_by", "done_by", "not_up_after", "up_offset", "step", "sound_after", "speak_after", "wait_spoken", "wait_sound", "wait_quiet", "report_id", "removed_by", "page", "medicine_id", "alert_id", "answered_by", "added_by", "confirmed_by", "checking_by", "refill_days", "refill_told", "reminders", "id", "entered_by", "person_id", "owner_id", "recipient_id", "ended_by", "circle_id", "birth_year", "deficit", "floor", "correction",
           "start_offset", "end_offset", "eaten_offset", "measured_offset", "total_kcal", "issue_number", "used_by"}
# Tables that hold no circle's data: who there is, how they join, and how their phones sign in. Bug reports belong to a person.
NOT_A_CIRCLES = {"admin_message", "app_link", "speech_cost", "deleted_circle", "push_subscription", "person", "circle", "invitation", "phone", "one_time_code", "web_session", "sign_in_request", "bug_report"}
LINKS = {"typed_by": "person", "done_by": "person", "removed_by": "person", "entered_by": "person", "answered_by": "person", "added_by": "person", "confirmed_by": "person", "checking_by": "person", "circle_id": "circle", "person_id": "person", "owner_id": "person", "recipient_id": "person", "ended_by": "person", "used_by": "person"}


def broken_rules(db) -> list[str]:
    """What in the database's tables breaks the rules every table must follow."""
    broken = []
    for _, table, kind, _, _, strict in db.execute("PRAGMA table_list").fetchall():
        if kind != "table" or table.startswith("sqlite_"):
            continue
        if not strict:
            broken.append(f"{table} isn't strict")
        sql = db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
        columns = {name: (kind, key) for _, name, kind, _, _, key in db.execute(f"PRAGMA table_info({table})")}
        links = {row[3]: row[2] for row in db.execute(f"PRAGMA foreign_key_list({table})")}
        if table not in NOT_A_CIRCLES:
            if "circle_id" not in columns:
                broken.append(f"{table} has no circle id")
            # A notification's id is the stream's event id, one sequence for the server; its prompt key has the circle. A
            # consent's and a settings change's are the server's own too: an owner can answer the same question twice.
            elif not columns["circle_id"][1] and table not in ("notification", "consent", "settings_change"):
                broken.append(f"{table}'s key has no circle id")
        for name, (kind, _) in columns.items():
            if name in LINKS and links.get(name) != LINKS[name]:
                broken.append(f"{table}.{name} has no foreign key")
            if kind == "INTEGER" and name not in NUMBERS and not re.search(
                    rf"\b{name}\b[^,]*CHECK \({name} IN \(0, 1\)\)", sql):
                broken.append(f"{table}.{name} has no 0/1 check")
    return broken


class DatabaseRuleTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server())
        self.db = sqlite3.connect(self.s.path)
        self.addCleanup(self.db.close)

    def test_every_table_follows_the_rules(self):
        self.assertEqual(broken_rules(self.db), [])

    def test_a_table_that_breaks_them_is_caught(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE circle (id INTEGER PRIMARY KEY) STRICT;"
                         "CREATE TABLE a (id TEXT PRIMARY KEY) STRICT;"
                         "CREATE TABLE b (circle_id INTEGER, id TEXT, taken INTEGER, PRIMARY KEY (id));")
        self.assertEqual(sorted(broken_rules(db)), [
            "a has no circle id", "b isn't strict", "b's key has no circle id", "b.circle_id has no foreign key",
            "b.taken has no 0/1 check"])

    def refused(self, sql):
        """The server's own connection refuses `sql`."""
        with self.assertRaises(sqlite3.IntegrityError):
            with self.s.coach.store.transaction() as db:
                db.execute(sql)

    def test_the_database_refuses_bad_rows(self):
        self.refused("INSERT INTO weight VALUES (1, 'w', '2026-12-08T15:00:00.000Z', 0, 'heavy', '2026-12-08T15:00:00.000Z')")
        self.refused("UPDATE circle SET meal_times_chosen = 2")
        self.refused("INSERT INTO walk_time VALUES (99, '12:30')")

    def test_a_deleted_meal_cant_keep_its_food(self):
        self.refused("INSERT INTO meal (circle_id, id, caption, deleted_at) VALUES (1, 'm', 'rice', '2026-12-08T15:00:00.000Z')")
        self.refused("INSERT INTO meal (circle_id, id) VALUES (1, 'm')")

    def test_the_query_layer_wont_read_a_table_outside_the_circle(self):
        with self.assertRaises(KeyError):
            self.s.coach.circle(1).data.rows("phone", "token_hash")


if __name__ == "__main__":
    unittest.main()
