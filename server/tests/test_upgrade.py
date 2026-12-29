"""The single-user server's database becomes a circle of one (#68): in place, copied first, or not at all."""
import contextlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coach import totp, upgrade
from coach.server import _hash
from coach.store import Preferences
from coach.upgrade import UpgradeError
from coach.medicines import is_missed
from tests.harness import SINGLE_USER_SCHEMA, Browser, Server, Stream, circles_database, conditions_database, consent_database, invitations_database, lab_reports_database, ladder_database, medicines_database, people_database, preferences_database, settings_change_database, sign_in_database, simple_home_database, single_user_database, turning_off_database

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)  # 09:00 in Chicago
FOOD = json.dumps([{"name": "egusi soup", "kcal": 650}])
OLD = f"""
INSERT INTO app_token VALUES ('{_hash("phone")}', '2026-12-01T00:00:00+00:00', 0), ('{_hash("mac")}', '2026-12-01T00:00:00+00:00', 1);
INSERT INTO pairing_code VALUES ('{_hash("12345678")}', '2026-12-08T15:05:00+00:00', 0);
INSERT INTO phone_state VALUES ('phone_zone', 'America/Chicago'), ('last_upload', '2026-12-08T14:55:00.000Z'),
    ('meal_windows_set', '2026-12-01T00:00:00.000Z');
INSERT INTO sample VALUES
    ('s1', 's1', 'steps', 'fit', '2026-12-08T13:00:00.000Z', '2026-12-08T13:15:00.000Z', -21600, -21600, 1200, '2026-12-08T13:20:00.000Z', NULL),
    ('phone|blood_glucose|2026-12-08T12:00:00.000Z', NULL, 'blood_glucose', 'phone', '2026-12-08T12:00:00.000Z', NULL, -21600, NULL, 101.5, '2026-12-08T13:20:00.000Z', NULL);
INSERT INTO profile VALUES (1, 'male', 35, 180, 90, '2026-12-05T12:00:00.000Z');
INSERT INTO budget_setting VALUES (1, 400, 1600, 1.3, '2026-12-01T00:00:00.000Z');
INSERT INTO meal_window VALUES ('Lunch', '12:00', '14:00');
INSERT INTO sleep_setting VALUES (1, '23:00', '07:00', '2026-12-01T00:00:00.000Z', 'Lights low');
INSERT INTO meal VALUES
    ('live', '2026-12-08T14:00:00.000Z', -21600, 'egusi', '{FOOD}', 700, '2026-12-08T14:00:00.000Z', NULL, '["less rice"]', NULL),
    ('gone', '2026-12-08T14:10:00.000Z', -21600, 'SECRETcaption', '[{{"name": "SECRETfood", "kcal": 1}}]', 1, '2026-12-08T14:10:00.000Z', '2026-12-08T14:20:00.000Z', '["SECRETnote"]', '[]');
INSERT INTO estimate_call VALUES ('2026-12-08T14:00:00.000Z', 6000, 1, NULL);
INSERT INTO notification VALUES
    (7, 'meal_prompt', 'meal_prompt:2026-12-07:lunch', 'Have you eaten?', 'Lunch?', 'camera', '2026-12-07T19:00:00.000Z', '2026-12-07', '2026-12-07T20:00:00.000Z', '2026-12-07T19:00:01.000Z'),
    (9, 'test', NULL, 'Test', 'Test', 'home', '2026-12-08T14:30:00.000Z', '2026-12-08', '2026-12-08T15:30:00.000Z', NULL);
INSERT INTO weight VALUES ('w1', '2026-12-01T13:00:00.000Z', -21600, 95, '2026-12-01T13:00:00.000Z');
INSERT INTO phone_unlock VALUES ('2026-12-08T05:11:11.000Z'), ('2026-12-08T13:22:22.000Z'), ('2026-12-08T14:33:33.000Z');
INSERT INTO rise_declined VALUES ('2026-12-07T10:00:00.000Z', '2026-12-07T14:00:00.000Z');
INSERT INTO reminder VALUES ('missed-meal-review', 'Check', 'Do it', '2026-12-07T00:00:00.000Z', NULL);
INSERT INTO recalibration VALUES ('2026-12-07', -100, '2026-12-07T13:00:00.000Z', '{{}}');
INSERT INTO bug_report VALUES ('bug', 'It broke', 'It broke', '2026-12-07T13:00:00.000Z', 3, 'https://example.org/3', NULL);
INSERT INTO quiet VALUES
    ('summary:2026-12-08', 'summary', 'Your morning summary', 'Slept well.', 'home', '2026-12-08T12:00:00.000Z', 1),
    ('wind_down:2026-12-07', 'wind_down', 'Wind down', 'Bed', 'home', '2026-12-08T04:00:00.000Z', 0);
"""


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "coach.db"
        self.copy = self.folder / "coach.db.before-circles"

    def old(self, script=OLD):
        single_user_database(self.path, script)

    def dump(self, path=None):
        db = sqlite3.connect(path or self.path)
        try:
            return list(db.iterdump())
        finally:
            db.close()

    def stored(self, sql):
        db = sqlite3.connect(self.path)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()


class CircleOfOneTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.old()
        self.before = self.dump()
        self.s = self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def get(self, path, token="phone"):
        status, answer = self.s.call("GET", path, token=token)
        self.assertEqual(status, 200, answer)
        return answer

    def test_the_phone_stays_paired_and_every_answer_is_as_it_was(self):
        # Worked by hand from OLD: BMR 10x90 + 6.25x180 - 5x35 + 5 = 1855, x 1.3 = 2411.5, - 100 correction, - 400.
        self.assertEqual(self.get("/today"), {
            "date": "2026-12-08", "zone": "America/Chicago", "steps": 1200,
            "glucose": {"mg_dl": 101.5, "time": "2026-12-08T12:00:00.000Z", "source": "phone"},
            "budget": {"eaten": 700, "target": 1912, "remaining": 1212, "basis": "profile", "burn": 2312}})
        self.assertEqual(self.get("/profile"), {"sex": "male", "age": 35, "height_cm": 180, "weight_kg": 90})
        self.assertEqual([(m["id"], m["time"], m["caption"], m["notes"]) for m in self.get("/meals")["meals"]],
                         [("live", "2026-12-08T08:00:00-06:00", "egusi", ["less rice"])])
        self.assertEqual(self.get("/settings/budget"), {"deficit": 400, "floor": 1600, "activity_factor": 1.3, "burn_correction": -100})
        self.assertEqual(self.get("/settings/meal-windows")["windows"], [{"name": "Lunch", "start": "12:00", "end": "14:00"}])
        self.assertEqual(self.get("/settings/walk-times"), {"times": None})
        self.assertEqual(self.get("/settings/sleep"), {"bedtime": "23:00", "wake": "07:00", "wind_down_check": "Lights low"})
        self.assertEqual(self.get("/bugs")["bugs"][0]["issue"], {"number": 3, "url": "https://example.org/3"})
        self.assertEqual(self.get("/status")["last_upload"], "2026-12-08T14:55:00.000Z")
        # A record without an id of its own still says so.
        self.assertEqual([r["id"] for r in self.get("/samples?type=blood_glucose")["samples"]], [None])
        self.assertEqual([r["id"] for r in self.get("/samples?type=steps")["samples"]], ["s1"])
        self.assertEqual([n["id"] for n in self.get("/notifications")["notifications"]], [9])
        self.assertIn("missed-meal-review", [r["id"] for r in self.get("/reminders")["reminders"]])

    def test_tokens_and_codes_keep_what_they_could_do(self):
        self.assertEqual(self.s.call("PUT", "/settings/walk-times", {"times": []}, token="mac")[0], 403)
        self.assertEqual(self.get("/profile", token="mac")["age"], 35)
        self.assertEqual(self.s.call("POST", "/pair", {"code": "12345678"})[0], 200)

    def test_a_reconnecting_phone_gets_what_it_missed_and_newer_messages_have_newer_ids(self):
        with Stream(self.s, "phone", last_id=7) as stream:
            self.assertEqual([m["id"] for m in stream.backlog()], [9])
            sent = self.s.call("POST", "/notifications/test", {}, token="phone")[1]
            self.assertGreater(sent["id"], 9)
            self.assertEqual(stream.message()["id"], sent["id"])

    def test_the_weight_held_only_in_the_profile_becomes_a_weight(self):
        self.assertEqual([(w["weight_kg"], w["time"]) for w in self.get("/weights")["weights"]],
                         [(95, "2026-12-01T07:00:00-06:00"), (90, "2026-12-05T06:00:00-06:00")])

    def test_the_user_is_asked_once_to_confirm_the_birth_year(self):
        asked = lambda: [r["body"] for r in self.get("/reminders")["reminders"] if r["id"] == "confirm-birth-year"]
        self.assertIn("1991", asked()[0])
        self.s.call("PUT", "/profile", {"sex": "male", "birth_year": 1990, "height_cm": 180, "weight_kg": 90}, token="phone")
        self.assertEqual((asked(), self.get("/profile")["age"]), ([], 36))

    def test_only_todays_first_unlock_after_waking_is_kept(self):
        self.assertEqual(self.stored("SELECT first_unlock_at FROM circle"), [("2026-12-08T13:22:22.000Z",)])

    def test_messages_kept_back_overnight_keep_their_state(self):
        self.assertEqual(self.stored("SELECT status, key FROM notification WHERE status <> 'sent' ORDER BY key"),
                         [("held", "summary:2026-12-08"), ("dropped", "wind_down:2026-12-07")])
        sent = self.s.coach.tick()
        self.assertEqual([(m["kind"], m["body"]) for m in sent], [("summary", "Slept well.")])
        self.assertEqual(self.s.coach.tick(), [])

    def test_nothing_the_upgrade_dropped_is_left_in_the_database(self):
        stored = b"".join(p.read_bytes() for p in self.folder.iterdir() if p != self.copy)
        for gone in (b"SECRET", b"2026-12-08T14:33:33", b"2026-12-08T05:11:11", b"phone_unlock", b"estimate_call"):
            self.assertNotIn(gone, stored)
        self.assertEqual(self.stored("SELECT id, deleted_at FROM meal WHERE deleted_at IS NOT NULL"),
                         [("gone", "2026-12-08T14:20:00.000Z")])

    def test_the_copy_is_the_old_database_and_goes_after_a_week(self):
        self.assertEqual(self.dump(self.copy), self.before)
        self.assertEqual(self.copy.stat().st_mode, self.path.stat().st_mode)
        self.s.clock.advance(days=6)
        self.s.coach.tick()
        self.assertTrue(self.copy.exists())
        self.s.clock.advance(days=1)
        self.s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_the_old_server_cant_open_it_as_its_own_while_the_copy_is_there(self):
        # Put back by a failed deploy it would find none of its tables, make empty ones, look healthy and take uploads
        # into them. It has to fail instead, until the copy is put back (coach-deploy) or no longer needed.
        opened = lambda: sqlite3.connect(self.path).executescript(SINGLE_USER_SCHEMA)
        with self.assertRaises(sqlite3.OperationalError):
            opened()
        self.s.clock.advance(days=8)
        self.s.coach.tick()
        self.assertEqual(self.stored("SELECT name FROM sqlite_master WHERE type = 'view'"), [])

    def test_a_server_killed_while_copying_leaves_nothing_that_looks_like_a_copy(self):
        # coach-deploy puts a finished copy back over the database; half of one must never be taken for it.
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "coach.db"
        single_user_database(path, OLD)
        before = self.dump(path)
        killed = subprocess.run([sys.executable, "-c", """if True:
            import os, sqlite3, sys
            from datetime import datetime, timezone
            from pathlib import Path
            from coach import upgrade
            upgrade.shutil.copymode = lambda *_: os._exit(9)
            path = Path(sys.argv[1])
            upgrade.bring_up_to_date(sqlite3.connect(path, isolation_level=None), path, datetime.now(timezone.utc))
            """, str(path)], cwd=Path(__file__).parent.parent)
        self.assertEqual(killed.returncode, 9)
        self.assertEqual(list(folder.glob("*.before-*")), [])
        self.assertEqual(self.dump(path), before)
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db:
            upgrade.bring_up_to_date(db, path, NOW)
        self.assertEqual(self.dump(folder / "coach.db.before-circles"), before)
        self.assertEqual(list(folder.glob("*.copying")), [])

    def test_starting_again_changes_nothing(self):
        before = self.dump()
        with Server(start=NOW, db=self.path):
            self.assertEqual(self.dump(), before)


# The first circles server's (#68): the phone, a later full token that isn't one, the Mac's, and a code not used yet.
PEOPLE = f"""
UPDATE circle SET last_upload_at = '2026-12-08T14:55:00.000Z' WHERE id = 1;
UPDATE person SET time_zone = 'America/Chicago';
INSERT INTO app_token (token_hash, person_id, created_at, read_only) VALUES
    ('{_hash("later")}', 1, '2026-12-04T06:29:38.653527+00:00', 0), ('{_hash("phone")}', 1, '2026-12-01T00:35:36.529958+00:00', 0),
    ('{_hash("mac")}', 1, '2026-12-04T06:33:17.316652+00:00', 1);
INSERT INTO pairing_code (code_hash, person_id, expires_at) VALUES ('{_hash("12345678")}', 1, '2026-12-08T15:05:00+00:00');
INSERT INTO weight VALUES (1, 'w1', '2026-12-01T13:00:00.000Z', -21600, 95, '2026-12-01T13:00:00.000Z');
"""


def tables(path):
    db = sqlite3.connect(path)
    try:
        names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {n: db.execute(f"PRAGMA table_info({n})").fetchall() + db.execute(f"PRAGMA index_list({n})").fetchall()
                for n in names}
    finally:
        db.close()


class PeopleTests(Upgrade):
    """The first circles server's database gets people with roles, and phones (#69)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-people"

    def start(self, script=PEOPLE):
        circles_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_first_phone_and_the_macs_token_keep_working_and_the_later_one_stops(self):
        # Only one phone can stay, and nothing recorded which token is in use.
        s = self.start()
        self.assertEqual([s.call("GET", "/weights", token=t)[0] for t in ("phone", "mac", "later")], [200, 200, 401])
        self.assertEqual(s.call("GET", "/weights", token="phone")[1]["weights"][0]["weight_kg"], 95)
        self.assertEqual(s.call("PUT", "/settings/walk-times", {"times": []}, token="mac")[0], 403)
        self.assertEqual(s.call("GET", "/setup", token="phone")[1]["phone_paired"], "2026-12-01T00:35:36.530Z")
        self.assertEqual(s.call("POST", "/pair", {"code": "12345678"})[0], 200)
        self.assertEqual(s.call("GET", "/weights", token="phone")[0], 401)

    def test_the_owner_becomes_the_admin(self):
        self.start()
        self.assertEqual(self.stored("SELECT id, is_admin, account_name, time_zone FROM person"), [(1, 1, "Owner", "America/Chicago")])

    def test_the_single_user_servers_later_token_stops_too(self):
        single_user_database(self.path, OLD + f"INSERT INTO app_token VALUES ('{_hash('later')}', '2026-12-02T00:00:00+00:00', 0);")
        s = self.enterContext(Server(start=NOW, db=self.path, rules=[]))
        self.assertEqual([s.call("GET", "/weights", token=t)[0] for t in ("phone", "mac", "later")], [200, 200, 401])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        columns = lambda path: {t: sorted(r[1:] for r in rows) for t, rows in tables(path).items()}
        self.assertEqual(columns(self.path), columns(new.path))
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        # coach-deploy puts any coach.db.before-* made during a failed deploy back.
        older = self.folder / "coach.db.before-circles"
        older.write_bytes(b"from the upgrade before")
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        self.assertTrue(older.exists())
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_and_the_older_copy_alone(self):
        older = self.folder / "coach.db.before-circles"
        older.write_bytes(b"from the upgrade before")
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE phone (id INTEGER PRIMARY KEY);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())
        self.assertTrue(older.exists())


# The people server's (#69): the owner's phone, a caregiver, a report already filed, and a code not used yet.
SIGN_IN = f"""
UPDATE circle SET last_upload_at = '2026-12-08T14:55:00.000Z' WHERE id = 1;
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (1, '{_hash("phone")}', 0, '2026-12-01T00:00:00.000Z');
INSERT INTO pairing_code (code_hash, person_id, expires_at) VALUES ('{_hash("12345678")}', 1, '2026-12-08T15:05:00+00:00');
INSERT INTO bug_report (person_id, id, title, body, created_utc, issue_number, issue_url) VALUES
    (1, 'bug', 'It broke', 'It broke', '2026-12-07T13:00:00.000Z', 3, 'https://example.org/3');
"""


class SignInTests(Upgrade):
    """The people server's database gets web sign-in, and modules, all on as they have been (#70)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-sign-in"

    def start(self, script=SIGN_IN):
        people_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_phone_the_reports_and_an_unused_code_carry_on(self):
        s = self.start()
        self.assertEqual(s.call("GET", "/bugs", token="phone")[1]["bugs"][0]["issue"]["number"], 3)
        self.assertEqual(s.call("POST", "/pair", {"code": "12345678"})[0], 200)
        self.assertEqual(s.call("POST", "/pair", {"code": "12345678"})[0], 403)
        self.assertEqual(self.stored("SELECT DISTINCT is_on FROM circle_module WHERE module <> 'medication'"), [(1,)])

    def test_the_admin_has_a_to_do_to_set_up_sign_in_until_they_have(self):
        s = self.start()
        asked = lambda: [r["id"] for r in s.call("GET", "/reminders", token="phone")[1]["reminders"]]
        self.assertEqual(asked(), ["admin-sign-in", "new-medication"])
        browser, secret = Browser(s), totp.new_secret()
        browser.post("/in/" + s.coach.new_sign_in_link(1))
        browser.post("/admin/code", secret=secret, code=totp.code(secret, s.clock()))
        self.assertEqual(asked(), ["new-medication"])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE web_session (id INTEGER PRIMARY KEY);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


# The web sign-in server's (#70): the owner's phone, and a circle made on the admin page whose phone has sent nothing yet.
CONSENT = f"""
UPDATE circle SET last_upload_at = '2026-12-08T14:55:00.000Z' WHERE id = 1;
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (1, '{_hash("phone")}', 0, '2026-12-01T00:00:00.000Z');
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (1, '{_hash("mac")}', 1, '2026-12-01T00:00:00.000Z');
INSERT INTO person (id, account_name) VALUES (2, 'Rose');
INSERT INTO circle (id, owner_id, created_at) VALUES (2, 2, '2026-12-01T00:00:00.000Z');
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (2, '{_hash("rose")}', 0, '2026-12-07T00:00:00.000Z');
"""


class ConsentTests(Upgrade):
    """The web sign-in server's database gets consent: whoever used the app goes on, everyone else is asked first (#71)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-consent"

    def start(self, script=CONSENT):
        sign_in_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_an_owner_whose_data_is_there_goes_on_and_is_asked_only_about_speech(self):
        s = self.start()
        self.assertEqual(s.call("POST", "/samples", {"samples": []}, token="phone")[0], 200)
        self.assertEqual(s.call("POST", "/meals", {"caption": "rice"}, token="phone")[0], 200)
        asked = s.call("GET", "/consent", token="phone")[1]
        self.assertEqual((asked["agreed"], [q["answer"] for q in asked["questions"]]), (True, [True, True, None]))

    def test_the_record_says_they_werent_asked(self):
        self.start()
        self.assertEqual(self.stored("SELECT circle_id, asked_about, agreed, text_version, who_was_present FROM consent ORDER BY id"),
                         [(1, "cloud_and_circle", 1, "before-asking", ""), (1, "ai_photos", 1, "before-asking", "")])

    def test_an_owner_whose_phone_sent_nothing_is_asked_first(self):
        s = self.start()
        self.assertEqual(s.call("POST", "/samples", {"samples": []}, token="rose")[0], 428)

    def test_a_phone_paired_to_an_older_server_goes_on_too(self):
        for make, script in ((single_user_database, OLD), (circles_database, PEOPLE), (people_database, SIGN_IN)):
            path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "coach.db"
            make(path, script)
            with self.subTest(make.__name__), Server(start=NOW, db=path, rules=[]) as s:
                self.assertEqual(s.call("GET", "/today", token="phone")[0], 200)

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE consent (id INTEGER PRIMARY KEY);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class SettingsChangeTests(Upgrade):
    """The consent server's database gets the record of settings changes, empty (#108)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-settings-change"

    def start(self, script=f"""
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (1, '{_hash("phone")}', 0, '2026-12-01T00:00:00.000Z');
INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)
    VALUES (1, 'cloud_and_circle', 1, '1', '2026-12-01T00:00:00.000Z', '');
UPDATE circle_module SET is_on = 0 WHERE module = 'walk';
INSERT INTO walk_time (circle_id, time) VALUES (1, '12:30');
"""):
        consent_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_everything_stays_and_nothing_is_recorded_yet(self):
        s = self.start()
        self.assertEqual(s.call("GET", "/settings/changes", token="phone"), (200, {"changes": []}))
        self.assertFalse(s.call("GET", "/settings/modules", token="phone")[1]["walk"])
        self.assertEqual(self.stored("SELECT time FROM walk_time"), [("12:30",)])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE settings_change (id INTEGER PRIMARY KEY);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class ConditionsTests(Upgrade):
    """The settings-change server's database gets conditions, none yet, and its modules stay as they are (#72)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-conditions"

    def start(self, script=f"""
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (1, '{_hash("phone")}', 0, '2026-12-01T00:00:00.000Z');
INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)
    VALUES (1, 'cloud_and_circle', 1, '1', '2026-12-01T00:00:00.000Z', '');
UPDATE circle_module SET is_on = 0 WHERE module = 'glucose';
INSERT INTO health_record (circle_id, key, type, source, start_utc, value, received_at)
    VALUES (1, 'g', 'blood_glucose', 'cgm', '2026-12-08T12:00:00.000Z', 101, '2026-12-08T13:00:00.000Z');
"""):
        settings_change_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_modules_stay_and_nobody_is_asked_about_what_they_switched_off(self):
        s = self.start()
        s.coach.tick()
        self.assertEqual(s.call("GET", "/settings/modules", token="phone")[1],
                         {"glucose": False, "meals": True, "weigh_in": True, "walk": True, "sleep": True, "medication": False})
        self.assertEqual([r["id"] for r in s.call("GET", "/reminders", token="phone")[1]["reminders"]], ["new-medication"])

    def test_every_older_database_keeps_its_modules_on(self):
        for make in (single_user_database, circles_database, people_database, sign_in_database, consent_database):
            path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "coach.db"
            make(path)
            with self.subTest(make.__name__), Server(start=NOW, db=path, rules=[]) as s:
                modules = s.coach.store.modules(1)
                self.assertEqual((modules.pop("medication"), set(modules.values())), (False, {True}))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE circle_condition (id INTEGER PRIMARY KEY);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class SimpleHomeTests(Upgrade):
    """The conditions server's database gets Simple and Full Home, and whoever is there keeps the app they know (#73)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-simple-home"

    def start(self, script=f"""
INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (1, '{_hash("phone")}', 0, '2026-12-01T00:00:00.000Z');
INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)
    VALUES (1, 'cloud_and_circle', 1, '1', '2026-12-01T00:00:00.000Z', '');
"""):
        conditions_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_an_owner_who_is_there_keeps_full_and_a_new_one_gets_simple(self):
        s = self.start()
        self.assertEqual(s.call("GET", "/home", token="phone")[1]["home"], "full")
        self.assertEqual(s.call("GET", "/home", token=s.pair(s.agree(s.coach.new_circle("Rose"))))[1]["home"], "simple")

    def test_every_older_database_keeps_full(self):
        for make in (single_user_database, circles_database, people_database, sign_in_database, consent_database,
                     settings_change_database, simple_home_database, invitations_database, medicines_database, preferences_database,
                     lab_reports_database, turning_off_database):
            path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "coach.db"
            make(path)
            with self.subTest(make.__name__), Server(start=NOW, db=path, rules=[], agreed=True) as s:
                self.assertEqual(s.call("GET", "/home", token=s.pair())[1]["home"], "full")

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE person ADD COLUMN home INTEGER;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class InvitationTests(Upgrade):
    """The Simple Home server's database gets invitations, and who is in a circle or was removed stays so (#74)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-invitations"

    def start(self, script="""
INSERT INTO person (id, account_name) VALUES (2, 'Amara'), (3, 'Tayo');
INSERT INTO membership (circle_id, person_id, caregiver_circle_alias, joined_at, allowed_at, ended_at, ended_by) VALUES
    (1, 2, 'Amara', '2026-12-01T00:00:00.000Z', '2026-12-01T00:00:00.000Z', NULL, NULL),
    (1, 3, 'Tayo', '2026-12-01T00:00:00.000Z', NULL, '2026-12-02T00:00:00.000Z', 1);
"""):
        simple_home_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_who_is_in_stays_in_and_who_the_owner_removed_still_needs_them(self):
        store = self.start().coach.store
        self.assertEqual([c.alias for c in store.caregivers(1)], ["Amara"])
        store.add_caregiver(1, 3, "Tayo", NOW, False, None)
        self.assertTrue(store.needs_owner(1, 3))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE invitation (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class MedicineTests(Upgrade):
    """The invitations server's database gets medicines, switched off, and "nearby" goes (#56)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-medicines"

    def start(self, script="""
INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)
    VALUES (1, 'cloud_and_circle', 1, '2', '2026-12-01T00:00:00.000Z', '');
INSERT INTO person (id, account_name) VALUES (2, 'Amara');
INSERT INTO membership (circle_id, person_id, is_primary, is_nearby, caregiver_circle_alias, joined_at, allowed_at) VALUES
    (1, 2, 1, 1, 'Amara', '2026-12-01T00:00:00.000Z', '2026-12-01T00:00:00.000Z');
"""):
        invitations_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_medicines_are_off_the_other_features_stay_and_the_owner_is_told_once(self):
        s = self.start()
        token = s.pair()
        modules = s.call("GET", "/settings/modules", token=token)[1]
        self.assertEqual((modules.pop("medication"), set(modules.values())), (False, {True}))
        s.coach.tick()
        # Not sent through choosing features again.
        self.assertEqual([r["id"] for r in s.call("GET", "/reminders", token=token)[1]["reminders"]], ["new-medication"])

    def test_deciding_on_it_answers_the_to_do(self):
        s = self.start()
        token = s.pair()
        s.call("PUT", "/settings/modules", {"medication": True}, token=token)
        self.assertEqual(s.call("GET", "/reminders", token=token)[1]["reminders"], [])

    def test_nothing_is_kept_for_an_owner_who_hasnt_agreed(self):
        self.assertEqual(self.start("").coach.circle().data.rows("to_do", "id"), [])

    def test_who_is_in_stays_in(self):
        [amara] = self.start().coach.store.caregivers(1)
        self.assertEqual((amara.alias, amara.is_primary, amara.is_allowed), ("Amara", True, True))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE medicine (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class PreferencesTests(Upgrade):
    """The medicines server's database gets text or voice, which nobody has chosen yet (#77)."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-preferences"

    def start(self, script="""
INSERT INTO person (id, time_zone, account_name, quiet_start, quiet_end, digest_cadence)
    VALUES (2, 'Europe/London', 'Amara', '22:00', '07:00', 'weekly');
"""):
        medicines_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_what_was_chosen_stays_and_the_rest_is_the_default(self):
        store = self.start().coach.store
        self.assertEqual(store.preferences(2), Preferences("Europe/London", "22:00", "07:00", "weekly", voice=False))
        self.assertTrue(store.preferences(1).voice)

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE person ADD COLUMN delivery TEXT;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class LabReportTests(Upgrade):
    """The preferences server's database gets lab reports (#60), and the medicines in it stay."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-lab-reports"

    def start(self, script="""
INSERT INTO medicine (circle_id, id, name, strength, directions, amount, unit, weekdays, added_by, added_at)
    VALUES (1, 1, 'Metformin', '500 mg', '', 1, 'tablet', '1234567', 1, '2026-12-01T00:00:00.000Z');
"""):
        preferences_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_medicines_stay_and_a_lab_report_can_be_added(self):
        circle = self.start().coach.circle(1)
        self.assertEqual([m.full_name for m in circle.medication.all()], ["Metformin 500 mg"])
        circle.labs.add(1, b"\xff\xd8\xff a picture", NOW.date())
        self.assertEqual(len(circle.labs.all()), 1)

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE lab_picture (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class TurningOffTests(Upgrade):
    """The lab-reports server's database can have coach turned off (#76), and nothing in it is off."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-turning-off"

    def start(self, script="""
INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)
    VALUES (1, 'cloud_and_circle', 1, '3', '2026-12-01T00:00:00.000Z', 'Amara');
INSERT INTO lab_report (circle_id, id, tested_on, added_by, added_at) VALUES (1, 1, '2026-12-01', 1, '2026-12-01T00:00:00.000Z');
INSERT INTO lab_picture (circle_id, report_id, page, mime, picture) VALUES (1, 1, 1, 'image/jpeg', x'ffd8ff');
"""):
        lab_reports_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_coach_is_on_with_what_was_there_and_can_be_turned_off(self):
        circle = self.start().coach.circle(1)
        self.assertEqual((circle.data.agreed, circle.turning_off.state()["turned_off"], len(circle.labs.all())), (True, None, 1))
        circle.turning_off.turn_off()
        self.assertFalse(circle.data.agreed)

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE time_off (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class LadderTests(Upgrade):
    """The turning-off server's medicines go on as they were (#133): they make a sound at any hour, and what was missed stays so."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-ladder"

    def start(self, script="""
INSERT INTO phone (person_id, token_hash, paired_at) VALUES (1, 'x', '2026-12-01T00:00:00.000Z');
INSERT INTO medicine (circle_id, id, name, strength, directions, amount, unit, weekdays, added_by, added_at, confirmed_by, confirmed_at,
                      planned_until, planned_local)
    VALUES (1, 1, 'Amlodipine', '5 mg', '', 1, 'tablet', '1234567', 1, '2026-12-01T00:00:00.000Z', 1, '2026-12-01T00:00:00.000Z',
            '2026-12-01T00:00:00.000Z', '2026-12-01T00:00'),
           (1, 2, 'Draft', '', '', NULL, '', '1234567', 1, '2026-12-01T00:00:00.000Z', NULL, NULL, NULL, NULL);
INSERT INTO dose (circle_id, medicine_id, due_local, due_utc, amount, reminders, reminded_at)
    VALUES (1, 1, '2026-12-02T08:00', '2026-12-02T08:00:00.000Z', 1, 3, '2026-12-02T08:30:00.000Z'),
           (1, 1, '2026-12-03T08:00', '2026-12-03T08:00:00.000Z', 1, 1, '2026-12-03T08:00:00.000Z');
"""):
        turning_off_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_medicines_keep_their_sound_and_missed_doses_stay_missed(self):
        medication = self.start().coach.circle(1).medication
        self.assertEqual({m.name: m.quiet_sound for m in medication.all()}, {"Amlodipine": True, "Draft": None})
        doses = medication.doses(NOW - timedelta(days=30))
        self.assertEqual([(d.due_local, is_missed(d), d.is_asked) for d in doses],
                         [("2026-12-02T08:00", True, False), ("2026-12-03T08:00", False, False)])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE medicine_reminders (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class NewTimesTests(Upgrade):
    """The ladder server's medicines keep their times (#150), which can change now."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-new-times"

    def start(self, script="""
INSERT INTO medicine (circle_id, id, name, strength, directions, amount, unit, weekdays, added_by, added_at, confirmed_by, confirmed_at,
                      planned_until, planned_local)
    VALUES (1, 1, 'Amlodipine', '5 mg', '', 1, 'tablet', '1234567', 1, '2026-12-01T00:00:00.000Z', 1, '2026-12-01T00:00:00.000Z',
            '2026-12-01T00:00:00.000Z', '2026-12-01T00:00');
INSERT INTO dose_time (circle_id, medicine_id, time) VALUES (1, 1, '08:00'), (1, 1, '20:00');
"""):
        ladder_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_times_stay_and_can_change(self):
        medication = self.start().coach.circle(1).medication
        self.assertEqual(medication.find(1).when, "Every day at 8 am and 8 pm")
        medication.change_times(1, 1, medication.new_times(medication.find(1), ["09:00"], "1234567"))
        self.assertEqual(medication.find(1).when, "Every day at 9 am")

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE dose_time ADD COLUMN ends_on TEXT;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class RefusedUpgradeTests(Upgrade):
    def test_a_row_that_breaks_the_rules_stops_it_with_the_old_database_untouched(self):
        for table, script in {
            "meal": "UPDATE meal SET total_kcal = 'lots' WHERE id = 'live'",
            "sample": "UPDATE sample SET value = 'SECRETvalue' WHERE key = 's1'",
            "profile": "UPDATE profile SET age = 'thirty'",
            "weight": "UPDATE weight SET measured_offset = 1.5",
            "app_token": "UPDATE app_token SET read_only = 2 WHERE read_only = 1",
            "quiet": "UPDATE quiet SET held = 2 WHERE held = 1",
        }.items():
            with self.subTest(table):
                for file in self.folder.iterdir():
                    file.unlink()
                self.old(OLD + script + ";")
                before = self.dump()
                with self.assertRaises(UpgradeError) as refused:
                    Server(start=NOW, db=self.path).__enter__()
                self.assertIn(table, str(refused.exception))
                self.assertNotIn("SECRET", str(refused.exception))
                self.assertEqual(self.dump(), before)
                self.assertFalse(self.copy.exists())

    def test_a_database_from_a_newer_server_is_left_alone(self):
        self.old()
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA user_version = 99")
        db.close()
        before = self.dump()
        with self.assertRaises(UpgradeError):
            Server(start=NOW, db=self.path).__enter__()
        self.assertEqual(self.dump(), before)

    def test_a_reader_holding_the_file_delays_only_the_wiping(self):
        self.old()
        reader = sqlite3.connect(self.path, isolation_level=None)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM meal").fetchall()
        with contextlib.redirect_stdout(io.StringIO()) as log, Server(start=NOW, db=self.path) as s:
            self.assertEqual(s.call("GET", "/profile", token="phone")[1]["age"], 35)
        self.assertIn("not fully wiped", log.getvalue())
        reader.close()
        with Server(start=NOW, db=self.path):
            stored = b"".join(p.read_bytes() for p in self.folder.iterdir() if p != self.copy)
            self.assertNotIn(b"SECRET", stored)


class ProfileWeightTests(Upgrade):
    def test_a_profile_weight_that_came_from_the_log_isnt_added_again(self):
        self.old(OLD + "UPDATE profile SET weight_kg = 95, updated_at = '2026-12-01T13:00:00.000Z';")
        with Server(start=NOW, db=self.path) as s:
            self.assertEqual([w["weight_kg"] for w in s.call("GET", "/weights", token="phone")[1]["weights"]], [95])

    def test_without_a_profile_nobody_is_asked_about_a_birth_year(self):
        self.old("")
        with Server(start=NOW, db=self.path) as s:
            s.agree(1)
            self.assertEqual(s.call("GET", "/reminders", token=s.pair())[1]["reminders"], [])


if __name__ == "__main__":
    unittest.main()
