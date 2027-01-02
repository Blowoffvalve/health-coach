"""An older database is brought up to date in place, copied first, or not at all; one too old is refused (#146)."""
import contextlib
import hashlib
import io
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coach import schema, upgrade
from coach.app_release import MOVED_KEYS
from coach.medicines import is_missed
from coach.upgrade import UpgradeError
from tests.harness import full_screen_database, changed_meals_database, OLDER, Server, admin_messages_database, evening_database, blood_pressure_database, devices_database, phones_database, first_up_database, ladder_database, measuring_database, new_times_database, notifications_off_database, numbered_database, offline_database, reasons_database, setup_database, silent_device_database, spoken_database, time_zones_database, turning_off_database

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)  # 09:00 in Chicago


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "coach.db"

    def dump(self, path=None):
        with contextlib.closing(sqlite3.connect(path or self.path)) as db:
            return list(db.iterdump())

    def stored(self, sql):
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    def run_sql(self, script):
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            db.executescript(script)


def tables(path):
    db = sqlite3.connect(path)
    try:
        names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {n: db.execute(f"PRAGMA table_info({n})").fetchall() + db.execute(f"PRAGMA index_list({n})").fetchall()
                for n in names}
    finally:
        db.close()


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
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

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
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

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


class FirstUpTests(Upgrade):
    """The database from before first up and "not up yet" (#137): an open alert stays open, and the days before are worked out."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-first-up"

    def start(self, script="""
INSERT INTO alert (circle_id, id, opened_at) VALUES (1, 1, '2026-12-08T10:00:00.000Z');
INSERT INTO person (id) VALUES (2);
INSERT INTO membership (circle_id, person_id, caregiver_circle_alias, allowed_at) VALUES (1, 2, 'Sade', '2026-12-01T00:00:00.000Z');
INSERT INTO health_record (circle_id, key, type, source, start_utc, end_utc, start_offset, end_offset, value, received_at)
    VALUES (1, 'a', 'steps', 'x', '2026-11-02T13:10:00.000Z', '2026-11-02T13:25:00.000Z', -21600, -21600, 400, '2026-11-02T14:00:00.000Z'),
           (1, 'b', 'sleep', 'x', '2026-11-04T05:00:00.000Z', '2026-11-04T12:30:00.000Z', -21600, -21600, 450, '2026-11-04T14:00:00.000Z');
"""):
        new_times_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[], agreed=True))

    def test_what_there_is_stays_and_the_alert_starts_at_2_hours(self):
        self.start()
        self.assertEqual(self.stored("SELECT id, kind, about_day, ended_at FROM alert"), [(1, "missed_dose", None, None)])
        self.assertEqual(self.stored("SELECT not_up_after FROM circle"), [(2,)])
        self.assertEqual(self.stored("SELECT not_up FROM membership"), [(1,)])

    def test_the_days_before_are_worked_out_on_the_clock_there_was_then(self):
        self.start().coach.tick()
        self.assertEqual(self.stored("SELECT local_date, up_utc, up_offset FROM first_up"),
                         [("2026-11-02", "2026-11-02T13:10:00.000Z", -21600), ("2026-11-04", "2026-11-04T12:30:00.000Z", -21600)])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))
        self.assertEqual(self.stored("SELECT sql FROM sqlite_master WHERE name = 'one_open_alert'"),
                         sqlite3.connect(new.path).execute("SELECT sql FROM sqlite_master WHERE name = 'one_open_alert'").fetchall())
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

    def test_the_database_is_copied_first_and_the_copy_goes_after_a_week(self):
        s = self.start()
        self.assertEqual(self.dump(self.copy), self.before)
        s.clock.advance(days=7)
        s.coach.tick()
        self.assertFalse(self.copy.exists())

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE first_up (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse(self.copy.exists())


class EveryUpgradeTests(Upgrade):
    """What holds whichever version it starts from."""

    def setUp(self):
        super().setUp()
        self.copy = self.folder / "coach.db.before-ladder"

    def test_a_server_killed_while_copying_leaves_nothing_that_looks_like_a_copy(self):
        # coach-deploy puts a finished copy back over the database; half of one must never be taken for it.
        turning_off_database(self.path)
        before = self.dump()
        killed = subprocess.run([sys.executable, "-c", """if True:
            import os, sqlite3, sys
            from datetime import datetime, timezone
            from pathlib import Path
            from coach import upgrade
            upgrade.shutil.copymode = lambda *_: os._exit(9)
            path = Path(sys.argv[1])
            upgrade.bring_up_to_date(sqlite3.connect(path, isolation_level=None), path, datetime.now(timezone.utc))
            """, str(self.path)], cwd=Path(__file__).parent.parent)
        self.assertEqual(killed.returncode, 9)
        self.assertEqual(list(self.folder.glob("*.before-*")), [])
        self.assertEqual(self.dump(), before)
        with contextlib.closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            upgrade.bring_up_to_date(db, self.path, NOW)
        self.assertEqual(self.dump(self.copy), before)
        self.assertEqual(list(self.folder.glob("*.copying")), [])

    def test_the_copy_can_be_read_by_whoever_could_read_the_database(self):
        turning_off_database(self.path)
        self.path.chmod(0o640)
        with Server(start=NOW, db=self.path):
            self.assertEqual(self.copy.stat().st_mode, self.path.stat().st_mode)

    def test_starting_again_changes_nothing(self):
        turning_off_database(self.path)
        with Server(start=NOW, db=self.path):
            before = self.dump()
        with Server(start=NOW, db=self.path):
            self.assertEqual(self.dump(), before)

    def with_deleted_text(self):
        """A database with something deleted from it that SQLite hasn't wiped."""
        turning_off_database(self.path)
        self.run_sql("""PRAGMA secure_delete=OFF;
            INSERT INTO person (id, account_name) VALUES (2, 'SECRET' || hex(randomblob(9000)));
            DELETE FROM person WHERE id = 2;""")
        self.assertIn(b"SECRET", self.path.read_bytes())

    def in_the_files(self):
        return b"".join(p.read_bytes() for p in self.folder.iterdir())

    def test_nothing_deleted_is_left_in_the_database_or_the_copy(self):
        self.with_deleted_text()
        with Server(start=NOW, db=self.path):
            self.assertTrue(self.copy.exists())
            self.assertNotIn(b"SECRET", self.in_the_files())

    def test_a_reader_holding_the_file_delays_only_the_wiping(self):
        self.with_deleted_text()
        reader = sqlite3.connect(self.path, isolation_level=None)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM person").fetchall()
        with contextlib.redirect_stdout(io.StringIO()) as log, Server(start=NOW, db=self.path, agreed=True) as s:
            self.assertEqual(s.call("GET", "/home", token=s.pair())[0], 200)
        self.assertIn("not fully wiped", log.getvalue())
        self.assertEqual(self.stored("PRAGMA user_version"), [(schema.UPGRADED,)])
        reader.close()
        with Server(start=NOW, db=self.path):
            self.assertNotIn(b"SECRET", self.in_the_files())
            self.assertEqual(self.stored("PRAGMA user_version"), [(schema.VERSION,)])


class BloodPressureTests(Upgrade):
    """The database from before blood pressure (#155): alerts and the doses they are about stay, and nobody is asked again."""

    def start(self, script="""
INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)
    VALUES (1, 'cloud_and_circle', 1, '3', '2026-12-01T00:00:00.000Z', '');
INSERT INTO person (id) VALUES (2);
INSERT INTO membership (circle_id, person_id, caregiver_circle_alias, allowed_at) VALUES (1, 2, 'Sade', '2026-12-01T00:00:00.000Z');
INSERT INTO medicine (circle_id, id, name, strength, directions, amount, unit, weekdays, added_by, added_at, confirmed_by, confirmed_at,
                      planned_until, planned_local)
    VALUES (1, 1, 'Amlodipine', '5 mg', '', 1, 'tablet', '1234567', 1, '2026-12-01T00:00:00.000Z', 1, '2026-12-01T00:00:00.000Z',
            '2026-12-01T00:00:00.000Z', '2026-12-01T00:00');
INSERT INTO alert (circle_id, id, opened_at, ended_at, kind, about_day)
    VALUES (1, 1, '2026-12-07T10:00:00.000Z', NULL, 'missed_dose', NULL),
           (1, 2, '2026-12-07T10:00:00.000Z', '2026-12-07T11:00:00.000Z', 'not_up', '2026-12-07');
INSERT INTO dose (circle_id, medicine_id, due_local, due_utc, amount, alert_id)
    VALUES (1, 1, '2026-12-07T08:00', '2026-12-07T08:00:00.000Z', 1, 1);
"""):
        first_up_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_alerts_and_their_doses_stay(self):
        self.start()
        self.assertEqual(self.stored("SELECT id, kind, about_day, about_at, ended_at IS NULL FROM alert ORDER BY id"),
                         [(1, "missed_dose", None, None, 1), (2, "not_up", "2026-12-07", None, 0)])
        self.assertEqual(self.stored("SELECT alert_id FROM dose"), [(1,)])
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

    def test_it_starts_switched_off_with_a_to_do_that_says_it_is_there(self):
        circle = self.start().coach.circle(1)
        self.assertFalse(circle.blood_pressure.is_on)
        there = lambda: self.stored("SELECT id FROM to_do WHERE done_utc IS NULL AND id = 'new-blood-pressure'")
        self.assertEqual(len(there()), 1)
        self.assertNotIn("Features", self.stored("SELECT body FROM to_do")[0][0])
        circle.change_setting("modules", {"blood_pressure": False}, 1)
        self.assertEqual(there(), [])

    def test_a_caregiver_who_was_there_isnt_asked_and_gets_the_alert(self):
        self.start()
        self.assertEqual(self.stored("SELECT high_pressure, high_pressure_wakes, alerts_asked FROM membership"), [(1, 1, 1)])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-blood-pressure"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE membership ADD COLUMN alerts_asked INTEGER;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-blood-pressure").exists())


class MeasuringTests(Upgrade):
    """The database from before reminders to measure blood pressure (#157)."""

    def start(self, script="""
INSERT INTO typed_blood_pressure VALUES (1, 1, '2026-12-07T13:05:00.000Z', 0, 131, 81, 1, '2026-12-07T13:06:00.000Z');
INSERT INTO blood_pressure_target VALUES (1, 130, 80);
UPDATE circle_module SET is_on = 1;
INSERT INTO circle_module (circle_id, module, is_on) VALUES (1, 'blood_pressure', 1);
"""):
        blood_pressure_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[], agreed=True))

    def test_readings_and_target_stay_and_nobody_is_reminded(self):
        circle = self.start().coach.circle(1)
        self.assertEqual([r.said for r in circle.blood_pressure.readings()], ["131/81"])
        self.assertEqual(circle.blood_pressure.target.said, "130/80")
        self.assertEqual(circle.measuring.for_phone(), {"on": False, "reminders": []})

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-measuring"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE watch_set_up (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-measuring").exists())


class DevicesTests(Upgrade):
    """The database from before records said what measured them (#163): those there are unknown, and a Fitbit still counts."""

    def start(self, script="""
INSERT INTO health_record (circle_id, key, type, source, start_utc, end_utc, value, received_at)
    VALUES (1, 'a', 'steps', 'com.google.android.apps.fitness', '2026-12-07T13:10:00.000Z', '2026-12-07T13:25:00.000Z', 400, '2026-12-07T14:00:00.000Z');
INSERT INTO to_do (circle_id, id, title, body, due_utc)
    VALUES (1, 'new-blood-pressure', 'New: blood pressure', 'From a watch or typed in.', '2026-12-07T14:00:00.000Z');
"""):
        measuring_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_records_stay_and_the_fitbit_is_still_theirs(self):
        circle = self.start().coach.circle(1)
        self.assertEqual(self.stored("SELECT key, value, device_type FROM health_record"), [("a", 400, "unknown")])
        self.assertTrue(circle.devices.has_watch)

    def test_the_to_do_about_blood_pressure_no_longer_speaks_of_a_watch(self):
        self.start()
        self.assertNotIn("watch", self.stored("SELECT body FROM to_do WHERE id = 'new-blood-pressure'")[0][0])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-devices"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE health_record ADD COLUMN device_type TEXT;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-devices").exists())


class PhoneReportTests(Upgrade):
    """The database from before phones reported their settings (#130): everything stays, and nothing is known about a phone until it says."""

    def start(self, script="""
INSERT INTO phone (person_id, token_hash, paired_at) VALUES (1, 'x', '2026-12-01T00:00:00.000Z');
INSERT INTO health_record (circle_id, key, type, source, start_utc, end_utc, value, received_at, device_type)
    VALUES (1, 'a', 'steps', 'x', '2026-12-07T13:10:00.000Z', '2026-12-07T13:25:00.000Z', 400, '2026-12-07T14:00:00.000Z', 'watch');
"""):
        devices_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_phones_and_records_stay_and_there_is_no_report(self):
        store = self.start().coach.store
        self.assertEqual(self.stored("SELECT key, value, device_type FROM health_record"), [("a", 400, "watch")])
        self.assertEqual(len(store.phones(1)), 1)
        self.assertIsNone(store.phone_report(1))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-phone-report"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE phone_report (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-phone-report").exists())


class SilentDeviceTests(Upgrade):
    """The database from before the reminder that a watch or band stopped sending (#166): everything stays, and there has been none."""

    def start(self, script="""
INSERT INTO health_record (circle_id, key, type, source, start_utc, end_utc, value, received_at, device_type)
    VALUES (1, 'a', 'steps', 'x', '2026-12-07T13:10:00.000Z', '2026-12-07T13:25:00.000Z', 400, '2026-12-07T14:00:00.000Z', 'watch');
"""):
        phones_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[], agreed=True))

    def test_records_stay_and_nothing_is_shown_yet(self):
        circle = self.start().coach.circle(1)
        self.assertEqual(self.stored("SELECT key, value, device_type FROM health_record"), [("a", 400, "watch")])
        self.assertIsNone(circle.silent_device.reminder())

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-silent-device"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE device_reminder (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-silent-device").exists())


class ReasonsTests(Upgrade):
    """The database from before a day could have a reason (#138): none has one."""

    def start(self, script="INSERT INTO weight VALUES (1, 'w', '2026-12-07T13:10:00.000Z', 0, 70.5, '2026-12-07T13:10:00.000Z');"):
        silent_device_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_readings_stay_and_no_day_has_a_reason(self):
        circle = self.start().coach.circle(1)
        self.assertEqual(self.stored("SELECT weight_kg FROM weight"), [(70.5,)])
        self.assertEqual(circle.overview.explained("weight"), set())

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-reasons"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE explained_day (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-reasons").exists())


class SpokenTests(Upgrade):
    """The database from before a blood pressure reading could be said aloud (#158): those there are were typed in."""

    def start(self, script="""
INSERT INTO typed_blood_pressure VALUES (1, 1, '2026-12-07T13:05:00.000Z', 0, 131, 81, 1, '2026-12-07T13:06:00.000Z');
"""):
        reasons_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_readings_stay_as_typed_ones(self):
        [reading] = self.start().coach.circle(1).blood_pressure.readings()
        self.assertEqual((reading.said, reading.by, reading.is_spoken), ("131/81", 1, False))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-spoken"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE speech_cost (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-spoken").exists())


class SetupTests(Upgrade):
    """The database from before the guided setup (#132): what a phone reported stays."""

    def start(self, script="""
INSERT INTO phone (id, person_id, token_hash, paired_at) VALUES (1, 1, 'x', '2026-12-07T13:10:00.000Z');
INSERT INTO phone_report VALUES (1, '2026-12-07T14:00:00.000Z', '{"steps": true}', 1, 0, 1, 1, 34, NULL, NULL, NULL, 'Google', 'Pixel 8', '16');
"""):
        spoken_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_a_report_stays_with_only_the_steps_it_tells(self):
        report = self.start().coach.store.phone_report(1)
        self.assertEqual((report.model, report.setup_steps), ("Pixel 8", None))
        self.assertEqual([(s.name, s.is_done) for s in report.steps()],
                         [("Health readings", True), ("Running in the background", False), ("Notifications", True), ("Updates", True)])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-setup"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE app_link (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-setup").exists())


class EveningTests(Upgrade):
    """The database from before measuring could be put off until the evening (#188): what was put off by then stays so all day."""

    def start(self, script="INSERT INTO measure_skipped VALUES (1, '2026-12-07', '2026-12-07T13:05:00.000Z');"):
        setup_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_what_was_put_off_is_until_another_day(self):
        self.start()
        self.assertEqual(self.stored("SELECT * FROM measure_skipped"), [(1, "2026-12-07", "2026-12-07T13:05:00.000Z", 0)])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-evening"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("DROP TABLE measure_skipped;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-evening").exists())


class TimeZonesTests(Upgrade):
    """The database from before caregivers confirmed their time zone (#93): what there is stays, and everyone is asked."""

    def start(self, script="INSERT INTO person (id, account_name, time_zone) VALUES (2, 'Amara', 'America/New_York');"):
        evening_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_zone_stays_unconfirmed_and_owners_dont_see_it_yet(self):
        own = self.start().coach.store.own_time(2)
        self.assertEqual((own.zone, own.is_confirmed, own.is_known, own.is_shown, own.declined), ("America/New_York", False, False, True, None))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-time-zones"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE person ADD COLUMN show_time INTEGER;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-time-zones").exists())


class NumberedTests(Upgrade):
    """The database from before a phone's reports were numbered (#226): the one there is stays, until the phone sends its next."""

    def start(self, script="""
INSERT INTO phone (person_id, token_hash, paired_at) VALUES (1, 'x', '2026-12-01T00:00:00.000Z');
INSERT INTO phone_report (circle_id, reported_at, battery_exempt, can_notify, can_install, app_version, maker, model, android)
    VALUES (1, '2026-12-07T14:00:00.000Z', 1, 1, 1, 34, 'Google', 'Pixel 8', '16');
"""):
        time_zones_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_report_stays_and_any_number_replaces_it(self):
        report = self.start().coach.store.phone_report(1)
        self.assertEqual((report.app_version, report.number), (34, 0))

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-numbered"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("DROP TABLE phone_report;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-numbered").exists())


class OfflineTests(Upgrade):
    """The database from before caregivers were told that a phone is offline (#179): an alert that is open stays so, with its doses, and everyone
    is told of the new ones."""

    def start(self, script="""
INSERT INTO person (id, account_name) VALUES (2, 'Amara');
INSERT INTO membership (circle_id, person_id, caregiver_circle_alias, allowed_at, not_up, alerts_asked) VALUES (1, 2, 'Amara', '2026-12-01T00:00:00.000Z', 0, 1);
INSERT INTO medicine (circle_id, id, name, strength, directions, amount, unit, weekdays, added_by, added_at)
    VALUES (1, 1, 'Amlodipine', '5 mg', '', 1, 'tablet', '1234567', 1, '2026-12-01T00:00:00.000Z');
INSERT INTO alert (circle_id, id, opened_at, everyone_at, checking_by, checking_since)
    VALUES (1, 1, '2026-12-07T21:00:00.000Z', '2026-12-07T22:00:00.000Z', 2, '2026-12-07T22:10:00.000Z');
INSERT INTO dose (circle_id, medicine_id, due_local, due_utc, amount, alert_id, missed_at)
    VALUES (1, 1, '2026-12-07T20:00', '2026-12-07T20:00:00.000Z', 1, 1, '2026-12-07T21:00:00.000Z');
"""):
        numbered_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_alerts_and_choices_stay_and_everyone_is_told_of_the_phone(self):
        [there] = self.start().coach.store.caregivers(1)
        self.assertEqual((there.not_up, there.high_pressure, there.phone_offline, there.phone_back, there.alerts_asked), (False, True, True, True, True))
        self.assertEqual(self.stored("SELECT id, kind, checking_by, checking_since, back_at FROM alert"),
                         [(1, "missed_dose", 2, "2026-12-07T22:10:00.000Z", None)])
        self.assertEqual(self.stored("SELECT alert_id FROM dose"), [(1,)])
        self.assertEqual(self.stored("PRAGMA foreign_key_check"), [])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-offline"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE membership ADD COLUMN phone_back INTEGER;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-offline").exists())


class NotificationsOffTests(Upgrade):
    """The database from before caregivers were told that notifications are off on the owner's phone (#267): the phone's report stays, and
    nobody has said OK yet."""

    def start(self, script="""
INSERT INTO phone (person_id, token_hash, paired_at) VALUES (1, 'x', '2026-12-01T00:00:00.000Z');
INSERT INTO phone_report (circle_id, reported_at, number, battery_exempt, can_notify, can_install, app_version, maker, model, android)
    VALUES (1, '2026-12-07T14:00:00.000Z', 7, 1, 0, 1, 34, 'Google', 'Pixel 8', '16');
"""):
        offline_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_the_report_stays_and_nobody_has_said_ok(self):
        report = self.start().coach.store.phone_report(1)
        self.assertEqual((report.number, report.can_notify), (7, False))
        self.assertEqual(self.stored("SELECT * FROM notifications_off_dismissed"), [])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-notifications-off"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE notifications_off_dismissed (id INTEGER);")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-notifications-off").exists())


class AdminMessagesTests(Upgrade):
    """The database from before chores for running the server went through ntfy alone (#219)."""

    def start(self, script="", **settings):
        notifications_off_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[], **settings))

    def to_do(self, name, done=None, circle=1):
        done = f"'{done}'" if done else "NULL"
        return f"INSERT INTO to_do VALUES ({circle}, '{name}', 't', 'b', '2026-12-05T10:00:00.000Z', {done});"

    def message(self, to_do, delivered):
        return ("INSERT INTO notification (circle_id, recipient_id, kind, key, title, body, screen, created_utc, expires_utc, local_date, status, delivered_utc)"
                f" VALUES (1, 1, 'reminder', 'reminder:{to_do}', 't', 'b', 'home', '2026-12-08T10:00:00.000Z', '2026-12-09T10:00:00.000Z', '2026-12-08', 'sent',"
                f" {repr(delivered) if delivered else 'NULL'});")

    def test_the_open_ones_go_and_the_owners_own_stay(self):
        chores = ("running-costs-2026-12", "back-up-signing-key", "back-up-app-key", "missed-meal-review")
        self.start("INSERT INTO person (id) VALUES (2); INSERT INTO circle (id, owner_id, created_at) VALUES (2, 2, '2026-12-01T00:00:00.000Z');"
                   + "".join(map(self.to_do, chores)) + self.to_do("missed-meal-review", circle=2)
                   + self.to_do("running-costs-2026-11", "2026-11-20T00:00:00.000Z")
                   + self.to_do("confirm-birth-year") + self.to_do("circle-access-2-1") + self.to_do("refill-1-7-1", circle=2))
        self.assertEqual(self.stored("SELECT circle_id, id FROM to_do ORDER BY circle_id, id"),
                         [(1, "circle-access-2-1"), (1, "confirm-birth-year"), (1, "running-costs-2026-11"), (2, "refill-1-7-1")])

    def test_a_phone_that_was_offline_gets_no_message_about_one(self):
        self.start(self.message("missed-meal-review", None) + self.message("back-up-signing-key", "2026-12-08T10:00:00.000Z")
                   + self.message("confirm-birth-year", None))
        self.assertEqual(self.stored("SELECT key FROM notification ORDER BY key"),
                         [("reminder:back-up-signing-key",), ("reminder:confirm-birth-year",)])

    def spend_and_publish(self, s):
        """What the admin is told once AI cost a lot and a build with the key since #111 is out."""
        s.model.spent = 1000.0
        upload = self.folder / "new.apk"
        upload.write_bytes(b"build")
        s.coach.app.publish(upload, 7, "0.5", hashlib.sha256(b"build").hexdigest(), MOVED_KEYS[1])
        s.coach.check_spending()
        s.coach.check_signing_key()
        return [text for _, text in s.push.all()]

    COSTS, KEY = "Running costs are at $1000 of $50 this month.", "Back up the app's signing key. The steps are in server/README.md."

    def test_what_the_admin_was_told_isnt_said_again(self):
        for costs_done in (None, "2026-12-06T10:00:00.000Z"):
            with self.subTest(costs_done=costs_done):
                self.path.unlink(missing_ok=True)
                shutil.rmtree(self.folder / "app", ignore_errors=True)
                s = self.start(self.to_do("running-costs-2026-12", costs_done) + self.to_do("back-up-signing-key", "2026-12-06T10:00:00.000Z"))
                self.assertEqual(self.spend_and_publish(s), [])

    def test_a_key_not_backed_up_yet_and_another_month_are(self):
        s = self.start(self.to_do("running-costs-2026-11") + self.to_do("back-up-signing-key")
                       + self.to_do("back-up-app-key", "2026-12-06T10:00:00.000Z"))
        self.assertEqual(self.spend_and_publish(s), [self.COSTS, self.KEY])
        s.coach.check_signing_key()
        self.assertTrue(s.push.quiet())

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start(self.to_do("missed-meal-review"))
        self.assertEqual(self.dump(self.folder / "coach.db.before-admin-messages"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("CREATE TABLE admin_message (id INTEGER);" + self.to_do("missed-meal-review"))
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-admin-messages").exists())


class ChangedMealsTests(Upgrade):
    """The database from before a meal kept when it was last changed (#181): the meals stay, and any change to one counts."""

    def start(self, script="""
INSERT INTO meal (circle_id, id, eaten_utc, eaten_offset, items, total_kcal, created_at)
    VALUES (1, 'rice', '2026-12-08T13:00:00.000Z', -21600, '[{"name": "rice", "kcal": 400}]', 400, '2026-12-08T13:00:00.000Z');
INSERT INTO meal (circle_id, id, deleted_at) VALUES (1, 'gone', '2026-12-08T13:00:00.000Z');
"""):
        admin_messages_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_meals_stay_and_take_a_change_made_at_any_time(self):
        s = self.start()
        s.agree(1)
        token = s.pair()
        status, answer = s.call("PUT", "/meals/rice", {"total_kcal": 500, "changed_at": "2026-12-01T08:00:00Z"}, token=token)
        self.assertEqual((status, answer["meal"]["total_kcal"]), (200, 500))
        self.assertEqual(self.stored("SELECT id, changed_at FROM meal ORDER BY id"), [("gone", None), ("rice", "2026-12-01T08:00:00.000Z")])

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))

    def test_the_database_is_copied_first(self):
        self.start()
        self.assertEqual(self.dump(self.folder / "coach.db.before-changed-meals"), self.before)

    def test_a_failed_upgrade_leaves_the_database_alone(self):
        with self.assertRaises(UpgradeError):
            self.start("ALTER TABLE meal ADD COLUMN estimate_id TEXT;")
        self.assertEqual(self.dump(), self.before)
        self.assertFalse((self.folder / "coach.db.before-changed-meals").exists())


class FullScreenTests(Upgrade):
    """The database from before the medicine alarm's full screen was a choice (#111)."""

    def test_it_is_on_and_the_rest_stays_as_chosen(self):
        changed_meals_database(self.path, "INSERT INTO medicine_reminders VALUES (1, 'sound', 5, 10, 10, 30, 60, 0);")
        before = self.dump()
        s = self.enterContext(Server(start=NOW, db=self.path, rules=[]))
        chosen = s.coach.circle(1).medication.reminders()
        self.assertEqual((chosen["highest"], chosen["sound_after"], chosen["show_name"], chosen["full_screen"]), ("sound", 5, False, True))
        self.assertEqual(self.dump(self.folder / "coach.db.before-full-screen"), before)


class GlucoseNoticesTests(Upgrade):
    """The database from before caregivers could be told about glucose (#327)."""

    def start(self, script="INSERT INTO person (id) VALUES (2);"
                           "INSERT INTO membership (circle_id, person_id, caregiver_circle_alias, allowed_at, not_up, alerts_asked)"
                           " VALUES (1, 2, 'Sade', '2026-12-02T00:00:00.000Z', 0, 1);"):
        full_screen_database(self.path, script)
        self.before = self.dump()
        return self.enterContext(Server(start=NOW, db=self.path, rules=[]))

    def test_nobody_is_told_until_they_say_so_and_the_rest_stays_as_chosen(self):
        there = self.start().coach.store.caregiver(1, 2)
        self.assertEqual((there.glucose, there.not_up, there.phone_back, there.alerts_asked), (False, False, True, True))
        self.assertEqual(self.dump(self.folder / "coach.db.before-glucose-notices"), self.before)

    def test_the_tables_are_those_of_a_new_database(self):
        self.start()
        new = self.enterContext(Server(db=self.folder / "new.db", rules=[]))
        shape = lambda path: {n: sorted(r[1:] for r in rows) for n, rows in tables(path).items()}
        self.assertEqual(shape(self.path), shape(new.path))


class CopiesTests(Upgrade):
    def test_every_copy_goes_after_a_week_also_those_of_upgrades_no_longer_here(self):
        # They hold health data.
        names = [f"coach.db.{n}" for n in ("before-circles", "before-people", "before-lab-reports", "before-turning-off",
                                           "before-ladder", "before-new-times", "before-first-up", "before-blood-pressure",
                                           "before-measuring", "before-devices", "before-phone-report", "before-silent-device", "before-reasons", "before-spoken", "before-setup", "before-evening", "before-time-zones", "before-numbered", "before-offline", "before-notifications-off", "before-admin-messages", "before-changed-meals", "before-full-screen", "before-glucose-notices", "at-import")]
        others = ["coach.db.at-cleanup", "other.db.before-people"]
        with Server(start=NOW, db=self.path) as s:
            self.run_sql("CREATE VIEW sample AS SELECT 1 AS note")  # as the single-user upgrade left it
            for name in names + others:
                (self.folder / name).write_bytes(b"a copy")
                os.utime(self.folder / name, (NOW.timestamp(), NOW.timestamp()))
            there = lambda: sorted(p.name for p in self.folder.iterdir() if p.name in names + others)
            s.clock.advance(days=6)
            s.coach.tick()
            self.assertEqual(there(), sorted(names + others))
            s.clock.advance(days=1)
            s.coach.tick()
            self.assertEqual(there(), others)
            self.assertEqual(self.stored("SELECT name FROM sqlite_master WHERE type = 'view'"), [])


class RefusedUpgradeTests(Upgrade):
    def refused(self):
        """What the server says as it refuses the database, having checked that it left it alone."""
        before, bytes_before = self.dump(), self.path.read_bytes()
        with self.assertRaises(UpgradeError) as refused:
            Server(start=NOW, db=self.path).__enter__()
        self.assertEqual((self.dump(), self.path.read_bytes()), (before, bytes_before))
        self.assertEqual([p.name for p in self.folder.iterdir() if ".before-" in p.name or ".copying" in p.name], [])
        return str(refused.exception)

    def test_the_single_user_servers_is_not_taken_for_a_new_one(self):
        # Version 0, like a new file, but it has tables.
        for table in ("sample (key TEXT PRIMARY KEY, value REAL)", "calendar_feed (name TEXT)", "anything (id INTEGER)"):
            with self.subTest(table):
                self.path.unlink(missing_ok=True)
                self.run_sql(f"PRAGMA journal_mode=WAL; CREATE TABLE {table};")
                self.assertIn("version 0", self.refused())

    def test_one_from_before_the_oldest_step_is_refused(self):
        turning_off_database(self.path)
        for version in (1, 22, 23):
            with self.subTest(version):
                self.run_sql(f"PRAGMA user_version = {version}")
                said = self.refused()
                self.assertIn(f"version {version}", said)
                self.assertIn(str(upgrade.OLDEST), said)

    def test_one_from_a_newer_server_is_left_alone(self):
        turning_off_database(self.path)
        self.run_sql("PRAGMA user_version = 99")
        self.assertIn("newer server", self.refused())

    def test_an_empty_file_is_a_new_database(self):
        self.path.touch()
        with Server(start=NOW, db=self.path):
            self.assertEqual(self.stored("PRAGMA user_version"), [(schema.VERSION,)])

    def test_the_tests_start_from_every_version_there_is_a_step_from(self):
        versions = []
        for make in OLDER.values():
            self.path.unlink(missing_ok=True)
            make(self.path)
            versions += [v for (v,) in self.stored("PRAGMA user_version")]
        self.assertEqual(versions, list(range(upgrade.OLDEST, schema.UPGRADED, 2)))


if __name__ == "__main__":
    unittest.main()
