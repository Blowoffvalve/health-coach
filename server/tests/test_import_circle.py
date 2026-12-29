"""The admin's circle moves in from another server's database (#118): all of it, into theirs, or nothing."""
import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from coach import __main__ as cli
from coach import import_circle, schema, upgrade
from coach.import_circle import ImportRefused
from coach.server import _hash
from tests.harness import Server, Stream, steps
from tests.rehearse_import import ITS_OWN, others, without
from tests.test_circles import MARKS, READS, CircleApi, fill

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
CHOSEN = "UPDATE person SET home = 'full', account_name = 'zz-Ada', quiet_start = '22:00', quiet_end = '07:00', totp_secret = 'OLDSECRET'"
OLD_CIRCLE, OLD_OWNER = 9, 7


def dump(path):
    with contextlib.closing(sqlite3.connect(path)) as db:
        return list(db.iterdump())


class Moving(unittest.TestCase):
    """An old server with a filled circle, whose database was copied to `source`, and a new one with two circles."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.folder / "source.db"
        with Server(start=NOW) as old:
            api = CircleApi(self, old)
            fill(api)
            api.ok("DELETE", "/meals/same-id")
            api.ok("POST", "/meals", {"id": "kept", "caption": "zz-suya", "zone": "Africa/Lagos"})
            self.fill_more(old)
            self.was = {route: api.ok("GET", path) for route, path in READS.items()}
            self.old_token = api.token
            with contextlib.closing(sqlite3.connect(old.path)) as db:
                db.execute("VACUUM INTO ?", (str(self.source),))
        self.renumber()
        self.s = self.enterContext(Server(start=NOW, agreed=False, confirmed=False, upgraded=False))
        self.store = self.s.coach.store
        self.other = self.s.agree(self.s.coach.new_circle("Ada", confirmed=True))
        self.theirs = CircleApi(self, self.s, self.other)
        fill(self.theirs)

    def renumber(self):
        """Gives the old circle and its owner other ids than those they get on the new server."""
        with contextlib.closing(sqlite3.connect(self.source)) as db:
            for table in schema.TABLES:
                for link in db.execute(f"PRAGMA foreign_key_list({table})").fetchall():
                    if link[2] in ("person", "circle"):
                        db.execute(f"UPDATE {table} SET {link[3]} = ? WHERE {link[3]} IS NOT NULL",
                                   ({"person": OLD_OWNER, "circle": OLD_CIRCLE}[link[2]],))
            db.execute("UPDATE person SET id = ?", (OLD_OWNER,))
            db.execute("UPDATE circle SET id = ?", (OLD_CIRCLE,))
            db.commit()
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def fill_more(self, old):
        with old.coach.store.transaction() as db:
            db.execute(CHOSEN)
            db.execute("UPDATE circle SET owner_name = 'zz-Ada', first_unlock_at = '2026-12-08T13:00:00.000Z'")
            db.execute("INSERT INTO circle_condition VALUES (1, 'stroke', 1, '2026-12-01T00:00:00.000Z')")
            db.execute("INSERT INTO glucose_rise_dismissed VALUES (1, '2026-12-07T10:00:00.000Z', '2026-12-07T14:00:00.000Z')")
            db.execute("INSERT INTO to_do VALUES (1, 'zz-check', 'Check', 'Do it', '2026-12-07T00:00:00.000Z', NULL)")
            db.execute("INSERT INTO burn_correction VALUES (1, '2026-12-07', -100, '{}')")
            db.execute("INSERT INTO alert (circle_id, id, opened_at, ended_at) VALUES"
                       " (1, 1, '2026-12-07T10:00:00.000Z', '2026-12-07T11:00:00.000Z')")
            db.execute("INSERT INTO first_up VALUES (1, '2026-12-07', '2026-12-07T13:05:00.000Z', -21600)")
            db.execute("INSERT INTO explained_day VALUES (1, 'steps', '2026-12-05')")
            db.execute("UPDATE dose SET alert_id = 1")
            db.execute("INSERT INTO typed_blood_pressure VALUES (1, 1, '2026-12-07T13:05:00.000Z', -21600, 131, 81, 1, '2026-12-07T13:06:00.000Z')")
            db.execute("INSERT INTO blood_pressure_target VALUES (1, 130, 80)")
            db.execute("INSERT INTO measure_reminder VALUES (1, 1, '09:00', '19:00', '1234567', '2026-12-07T13:05:00.000Z')")
            db.execute("INSERT INTO measure_skipped VALUES (1, '2026-12-07', '2026-12-07T13:05:00.000Z')")
            db.execute("INSERT INTO watch_set_up VALUES (1, '2026-12-07', 1, '2026-12-07T13:05:00.000Z')")
            db.execute("INSERT INTO device_reminder VALUES (1, 1, '2026-12-07', '2026-12-07T13:05:00.000Z', NULL)")
            db.execute("INSERT INTO medicine_reminders VALUES (1, 'sound', 10, 10, 10, 30, 60, 0)")
            db.execute("INSERT OR IGNORE INTO spoken_sentence VALUES (1, 1, 'afternoon', 'zz-sentence')")
            db.execute("INSERT INTO time_off VALUES (1, '2026-12-03T00:00:00.000Z', '2026-12-04T00:00:00.000Z', 0)")
            db.execute("INSERT INTO lab_report (circle_id, id, tested_on, added_by, added_at) VALUES"
                       " (1, 1, '2026-12-01', 1, '2026-12-02T00:00:00.000Z')")
            db.execute("INSERT INTO lab_picture VALUES (1, 1, 1, 'image/png', x'00ff10')")

    def change_source(self, sql):
        with contextlib.closing(sqlite3.connect(self.source)) as db:
            db.executescript(sql)

    def bring_in(self, **k):
        return import_circle.import_circle(self.store, self.source, self.s.clock(), **k)

    def rows(self, path, table, whose):
        with contextlib.closing(sqlite3.connect(path)) as db:
            return db.execute(f"SELECT COUNT(*) FROM {table} WHERE {schema.SCOPE[table]} = ?", (whose,)).fetchone()[0]


class ImportTests(Moving):
    def test_every_row_is_there_and_no_table_was_left_out_of_the_test(self):
        counts = self.bring_in()
        self.assertEqual(set(counts), set(import_circle.COPIED))
        for table, n in counts.items():
            with self.subTest(table):
                self.assertGreater(n, 0, "the old server's circle has none, so this test proves nothing for it")
                self.assertEqual(n, self.rows(self.source, table, OLD_CIRCLE if schema.SCOPE[table] == "circle_id" else OLD_OWNER))
                self.assertEqual(n, self.rows(self.s.path, table, 1))
        self.assertEqual(self.store.read("PRAGMA foreign_key_check"), [])

    def test_the_app_shows_what_it_did_before(self):
        self.bring_in()
        self.s.agree(1)
        api = CircleApi(self, self.s)
        for route, path in READS.items():
            if route in ("/consent", "/phone/move"):
                continue
            with self.subTest(route):
                its_own = ITS_OWN.get(route, ())
                self.assertEqual(without(api.ok("GET", path), its_own), without(self.was[route], its_own))

    def test_the_circle_and_its_owner_keep_their_settings_but_not_how_they_signed_in(self):
        with self.store.transaction() as db:
            db.execute("UPDATE person SET totp_secret = 'NEWSECRET' WHERE id = 1")
        self.bring_in()
        self.assertEqual(self.store.read("SELECT time_zone, account_name, home, quiet_start, quiet_end, is_admin, totp_secret"
                                         " FROM person WHERE id = 1"),
                         [("Africa/Lagos", "zz-Ada", "full", "22:00", "07:00", 1, "NEWSECRET")])
        self.assertEqual(self.store.read("SELECT owner_name, meal_times_chosen, walk_times_chosen, first_unlock_at FROM circle"
                                         " WHERE id = 1"), [("zz-Ada", 1, 1, "2026-12-08T13:00:00.000Z")])
        self.assertEqual(self.s.call("GET", "/today", token=self.old_token)[0], 401)

    def test_what_the_new_server_already_knows_isnt_replaced_by_nothing(self):
        self.change_source("UPDATE person SET account_name = 'Owner', quiet_start = NULL, quiet_end = NULL;"
                           "UPDATE circle SET owner_name = 'Owner'")
        with self.store.transaction() as db:
            db.execute("UPDATE person SET account_name = 'Bisi', quiet_start = '21:00', quiet_end = '06:00', delivery = 'text'"
                       " WHERE id = 1")
            db.execute("UPDATE circle SET owner_name = 'Bisi' WHERE id = 1")
        self.bring_in()
        self.assertEqual(self.store.read("SELECT account_name, quiet_start, quiet_end, delivery FROM person WHERE id = 1"),
                         [("Bisi", "21:00", "06:00", "text")])
        self.assertEqual(self.store.read("SELECT owner_name FROM circle WHERE id = 1"), [("Bisi",)])

    def test_the_settings_chosen_on_the_new_server_make_way(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO walk_time VALUES (1, '09:09')")
            db.execute("INSERT INTO circle_module (circle_id, module, is_on) VALUES (1, 'walk', 0)")
        self.bring_in()
        self.assertEqual(self.store.read("SELECT time FROM walk_time WHERE circle_id = 1"), [("17:17",)])
        self.assertTrue(self.store.modules(1)["walk"])

    def test_a_to_do_of_the_new_servers_own_stays(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO to_do (circle_id, id, title, body, due_utc) VALUES (1, 'running-costs-2026-12', 'Costs', 'x', ?)",
                       (schema.utc_text(NOW),))
        self.change_source("INSERT INTO to_do (circle_id, id, title, body, due_utc) VALUES (9, 'z', 'Z', 'z', '2026-12-08T00:00:00.000Z')")
        self.bring_in()
        ids = {i for (i,) in self.store.read("SELECT id FROM to_do WHERE circle_id = 1")}
        self.assertLessEqual({"running-costs-2026-12", "z"}, ids)

    def test_the_to_do_to_set_up_the_admin_page_is_done_if_it_was_set_up_here(self):
        self.change_source("INSERT OR REPLACE INTO to_do (circle_id, id, title, body, due_utc)"
                           f" VALUES (9, '{schema.SET_UP_ADMIN}', 'Set up', 'x', '2026-12-08T00:00:00.000Z')")
        with self.store.transaction() as db:
            db.execute("UPDATE person SET totp_secret = 'NEWSECRET' WHERE id = 1")
        self.bring_in()
        self.assertEqual(self.store.read("SELECT done_utc FROM to_do WHERE circle_id = 1 AND id = ?", (schema.SET_UP_ADMIN,)),
                         [(schema.utc_text(NOW),)])

    def test_the_owner_is_asked_again_and_the_history_stays(self):
        self.bring_in()
        api = CircleApi(self, self.s)
        said = api.ok("GET", "/consent")
        self.assertFalse(said["agreed"])
        self.assertEqual(self.s.call("GET", "/today", token=api.token)[0], 428)
        self.assertEqual(self.s.coach.circle(1).tick(), [])
        self.assertEqual(self.store.read("SELECT who_was_present, withdrawn_at FROM consent WHERE circle_id = 1"),
                         [("Amara", schema.utc_text(NOW))] * 3)

    def test_a_deleted_meal_cant_come_back(self):
        self.bring_in()
        self.s.agree(1)
        api = CircleApi(self, self.s)
        self.s.call("POST", "/meals", {"id": "same-id", "caption": "late", "zone": "UTC"}, token=api.token)
        self.assertNotIn("same-id", [m["id"] for m in api.ok("GET", "/meals")["meals"]])

    def test_records_the_phone_sends_again_replace_the_imported_ones(self):
        self.bring_in()
        self.s.agree(1)
        api = CircleApi(self, self.s)
        before = self.rows(self.s.path, "health_record", 1)
        api.ok("POST", "/samples", {"samples": [steps("same-id", NOW - timedelta(hours=6), 7654)]})
        self.assertEqual(self.rows(self.s.path, "health_record", 1), before)

    def test_days_the_owner_kept_out_stay_out_when_the_phone_sends_everything_again(self):
        self.bring_in()
        self.s.agree(1)
        api = CircleApi(self, self.s)
        off, on = (datetime(2026, 12, day, 12, tzinfo=timezone.utc) for day in (3, 5))
        api.ok("POST", "/samples", {"samples": [steps("while-off", off, 10), steps("while-on", on, 10)]})
        self.assertEqual(self.store.read("SELECT key FROM health_record WHERE circle_id = 1 AND key LIKE 'while-%'"), [("while-on",)])

    def test_no_message_goes_out_again(self):
        from coach.engine import Candidate
        self.change_source("INSERT INTO notification (circle_id, recipient_id, status, kind, key, title, body, screen, created_utc,"
                           " local_date, expires_utc) VALUES (9, 7, 'sent', 'meal_prompt', 'meal_prompt:x', 'Lunch?', 'Lunch?',"
                           " 'camera', '2026-12-08T14:59:00.000Z', '2026-12-08', '2026-12-08T16:00:00.000Z')")
        self.bring_in()
        self.s.agree(1)
        self.s.coach.rules = [lambda state: [] if "meal_prompt:x" in state.sent_keys
                              else [Candidate("meal_prompt", "meal_prompt:x", "Lunch?", "Lunch?", "camera")]]
        api = CircleApi(self, self.s)
        with Stream(self.s, api.token) as stream:
            self.assertEqual(stream.backlog(), [])
        self.s.coach.circle(1).tick()
        self.assertEqual(self.store.read("SELECT COUNT(*) FROM notification WHERE circle_id = 1 AND key = 'meal_prompt:x'"), [(1,)])

    def test_a_phone_connected_meanwhile_isnt_sent_what_was_imported(self):
        self.s.agree(1)
        api = CircleApi(self, self.s)
        with Stream(self.s, api.token) as stream:
            stream.backlog()
            self.bring_in()
            self.s.agree(1)
            new = api.ok("POST", "/notifications/test", {})
            self.assertEqual(stream.message()["id"], new["id"])

    def test_a_message_both_servers_sent_is_kept_once(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO notification (circle_id, recipient_id, status, kind, key, title, body, screen, created_utc)"
                       " VALUES (1, 1, 'dropped', 'data_stall', 'data_stall:same', 'mine', 'mine', 'home', 'x')")
        self.bring_in()
        self.assertEqual(self.store.read("SELECT title FROM notification WHERE circle_id = 1 AND key = 'data_stall:same'"),
                         [("zz-stall",)])

    def test_other_circles_are_as_they_were(self):
        mine = import_circle.Ids(1, 1)
        before = others(self.s.path, mine)
        self.assertTrue(before["meal"] and before["notification"] and before["phone"])
        self.bring_in()
        self.assertEqual(others(self.s.path, mine), before)

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        before = dump(self.s.path)
        self.bring_in()
        copy = upgrade.before_import(self.s.path)
        self.assertEqual(dump(copy), before)
        # The deploy script puts back anything called .before-* when a commit doesn't come up.
        self.assertNotIn(".before-", copy.name)
        self.s.clock.advance(days=6)
        self.s.coach.tick()
        self.assertTrue(copy.exists())
        self.s.clock.advance(days=1, minutes=1)
        self.s.coach.tick()
        self.assertFalse(copy.exists())

    def test_a_dry_run_counts_the_same_and_writes_nothing(self):
        before = dump(self.s.path)
        counts = self.bring_in(dry_run=True)
        self.assertEqual(dump(self.s.path), before)
        self.assertFalse(upgrade.before_import(self.s.path).exists())
        self.assertEqual(self.bring_in(), counts)


class RefusalTests(Moving):
    def refused(self, why, **k):
        before, files = dump(self.s.path), set(os.listdir(self.s.path.parent))
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run), self.assertRaisesRegex(ImportRefused, why) as raised:
                self.bring_in(dry_run=dry_run)
            for mark in MARKS:
                self.assertNotIn(mark, str(raised.exception))
        self.assertEqual(dump(self.s.path), before)
        self.assertEqual(set(os.listdir(self.s.path.parent)), files)

    def test_another_schema_version(self):
        self.change_source(f"PRAGMA user_version = {schema.VERSION - 2}")
        self.refused("version")

    def test_more_than_one_circle(self):
        self.change_source("INSERT INTO person (id) VALUES (2); INSERT INTO circle (id, owner_id, created_at) VALUES (2, 2, 'x')")
        self.refused("2 circles")

    def test_a_caregiver_even_a_former_one(self):
        self.change_source("INSERT INTO person (id) VALUES (2);"
                           "INSERT INTO membership (circle_id, person_id, caregiver_circle_alias, ended_at) VALUES (9, 2, 'zz-Bola', 'x')")
        self.refused("caregiver")

    def test_coach_turned_off_there(self):
        self.change_source("INSERT INTO time_off (circle_id, off_at) VALUES (9, '2026-12-08T00:00:00.000Z')")
        self.refused("turned off there")

    def test_coach_turned_off_here(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO time_off (circle_id, off_at) VALUES (1, '2026-12-08T00:00:00.000Z')")
        self.refused("turned off on this server")

    def test_a_row_of_someone_elses(self):
        self.change_source("INSERT INTO person (id) VALUES (2); UPDATE medicine SET confirmed_by = 2")
        self.refused("medicine")

    def test_a_circle_that_has_health_data(self):
        for table, sql in {
                "weight": "INSERT INTO weight VALUES (1, 'w', 'x', 0, 80, 'x')",
                "circle_condition": "INSERT INTO circle_condition VALUES (1, 'stroke', 1, 'x')"}.items():
            with self.subTest(table):
                with self.store.transaction() as db:
                    db.execute(sql)
                self.refused(table)
                with self.store.transaction() as db:
                    db.execute(f"DELETE FROM {table} WHERE circle_id = 1")

    def test_a_second_import(self):
        self.bring_in()
        self.refused("already has")

    def test_a_file_that_isnt_a_database_or_isnt_there(self):
        self.source.write_text("zz-not a database, but long enough to be looked at as one" * 20)
        self.refused("can't be read")
        self.source.unlink()
        self.refused("can't be read")
        self.assertFalse(self.source.exists())

    def test_one_that_fails_half_way_leaves_the_database_as_it_was(self):
        # The new server has a row with that key, in the last table copied.
        with self.store.transaction() as db:
            db.execute("INSERT INTO bug_report (person_id, id, title, body, created_utc) VALUES (1, 'same-id', 'mine', 'mine', 'x')")
        before = dump(self.s.path)
        with self.assertRaisesRegex(ImportRefused, "bug_report"):
            self.bring_in()
        self.assertEqual(dump(self.s.path), before)
        self.assertFalse(upgrade.before_import(self.s.path).exists())


class DecidedTests(unittest.TestCase):
    """Whoever adds a table or a column has to say whether it moves (`coach/import_circle.py`)."""

    def test_every_table_is_decided(self):
        decided = [*import_circle.COPIED, *import_circle.NOT_COPIED]
        self.assertEqual(sorted(decided), sorted(schema.TABLES))
        self.assertLessEqual(set(import_circle.COPIED), set(schema.SCOPE))
        self.assertLessEqual({*import_circle.HEALTH, *import_circle.REPLACED}, set(import_circle.COPIED))

    def test_every_column_of_the_person_and_the_circle_is_decided(self):
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            schema.create(db)
            for table, decided in (("person", import_circle.PERSON), ("circle", import_circle.CIRCLE)):
                self.assertEqual(set(decided), {row[1] for row in db.execute(f"PRAGMA table_info({table})")}, table)


class CommandTests(Moving):
    def run_command(self, *args):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"COACH_DB": str(self.s.path)}), contextlib.redirect_stdout(out):
            cli.main(["coach", "import-circle", *args])
        return out.getvalue()

    def test_it_prints_counts_and_nothing_of_what_is_in_them(self):
        dry = self.run_command(str(self.source), "--dry-run")
        self.assertIn("Dry run", dry)
        self.assertEqual(self.rows(self.s.path, "meal", 1), 0)
        done = self.run_command(str(self.source))
        self.assertEqual(self.rows(self.s.path, "meal", 1), 2)
        for said in (dry, done):
            self.assertRegex(said, r"meal +2\n")
            for mark in (*MARKS, "stroke", "Amara"):
                self.assertNotIn(mark, said)

    def test_a_refusal_is_one_line_and_an_error(self):
        self.change_source("PRAGMA user_version = 1")
        with self.assertRaises(SystemExit) as stopped:
            self.run_command(str(self.source))
        self.assertIn("Nothing was imported", stopped.exception.code)

    def test_an_unknown_option_is_refused(self):
        # A mistyped --dry-run must not import.
        with self.assertRaises(SystemExit):
            self.run_command(str(self.source), "--dryrun")
        self.assertEqual(self.rows(self.s.path, "meal", 1), 0)


if __name__ == "__main__":
    unittest.main()
