"""Brings an older database up to `schema.VERSION`: the turning-off server's (#76) gets the reminder ladder (#133), the
ladder server's changing a medicine's times (#150), that one's when the owner is first up
(#137), that one's blood pressure (#155), that one's reminders to measure it (#157),
that one's what measured each record (#163), that one's what phones report about themselves (#130), that one's the
reminder that a watch or band stopped sending (#166), that one's days with a reason (#138), that one's readings said aloud (#158), that one's
the guided setup (#132), that one's putting measuring off until the evening (#188), that one's caregivers who confirm their time
zone (#93), that one's numbered reports of a phone (#226), that one's alert that a phone is offline (#179), that one's
caregivers who are told that notifications are off (#267), that one's chores for the admin that are no to-dos any more (#219), that one's
moment of a meal's last change (#181), that one's choice of the medicine alarm's full screen (#111), and that one's caregivers who can be told about
glucose (#327). One older than `OLDEST` is refused: a step goes once the live database
has passed it and the most recent backup is newer too (#146).

The database is copied first, beside itself. Then everything happens in one transaction, and the new tables check every
row as it moves: a row that breaks their rules stops the upgrade, the old database stays as it was, and the server
doesn't start, so a deploy puts the old code back on the old file (`server/deploy/coach-deploy`). If the new server fails
only after the upgrade, that script puts the copy back too. Until it does, the old code can't run on the upgraded file:
it refuses a newer version."""
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from coach import consent, schema
from coach.app_release import MOVED_KEYS
from coach.schema import NEW_BLOOD_PRESSURE, utc_text

# How long a copy is kept. It still holds what was deleted since.
COPY_KEPT = timedelta(days=7)

# What the to-do about blood pressure says.
BLOOD_PRESSURE_IS_THERE = "The coach can show your blood pressure next to a target. To use it, turn on Blood pressure under Features."

# The oldest version there are steps from.
OLDEST = 24


class UpgradeError(Exception):
    """The database can't be upgraded; it is as it was. The message names tables and rules, never what is stored."""


def bring_up_to_date(db: sqlite3.Connection, path: Path, now: datetime) -> None:
    if sqlite3.sqlite_version_info < (3, 37):
        raise UpgradeError(f"SQLite 3.37 or later is needed for strict tables; this is {sqlite3.sqlite_version}")
    if _version(db) < schema.UPGRADED:
        copy = None
        # Nobody else can write from here on, so the copy and the upgrade see the same rows.
        db.execute("BEGIN IMMEDIATE")
        try:
            # Read again: another process (pair-code) may have done it while this one waited.
            version = _version(db)
            # The single-user server's (before #68) is version 0 too, but not empty.
            if version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                schema.create(db)
                schema.add_circle(db, now, is_admin=True)
                db.execute(f"PRAGMA user_version = {schema.VERSION}")
            elif version < OLDEST:
                raise UpgradeError(f"the database is version {version}; this server can upgrade one from version {OLDEST} on")
            elif version < schema.UPGRADED:
                steps, copy = _due(version, path)
                copy_database(path, copy, now)
                try:
                    for step in steps:
                        step(db, now)
                except sqlite3.Error as e:
                    raise UpgradeError(f"the new tables can't be made or filled: {e}") from e
                db.execute(f"PRAGMA user_version = {schema.UPGRADED}")
            db.commit()
        except BaseException:
            db.rollback()
            if copy:
                copy.unlink(missing_ok=True)
                forget_unfinished(path)
            raise
    if _version(db) == schema.UPGRADED:
        try:
            _rebuild(db)
        except sqlite3.OperationalError as e:
            # Locked, or no room: serve anyway, and try again at the next start.
            print(f"old rows not fully wiped from the database file yet: {e}", flush=True)
    if _version(db) > schema.VERSION:
        raise UpgradeError(f"the database is version {_version(db)}, from a newer server; this one knows {schema.VERSION}")


def _due(version: int, path: Path) -> tuple[list, Path]:
    """The steps from an older version to this one, and the copy to make first, named after the first of them."""
    steps = [(step, name) for before, step, name in ((25, _to_ladder, "ladder"), (27, _to_new_times, "new-times"),
                                                          (29, _to_first_up, "first-up"), (31, _to_blood_pressure, "blood-pressure"),
                                                          (33, _to_measuring, "measuring"),
                                                          (35, _to_devices, "devices"), (37, _to_phone_report, "phone-report"),
                                                          (39, _to_silent_device, "silent-device"), (41, _to_reasons, "reasons"), (43, _to_spoken, "spoken"),
                                                          (45, _to_setup, "setup"), (47, _to_evening, "evening"),
                                                          (49, _to_time_zones, "time-zones"), (51, _to_numbered, "numbered"),
                                                          (53, _to_offline, "offline"), (55, _to_notifications_off, "notifications-off"),
                                                          (57, _to_admin_messages, "admin-messages"),
                                                          (59, _to_changed_meals, "changed-meals"), (61, _to_full_screen, "full-screen"),
                                                          (63, _to_glucose_notices, "glucose-notices")) if version < before]
    return [step for step, _ in steps], path.with_name(f"{path.name}.before-{steps[0][1]}")


def before_import(path: Path) -> Path:
    """The copy from before the admin's circle was imported on 2026-12-28 (#118). Nothing makes these any more, but it holds
    health data and must go like the others."""
    return path.with_name(path.name + ".at-import")


def _unfinished(path: Path) -> Path:
    return path.with_name(path.name + ".copying")


def forget_unfinished(path: Path) -> None:
    """Deletes what `copy_database` left when it was stopped half way."""
    _unfinished(path).unlink(missing_ok=True)


def copies(path: Path) -> list[Path]:
    """Every copy there is beside the database, also from upgrades this server no longer has the steps for."""
    return sorted(p for p in path.parent.iterdir() if p.name.startswith(path.name + ".before-") or p == before_import(path))


def forget_copies(db: sqlite3.Connection, path: Path, now: datetime) -> None:
    """Deletes each copy once it is COPY_KEPT old."""
    for copy in copies(path):
        if copy.stat().st_mtime <= (now - COPY_KEPT).timestamp():
            if copy.name.endswith(".before-circles"):
                # That upgrade left a view that kept the single-user server from starting on the new file.
                db.execute("DROP VIEW IF EXISTS sample")
            copy.unlink()


def empty_log(db: sqlite3.Connection) -> None:
    """Moves the write-ahead log into the database file and truncates it. OperationalError if another process is
    reading."""
    usual = db.execute("PRAGMA busy_timeout").fetchone()[0]
    db.execute("PRAGMA busy_timeout=1000")
    try:
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise sqlite3.OperationalError("another process is reading the database")
    finally:
        db.execute(f"PRAGMA busy_timeout={usual}")


def _rebuild(db: sqlite3.Connection) -> None:
    """Leaves nothing of the old rows in the file: SQLite keeps deleted ones readable in free space and in its log."""
    db.execute("VACUUM")
    empty_log(db)
    db.execute(f"PRAGMA user_version = {schema.VERSION}")


def _version(db) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def copy_database(path: Path, to: Path, now: datetime) -> None:
    """The database as it is, in one file that opens like the original. Not its free space. It gets its
    name only once it is complete: coach-deploy may put whatever has that name back over the database."""
    copy = _unfinished(path)
    copy.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as source:
        source.execute("VACUUM INTO ?", (str(copy),))
    # Readable by whoever could read the original, as it may have to take its place again.
    shutil.copymode(path, copy)
    os.utime(copy, (now.timestamp(), now.timestamp()))
    os.replace(copy, to)


def _to_ladder(db, now: datetime) -> None:
    """The turning-off server's database (#76), whose reminders were all alike. Call inside a transaction."""
    for table, column in (("phone", "doses_synced_at TEXT"), ("medicine", "quiet_sound INTEGER CHECK (quiet_sound IN (0, 1))"),
                          ("dose", "step INTEGER CHECK (step BETWEEN 1 AND 4)"), ("dose", "overdue_at TEXT"), ("dose", "missed_at TEXT")):
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    schema.create(db, ("medicine_reminders", "spoken_sentence"))
    # They have made a sound at any hour so far.
    db.execute("UPDATE medicine SET quiet_sound = 1 WHERE confirmed_at IS NOT NULL")
    # Missed was half an hour after the third reminder; one that didn't get so far wasn't, and isn't now.
    for circle, medicine, local, n, at in db.execute("SELECT circle_id, medicine_id, due_local, reminders, reminded_at FROM dose"
                                                     " WHERE answer IS NULL AND reminded_at IS NOT NULL").fetchall():
        ends = datetime.fromisoformat(at) + timedelta(minutes=30)
        if n >= 3 and ends <= now:
            db.execute("UPDATE dose SET missed_at = ? WHERE circle_id = ? AND medicine_id = ? AND due_local = ?",
                       (utc_text(ends), circle, medicine, local))
        elif ends <= now - timedelta(hours=2):
            db.execute("UPDATE dose SET reminded_at = NULL WHERE circle_id = ? AND medicine_id = ? AND due_local = ?", (circle, medicine, local))


def _to_new_times(db, now: datetime) -> None:
    """The ladder server's database (#133), where a checked medicine's times stayed as they were. Call inside a transaction."""
    db.execute("ALTER TABLE dose_time ADD COLUMN starts_on TEXT")
    db.execute("ALTER TABLE dose_time ADD COLUMN ends_on TEXT")


def _to_first_up(db, now: datetime) -> None:
    """The database from before first up and "not up yet" (#137). When they were first up on the days before is worked out later, from
    the steps and sleep there are (`FirstUp.look`). Call inside a transaction."""
    schema.create(db, ("first_up",))
    for table, column in (("circle", "morning_unlock_at TEXT"),
                          ("circle", "not_up_after INTEGER NOT NULL DEFAULT 2 CHECK (not_up_after BETWEEN 0 AND 12)"),
                          ("membership", "not_up INTEGER NOT NULL DEFAULT 1 CHECK (not_up IN (0, 1))"),
                          ("alert", "kind TEXT NOT NULL DEFAULT 'missed_dose' CHECK (kind IN ('missed_dose', 'not_up'))"),
                          ("alert", "about_day TEXT")):
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    db.execute("DROP INDEX one_open_alert")
    db.execute(next(index for table, index in schema.INDEXES if table == "alert"))


def _to_blood_pressure(db, now: datetime) -> None:
    """The first-up server's database (#137). Call inside a transaction."""
    schema.create(db, ("typed_blood_pressure", "blood_pressure_target"))
    for column in ("high_pressure INTEGER NOT NULL DEFAULT 1 CHECK (high_pressure IN (0, 1))",
                   "high_pressure_wakes INTEGER NOT NULL DEFAULT 1 CHECK (high_pressure_wakes IN (0, 1))",
                   "alerts_asked INTEGER NOT NULL DEFAULT 0 CHECK (alerts_asked IN (0, 1))"):
        db.execute(f"ALTER TABLE membership ADD COLUMN {column}")
    # Whoever is there already isn't starting: they find it in their preferences.
    db.execute("UPDATE membership SET alerts_asked = 1")
    # A new kind of alert takes a new table: SQLite can't change a column's rule. Doses point to it, so they are checked at the end.
    columns = "circle_id, id, opened_at, everyone_at, checking_by, checking_since, ended_at, kind, about_day"
    alerts = db.execute(f"SELECT {columns} FROM alert").fetchall()
    db.execute("PRAGMA defer_foreign_keys=ON")
    db.execute("DROP TABLE alert")
    schema.create(db, ("alert",))
    db.executemany(f"INSERT INTO alert ({columns}) VALUES ({', '.join('?' * 9)})", alerts)
    # A circle that has chosen its features isn't sent through all of that again: the new one is off, and its owner told once.
    chosen = "SELECT DISTINCT circle_id FROM circle_module"
    db.execute(f"INSERT OR IGNORE INTO to_do (circle_id, id, title, body, due_utc) SELECT circle_id, ?, ?, ?, ? FROM ({chosen})"
               " WHERE circle_id IN (SELECT circle_id FROM consent WHERE asked_about = ? AND agreed = 1 AND withdrawn_at IS NULL)",
               (NEW_BLOOD_PRESSURE, "New: blood pressure", BLOOD_PRESSURE_IS_THERE, utc_text(now), consent.CLOUD_AND_CIRCLE))
    db.execute(f"INSERT INTO circle_module (circle_id, module, is_on) SELECT circle_id, 'blood_pressure', 0 FROM ({chosen})")


def _to_measuring(db, now: datetime) -> None:
    """The database from before reminders to measure blood pressure (#157), which are off until someone turns them on. Call inside a
    transaction."""
    schema.create(db, ("measure_reminder", "measure_skipped", "watch_set_up"))


def _to_devices(db, now: datetime) -> None:
    """The database from before records said what measured them (#163): that is unknown for those there are. Its to-do
    about blood pressure spoke of a watch to everyone. Call inside a transaction."""
    db.execute("ALTER TABLE health_record ADD COLUMN device_type TEXT NOT NULL DEFAULT 'unknown'"
               " CHECK (device_type IN ('watch', 'band', 'phone', 'scale', 'unknown'))")
    db.execute("UPDATE to_do SET body = ? WHERE id = ? AND done_utc IS NULL", (BLOOD_PRESSURE_IS_THERE, NEW_BLOOD_PRESSURE))


def _to_phone_report(db, now: datetime) -> None:
    """The database from before phones reported their settings (#130). Call inside a transaction."""
    schema.create(db, ("phone_report",))


def _to_silent_device(db, now: datetime) -> None:
    """The database from before the reminder that a watch or band stopped sending (#166). Call inside a transaction."""
    schema.create(db, ("device_reminder",))
    db.execute("ALTER TABLE circle ADD COLUMN phone_back_at TEXT")


def _to_reasons(db, now: datetime) -> None:
    """The database from before a day could have a reason (#138). Call inside a transaction."""
    schema.create(db, ("explained_day",))


def _to_spoken(db, now: datetime) -> None:
    """The database from before a blood pressure reading could be said aloud (#158): those there are were typed. Call inside a transaction."""
    schema.create(db, ("speech_cost",))
    # From before blood pressure, `_to_blood_pressure` has just made the table as it is now.
    if "is_spoken" not in {name for _, name, *_ in db.execute("PRAGMA table_info(typed_blood_pressure)")}:
        db.execute("ALTER TABLE typed_blood_pressure ADD COLUMN is_spoken INTEGER NOT NULL DEFAULT 0 CHECK (is_spoken IN (0, 1))")


def _to_setup(db, now: datetime) -> None:
    """The database from before the guided setup (#132). Call inside a transaction."""
    schema.create(db, ("app_link",))
    # `_to_phone_report` has just made the table as it is now, in a database from before that.
    if "setup_steps" not in {name for _, name, *_ in db.execute("PRAGMA table_info(phone_report)")}:
        db.execute("ALTER TABLE phone_report ADD COLUMN setup_steps TEXT")


def _to_evening(db, now: datetime) -> None:
    """The database from before measuring could be put off until the evening (#188): what was put off by then was until another day. Call
    inside a transaction."""
    # From before those reminders, `_to_measuring` has just made the table as it is now.
    if "until_evening" not in {name for _, name, *_ in db.execute("PRAGMA table_info(measure_skipped)")}:
        db.execute("ALTER TABLE measure_skipped ADD COLUMN until_evening INTEGER NOT NULL DEFAULT 0 CHECK (until_evening IN (0, 1))")


def _to_time_zones(db, now: datetime) -> None:
    """The database from before caregivers confirmed their time zone (#93): what there is was a guess, so everyone is asked. Call inside a
    transaction."""
    for column in ("time_zone_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (time_zone_confirmed IN (0, 1))", "time_zone_declined TEXT",
                   "show_time INTEGER NOT NULL DEFAULT 1 CHECK (show_time IN (0, 1))"):
        db.execute(f"ALTER TABLE person ADD COLUMN {column}")


def _to_numbered(db, now: datetime) -> None:
    """The database from before a phone's reports were numbered (#226): any number replaces one there is. Call inside a transaction."""
    # From before phones reported their settings, `_to_phone_report` has just made the table as it is now.
    if "number" not in {name for _, name, *_ in db.execute("PRAGMA table_info(phone_report)")}:
        db.execute("ALTER TABLE phone_report ADD COLUMN number INTEGER NOT NULL DEFAULT 0 CHECK (number >= 0)")


def _to_offline(db, now: datetime) -> None:
    """The database from before caregivers were told that the owner's phone is offline (#179): everyone is, until they say otherwise. Call
    inside a transaction."""
    for column in ("phone_offline INTEGER NOT NULL DEFAULT 1 CHECK (phone_offline IN (0, 1))",
                   "phone_back INTEGER NOT NULL DEFAULT 1 CHECK (phone_back IN (0, 1))"):
        db.execute(f"ALTER TABLE membership ADD COLUMN {column}")
    # From before blood pressure, `_to_blood_pressure` has just made the table as it is now.
    if "back_at" in {name for _, name, *_ in db.execute("PRAGMA table_info(alert)")}:
        return
    # A new kind of alert takes a new table, as there.
    columns = "circle_id, id, opened_at, everyone_at, checking_by, checking_since, ended_at, kind, about_day, about_at"
    alerts = db.execute(f"SELECT {columns} FROM alert").fetchall()
    db.execute("PRAGMA defer_foreign_keys=ON")
    db.execute("DROP TABLE alert")
    schema.create(db, ("alert",))
    db.executemany(f"INSERT INTO alert ({columns}) VALUES ({', '.join('?' * 10)})", alerts)


def _to_notifications_off(db, now: datetime) -> None:
    """The database from before caregivers were told that notifications are off on the owner's phone (#267): nobody has said OK to that yet.
    Call inside a transaction."""
    schema.create(db, ("notifications_off_dismissed",))


def _to_admin_messages(db, now: datetime) -> None:
    """The database from before chores for running the server went through ntfy alone (#219): the admin isn't told again what they know, and
    nobody has those to-dos any more. Call inside a transaction."""
    schema.create(db, ("admin_message",))
    db.execute("INSERT INTO admin_message (chore, sent_at) SELECT id, MIN(due_utc) FROM to_do WHERE id LIKE 'running-costs-%' GROUP BY id")
    # One still open is sent once more, to the admin's own topic. It was only ever about the key since #111.
    db.execute("INSERT INTO admin_message (chore, sent_at) SELECT ?, MIN(done_utc) FROM to_do"
               " WHERE id = 'back-up-signing-key' AND done_utc IS NOT NULL GROUP BY id", (f"signing-key-{MOVED_KEYS[1]}",))
    for chore in ("running-costs-%", "back-up-signing-key", "back-up-app-key", "missed-meal-review"):
        db.execute("DELETE FROM to_do WHERE id LIKE ? AND done_utc IS NULL", (chore,))
        # Nor does a phone that was offline still get the message about one.
        db.execute("DELETE FROM notification WHERE key LIKE ? AND delivered_utc IS NULL", (f"reminder:{chore}",))


def _to_changed_meals(db, now: datetime) -> None:
    """The database from before a meal kept when it was last changed (#181): for those there are that is unknown, so any change counts. Call
    inside a transaction."""
    for column in ("changed_at", "estimate_id"):
        db.execute(f"ALTER TABLE meal ADD COLUMN {column} TEXT CHECK ({column} IS NULL OR deleted_at IS NULL)")


def _to_full_screen(db, now: datetime) -> None:
    """The database from before the medicine alarm's full screen was a choice (#111): it is on. Call inside a transaction."""
    # From before the ladder, `_to_ladder` has just made the table as it is now.
    if "full_screen" not in {name for _, name, *_ in db.execute("PRAGMA table_info(medicine_reminders)")}:
        db.execute("ALTER TABLE medicine_reminders ADD COLUMN full_screen INTEGER NOT NULL DEFAULT 1 CHECK (full_screen IN (0, 1))")


def _to_glucose_notices(db, now: datetime) -> None:
    """The database from before caregivers could be told about glucose (#327): nobody is until they say so. Call inside a transaction."""
    db.execute("ALTER TABLE membership ADD COLUMN glucose INTEGER NOT NULL DEFAULT 0 CHECK (glucose IN (0, 1))")
