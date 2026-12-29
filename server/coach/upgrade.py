"""Brings an older database up to `schema.VERSION`: the single-user server's (before #68) becomes a circle of one, the
first circles server's gets people with roles and phones (#69), the people server's web sign-in (#70), the web sign-in
server's consent (#71), the consent server's the record of settings changes (#108), the settings-change server's
conditions (#72), the conditions server's Simple and Full Home (#73), the Simple Home server's invitations (#74), the
invitations server's medicines (#56), the medicines server's text or voice (#77), the preferences server's lab reports (#60),
the lab-reports server's turning off coach (#76), the turning-off server's reminder ladder (#133), and the ladder
server's changing a medicine's times (#150).

The database is copied first, beside itself. Then everything happens in one transaction, and the new tables check every
row as it moves: a row that breaks their rules stops the upgrade, the old database stays as it was, and the server
doesn't start, so a deploy puts the old code back on the old file (`server/deploy/coach-deploy`). If the new server fails
only after the upgrade, that script puts the copy back too. Until it does, the old code can't run on the upgraded file:
TRAP stops the single-user server, and a circles server refuses a newer version."""
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from coach import consent, schema
from coach.schema import utc_text
from coach.suggest import GLUCOSE_SENSOR

# How long a copy is kept. The single-user one still holds what the upgrade wiped (deleted meals' food, phone unlocks).
COPY_KEPT = timedelta(days=7)

# The old server, started on an upgraded database, would find none of its tables, make empty ones and take uploads into
# them, looking healthy. It can't index a view, so with this one there it fails to start instead. Goes with the copy.
TRAP = "CREATE VIEW sample AS SELECT 'upgraded to circles: put coach.db.before-circles back first' AS note"

# The single-user server's tables. Those that keep their name are moved aside as old_<name> while theirs is remade.
OLD_TABLES = ("pairing_code", "app_token", "sample", "phone_state", "profile", "budget_setting", "meal_window",
              "sleep_setting", "meal", "estimate_call", "notification", "weight", "phone_unlock", "walk_time",
              "rise_declined", "reminder", "recalibration", "bug_report", "quiet")
# The calendar connection's (removed in #78), in databases that haven't run since.
CALENDAR_TABLES = ("calendar_feed", "calendar_block", "calendar_poll")
# Columns the single-user server gained over time, which a database it hasn't opened lately may lack.
LATER_COLUMNS = (("sample", "detail TEXT"), ("meal", "deleted_at TEXT"), ("meal", "notes TEXT"),
                 ("meal", "not_eaten TEXT"), ("sleep_setting", "wind_down_check TEXT"),
                 ("pairing_code", "read_only INTEGER NOT NULL DEFAULT 0"),
                 ("app_token", "read_only INTEGER NOT NULL DEFAULT 0"))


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
            if version == 0 and not _tables(db) & {*OLD_TABLES, *CALENDAR_TABLES}:
                schema.create(db)
                schema.add_circle(db, now, is_admin=True)
                db.execute(f"PRAGMA user_version = {schema.VERSION}")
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
    if version == 0:
        return [_to_circles], before_circles(path)
    steps = [(step, copy) for before, step, copy in (
        (3, _to_people, before_people), (5, _to_sign_in, before_sign_in), (7, _to_consent, before_consent),
        (9, _to_settings_change, before_settings_change), (11, _to_conditions, before_conditions),
        (13, _to_simple_home, before_simple_home), (15, _to_invitations, before_invitations),
        (17, _to_medicines, before_medicines), (19, _to_preferences, before_preferences),
        (21, _to_lab_reports, before_lab_reports), (23, _to_turning_off, before_turning_off),
        (25, _to_ladder, before_ladder), (27, _to_new_times, before_new_times)) if version < before]
    return [step for step, _ in steps], steps[0][1](path)


def before_circles(path: Path) -> Path:
    """The copy of the single-user server's database."""
    return path.with_name(path.name + ".before-circles")


def before_people(path: Path) -> Path:
    """The copy of the first circles server's database."""
    return path.with_name(path.name + ".before-people")


def before_sign_in(path: Path) -> Path:
    """The copy of the people server's database."""
    return path.with_name(path.name + ".before-sign-in")


def before_consent(path: Path) -> Path:
    """The copy of the web sign-in server's database."""
    return path.with_name(path.name + ".before-consent")


def before_settings_change(path: Path) -> Path:
    """The copy of the consent server's database."""
    return path.with_name(path.name + ".before-settings-change")


def before_conditions(path: Path) -> Path:
    """The copy of the settings-change server's database."""
    return path.with_name(path.name + ".before-conditions")


def before_simple_home(path: Path) -> Path:
    """The copy of the conditions server's database."""
    return path.with_name(path.name + ".before-simple-home")


def before_invitations(path: Path) -> Path:
    """The copy of the Simple Home server's database."""
    return path.with_name(path.name + ".before-invitations")


def before_medicines(path: Path) -> Path:
    """The copy of the invitations server's database."""
    return path.with_name(path.name + ".before-medicines")


def before_preferences(path: Path) -> Path:
    """The copy of the medicines server's database."""
    return path.with_name(path.name + ".before-preferences")


def before_lab_reports(path: Path) -> Path:
    """The copy of the preferences server's database."""
    return path.with_name(path.name + ".before-lab-reports")


def before_import(path: Path) -> Path:
    """The copy from before a circle was imported (`coach/import_circle.py`). Not called `.before-*` like the others:
    coach-deploy puts those back when a commit doesn't come up, which would undo an import made meanwhile."""
    return path.with_name(path.name + ".at-import")


def before_turning_off(path: Path) -> Path:
    """The copy of the lab-reports server's database."""
    return path.with_name(path.name + ".before-turning-off")


def before_ladder(path: Path) -> Path:
    """The copy of the turning-off server's database."""
    return path.with_name(path.name + ".before-ladder")


def before_new_times(path: Path) -> Path:
    """The copy of the ladder server's database."""
    return path.with_name(path.name + ".before-new-times")


def _unfinished(path: Path) -> Path:
    return path.with_name(path.name + ".copying")


def forget_unfinished(path: Path) -> None:
    """Deletes what `copy_database` left when it was stopped half way."""
    _unfinished(path).unlink(missing_ok=True)


def copies(path: Path) -> tuple[Path, ...]:
    """Every copy there can be beside the database."""
    return (before_circles(path), before_people(path), before_sign_in(path), before_consent(path), before_settings_change(path),
            before_conditions(path), before_simple_home(path), before_invitations(path), before_medicines(path),
            before_preferences(path), before_lab_reports(path), before_turning_off(path), before_ladder(path),
            before_new_times(path), before_import(path))


def forget_copies(db: sqlite3.Connection, path: Path, now: datetime) -> None:
    """Deletes each copy once it is COPY_KEPT old, and with the single-user one that server's TRAP."""
    for copy in copies(path):
        if copy.exists() and copy.stat().st_mtime <= (now - COPY_KEPT).timestamp():
            if copy == before_circles(path):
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


def _tables(db) -> set[str]:
    return {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def copy_database(path: Path, to: Path, now: datetime) -> None:
    """The database as it is, in one file that opens like the original. Not its free space, and without any calendar
    data, which has to be gone everywhere. It gets its name only once it is complete: coach-deploy may put whatever has
    that name back over the database."""
    copy = _unfinished(path)
    copy.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as source:
        source.execute("VACUUM INTO ?", (str(copy),))
    # Readable by whoever could read the original (nas-report), as it may have to take its place again.
    shutil.copymode(path, copy)
    with closing(sqlite3.connect(copy)) as db:
        if _tables(db) & set(CALENDAR_TABLES):
            _forget_calendars(db)
            db.commit()
            db.execute("VACUUM")
    os.utime(copy, (now.timestamp(), now.timestamp()))
    os.replace(copy, to)


def _forget_calendars(db) -> None:
    """The links, the busy times, and the walk messages that said when the user was free."""
    there = _tables(db)
    for table in there & set(CALENDAR_TABLES):
        db.execute(f"DROP TABLE {table}")
    if "phone_state" in there:
        db.execute("DELETE FROM phone_state WHERE name = 'calendars_asked'")
    for table in there & {"notification", "quiet"}:
        db.execute(f"UPDATE {table} SET body = 'A 10-15 minute walk now helps your body use that meal.' WHERE kind = 'walk'")


def _to_circles(db, now: datetime) -> None:
    """Moves the single-user tables' rows into the new ones, as the first circle's. Call inside a transaction."""
    if _tables(db) & set(CALENDAR_TABLES):
        _forget_calendars(db)
    old = _tables(db) & set(OLD_TABLES)
    for (index,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL").fetchall():
        db.execute(f"DROP INDEX {index}")
    for table in old:
        db.execute(f"ALTER TABLE {table} RENAME TO old_{table}")
    for table, column in LATER_COLUMNS:
        if table in old and column.split()[0] not in {r[1] for r in db.execute(f"PRAGMA table_info(old_{table})")}:
            db.execute(f"ALTER TABLE old_{table} ADD COLUMN {column}")
    schema.create(db)

    state = dict(db.execute("SELECT name, value FROM old_phone_state")) if "phone_state" in old else {}
    zone = ZoneInfo(state.get("phone_zone", "UTC"))
    circle, owner = schema.add_circle(db, now, zone.key, is_admin=True)
    schema.switch_all_on(db, circle)
    schema.keep_full_home(db)
    db.execute("UPDATE circle SET last_upload_at = ?, meal_times_chosen = ?, walk_times_chosen = ? WHERE id = ?",
               (state.get("last_upload"), "meal_windows_set" in state, "walk_times_set" in state, circle))

    def move(source: str, target: str, columns: dict[str, str], where: str = "1") -> None:
        """`columns`: the new column -> what it is in the old row (SQL)."""
        if source not in old:
            return
        try:
            db.execute(f"INSERT INTO {target} ({', '.join(columns)})"
                       f" SELECT {', '.join(columns.values())} FROM old_{source} WHERE {where} ORDER BY rowid")
        except sqlite3.IntegrityError as e:
            raise UpgradeError(f"a row in {source} breaks the new tables' rules: {e}") from e

    same = lambda *names, **others: {**{n: n for n in names}, **others}
    mine, owners = {"circle_id": str(circle)}, {"person_id": str(owner)}
    move("pairing_code", "one_time_code", same("code_hash", "read_only", **owners, **PAIRING))
    move("app_token", "phone", same("token_hash", "read_only", **owners, **_paired("old_app_token", now)))
    move("bug_report", "bug_report", same("id", "title", "body", "created_utc", "issue_number", "issue_url", "error", **owners))
    if "sample" in old and db.execute("SELECT 1 FROM old_sample WHERE record_id <> key").fetchone():
        raise UpgradeError("a row in sample has a record id that isn't its key")
    move("sample", "health_record", same("key", "type", "source", "start_utc", "end_utc", "start_offset", "end_offset",
                                         "value", "received_at", "detail", **mine))
    move("budget_setting", "calorie_budget", same("deficit", "floor", "activity_factor", **mine))
    move("meal_window", "meal_window", same("name", "start", "end", **mine))
    move("sleep_setting", "sleep_schedule", same("bedtime", "wake", "wind_down_check", **mine))
    move("walk_time", "walk_time", same("time", **mine))
    # A meal deleted before now loses its food too.
    kept = lambda column: f"CASE WHEN deleted_at IS NULL THEN {column} END"
    move("meal", "meal", same("id", "deleted_at", **mine, **{c: kept(c) for c in (
        "eaten_utc", "eaten_offset", "caption", "items", "total_kcal", "created_at", "notes", "not_eaten")}))
    move("weight", "weight", same("id", "measured_utc", "measured_offset", "weight_kg", "created_at", **mine))
    move("rise_declined", "glucose_rise_dismissed", same("start_utc", "answered_at", **mine))
    move("reminder", "to_do", same("id", "title", "body", "due_utc", "done_utc", **mine))
    move("recalibration", "burn_correction", same("week", "correction", "detail", **mine))
    message = same("kind", "key", "title", "body", "screen", **mine, recipient_id=str(owner))
    move("notification", "notification", {**message, **same("id", "created_utc", "local_date", "expires_utc", "delivered_utc"),
                                          "status": "'sent'"})
    # What was kept back while the owner slept. Of a key both sent and kept back, the message sent is the one that counts.
    move("quiet", "notification", {**message, "created_utc": "at_utc",
                                   "status": "CASE held WHEN 1 THEN 'held' WHEN 0 THEN 'dropped' END"},
         "key NOT IN (SELECT key FROM notification WHERE key IS NOT NULL)")
    if "profile" in old:
        _move_profile(db, move, mine, circle, zone, now)
    if "phone_unlock" in old:
        _keep_first_unlock(db, circle, zone, now)
    for table in old:
        db.execute(f"DROP TABLE old_{table}")
    _agreed_by_use(db, now)
    _tell_of_medicines(db, now)
    db.execute(TRAP)


# A pairing code, as `one_time_code` columns (SQL).
PAIRING = {"purpose": "'pair'", "expires_at": "strftime('%Y-%m-%dT%H:%M:%fZ', expires_at)"}


def _paired(tokens: str, now: datetime) -> dict[str, str]:
    """When each of the `tokens` table's rows was paired, and which are revoked, as `phone` columns (SQL). A person keeps
    one phone, and before #69 nothing unpaired the others. Which of them is in use isn't recorded, so it is the first:
    the one real database with two has the phone's, and a later one the Mac got from a server that didn't know
    `--read-only` yet."""
    return {"paired_at": "strftime('%Y-%m-%dT%H:%M:%fZ', created_at)",
            "revoked_at": f"CASE WHEN read_only = 0 AND rowid <> (SELECT rowid FROM {tokens} WHERE read_only = 0"
                          f" ORDER BY created_at, rowid LIMIT 1) THEN '{utc_text(now)}' END"}


def _to_people(db, now: datetime) -> None:
    """The first circles server's database (#68), which had only owners and their tokens. Call inside a transaction."""
    db.execute("ALTER TABLE person ADD COLUMN account_name TEXT NOT NULL DEFAULT 'Owner'")
    db.execute("ALTER TABLE person ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1))")
    db.execute("ALTER TABLE circle ADD COLUMN owner_name TEXT NOT NULL DEFAULT 'Owner'")
    # Whoever set up the server owns its first circle.
    db.execute("UPDATE person SET is_admin = 1 WHERE id = (SELECT owner_id FROM circle ORDER BY id LIMIT 1)")
    schema.create(db, ("membership", "phone"))
    # Every token is the first owner's: that server had no way to make another circle.
    columns = {"person_id": "person_id", "token_hash": "token_hash", "read_only": "read_only", **_paired("app_token", now)}
    db.execute(f"INSERT INTO phone ({', '.join(columns)}) SELECT {', '.join(columns.values())} FROM app_token"
               " ORDER BY created_at, rowid")
    db.execute("DROP TABLE app_token")


def _to_sign_in(db, now: datetime) -> None:
    """The people server's database (#69), which had pairing codes but no web sign-in. Call inside a transaction."""
    db.execute("ALTER TABLE person ADD COLUMN totp_secret TEXT")
    db.execute("ALTER TABLE bug_report ADD COLUMN done_at TEXT")
    schema.create(db, ("one_time_code", "web_session", "sign_in_request", "circle_module"))
    columns = {"code_hash": "code_hash", "person_id": "person_id", "read_only": "read_only", **PAIRING}
    db.execute(f"INSERT INTO one_time_code ({', '.join(columns)}) SELECT {', '.join(columns.values())} FROM pairing_code")
    db.execute("DROP TABLE pairing_code")
    for (circle,) in db.execute("SELECT id FROM circle").fetchall():
        schema.switch_all_on(db, circle)
    # Asked on the admin's phone, if there is one to ask on; done once they have (`Store.set_totp_secret`).
    db.execute("INSERT INTO to_do (circle_id, id, title, body, due_utc)"
               " SELECT circle.id, ?, 'Set up the admin page', ?, ? FROM circle JOIN person ON person.id = owner_id"
               " WHERE is_admin = 1 AND owner_id IN (SELECT person_id FROM phone WHERE read_only = 0 AND revoked_at IS NULL)",
               (schema.SET_UP_ADMIN,
                "On the Mac, run server/nas.sh set-sign-in-ntfy, so your phone hears when someone asks for"
                " a sign-in link. Then run server/nas.sh admin-link and open the link on your phone: it adds the admin page to"
                " your authenticator app.", utc_text(now)))


def _to_consent(db, now: datetime) -> None:
    """The web sign-in server's database (#70), which asked its owners nothing. Call inside a transaction."""
    schema.create(db, ("consent",))
    _agreed_by_use(db, now)


def _to_settings_change(db, now: datetime) -> None:
    """The consent server's database (#71), which kept no record of settings changes. Call inside a transaction."""
    schema.create(db, ("settings_change",))


def _to_conditions(db, now: datetime) -> None:
    """The settings-change server's database (#108), whose modules nothing suggested. Call inside a transaction."""
    schema.create(db, ("circle_condition",))
    # There already if `_to_sign_in` just made the table.
    if "suggested_by" not in {column[1] for column in db.execute("PRAGMA table_info(circle_module)")}:
        db.execute("ALTER TABLE circle_module ADD COLUMN suggested_by TEXT")
    # Whoever switched Glucose off isn't asked about their sensor again.
    db.execute("UPDATE circle_module SET suggested_by = ? WHERE module = 'glucose' AND is_on = 0", (GLUCOSE_SENSOR,))


def _to_simple_home(db, now: datetime) -> None:
    """The conditions server's database (#72), whose app had one Home. Call inside a transaction."""
    db.execute("ALTER TABLE person ADD COLUMN home TEXT NOT NULL DEFAULT 'simple' CHECK (home IN ('simple', 'full'))")
    schema.keep_full_home(db)


def _to_invitations(db, now: datetime) -> None:
    """The Simple Home server's database (#73), where only the admin could add someone. Call inside a transaction."""
    schema.create(db, ("invitation",))


def _to_medicines(db, now: datetime) -> None:
    """The invitations server's database (#74), which had no medicines. Call inside a transaction."""
    there = lambda table: {column[1] for column in db.execute(f"PRAGMA table_info({table})")}
    for column in ("quiet_start TEXT", "quiet_end TEXT", "digest_cadence TEXT NOT NULL DEFAULT 'daily'"
                   " CHECK (digest_cadence IN ('daily', 'few_days', 'weekly'))"):
        db.execute(f"ALTER TABLE person ADD COLUMN {column}")
    # As it is now already if `_to_people` just made the table.
    if "is_nearby" in there("membership"):
        db.execute("ALTER TABLE membership DROP COLUMN is_nearby")
        db.execute("ALTER TABLE membership ADD COLUMN wake_me INTEGER NOT NULL DEFAULT 0 CHECK (wake_me IN (0, 1))")
        db.execute("ALTER TABLE membership ADD COLUMN digest_at TEXT")
    schema.create(db, ("medicine", "alert", "dose_time", "dose", "push_subscription"))
    _tell_of_medicines(db, now)


def _to_preferences(db, now: datetime) -> None:
    """The medicines server's database (#56), where nobody could choose text or voice. Call inside a transaction."""
    db.execute("ALTER TABLE person ADD COLUMN delivery TEXT CHECK (delivery IN ('text', 'text_and_voice'))")


def _to_lab_reports(db, now: datetime) -> None:
    """The preferences server's database (#77), which kept no lab reports. Call inside a transaction."""
    schema.create(db, ("lab_report", "lab_picture"))


def _to_turning_off(db, now: datetime) -> None:
    """The lab-reports server's database (#60), where coach was always on. Call inside a transaction."""
    schema.create(db, ("time_off", "deleted_circle"))


def _to_ladder(db, now: datetime) -> None:
    """The turning-off server's database (#76), whose reminders were all alike. Call inside a transaction."""
    has = lambda table, column: column in {c[1] for c in db.execute(f"PRAGMA table_info({table})")}
    # As they are now already if an earlier step just made the table.
    if not has("phone", "doses_synced_at"):
        db.execute("ALTER TABLE phone ADD COLUMN doses_synced_at TEXT")
    if not has("medicine", "quiet_sound"):
        db.execute("ALTER TABLE medicine ADD COLUMN quiet_sound INTEGER CHECK (quiet_sound IN (0, 1))")
    if not has("dose", "missed_at"):
        for column in ("step INTEGER CHECK (step BETWEEN 1 AND 4)", "overdue_at TEXT", "missed_at TEXT"):
            db.execute(f"ALTER TABLE dose ADD COLUMN {column}")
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
    # As they are now already if `_to_medicines` just made the table.
    if "starts_on" not in {column[1] for column in db.execute("PRAGMA table_info(dose_time)")}:
        db.execute("ALTER TABLE dose_time ADD COLUMN starts_on TEXT")
        db.execute("ALTER TABLE dose_time ADD COLUMN ends_on TEXT")


def _tell_of_medicines(db, now: datetime) -> None:
    # A circle that has chosen its features isn't sent through all of that again: the new one is off, and its owner told once.
    chosen = "SELECT DISTINCT circle_id FROM circle_module"
    db.execute(f"INSERT OR IGNORE INTO to_do (circle_id, id, title, body, due_utc) SELECT circle_id, ?, ?, ?, ? FROM ({chosen})"
               " WHERE circle_id IN (SELECT circle_id FROM consent WHERE asked_about = ? AND agreed = 1 AND withdrawn_at IS NULL)",
               (NEW_MEDICATION, "New: medicine reminders", "The coach can remind you to take your medicines, and warn you before they"
                " run out. To use it, turn on Medicines under Features.", utc_text(now), consent.CLOUD_AND_CIRCLE))
    db.execute(f"INSERT INTO circle_module (circle_id, module, is_on) SELECT circle_id, 'medication', 0 FROM ({chosen})")


# The to-do that tells the owner of an older circle, once, that there are medicine reminders now.
NEW_MEDICATION = "new-medication"


def _agreed_by_use(db, now: datetime) -> None:
    """An owner whose phone sent health data before the app asked goes on as they were: stored, and with AI for photos and
    messages. Marked as not asked, so the record doesn't claim they read a text. Everyone else is asked before anything is
    stored, and speech, which is new, asks everyone."""
    for about in (consent.CLOUD_AND_CIRCLE, consent.AI_PHOTOS):
        db.execute("INSERT INTO consent (circle_id, asked_about, agreed, text_version, answered_at, who_was_present)"
                   " SELECT id, ?, 1, ?, ?, '' FROM circle WHERE last_upload_at IS NOT NULL",
                   (about, consent.BEFORE_ASKING, utc_text(now)))


def _move_profile(db, move, mine: dict, circle: int, zone: ZoneInfo, now: datetime) -> None:
    """The profile, with a birth year for its age (one that gives the same age now) and its weight in `weight`."""
    # Anything but a number goes over as it is, for the new table to refuse: SQLite would count it as age 0.
    year = now.astimezone(zone).year
    move("profile", "body_profile", {**mine, "sex": "sex", "height_cm": "height_cm",
                                     "birth_year": f"CASE typeof(age) WHEN 'integer' THEN {year} - age ELSE age END"})
    profile = db.execute("SELECT weight_kg, updated_at FROM old_profile").fetchone()
    if profile is None:
        return
    kg, at = profile
    newest = "SELECT weight_kg FROM weight ORDER BY measured_utc DESC, created_at DESC, rowid DESC LIMIT 1"
    if db.execute(newest).fetchone() != (kg,):
        # Typed into the profile, not logged: a weight measured when the profile was saved.
        offset = int(datetime.fromisoformat(at).astimezone(zone).utcoffset().total_seconds())
        try:
            db.execute("INSERT INTO weight (circle_id, id, measured_utc, measured_offset, weight_kg, created_at)"
                       " VALUES (?, 'from-profile', ?, ?, ?, ?)", (circle, at, offset, kg, at))
        except sqlite3.IntegrityError as e:
            raise UpgradeError(f"the weight in profile breaks the new tables' rules: {e}") from e
        if db.execute(newest).fetchone() != (kg,):
            raise UpgradeError("the weight in profile is older than the newest in weight, but differs from it")
    born = db.execute("SELECT birth_year FROM body_profile").fetchone()[0]
    db.execute("INSERT INTO to_do (circle_id, id, title, body, due_utc) VALUES (?, ?, ?, ?, ?)",
               (circle, CONFIRM_BIRTH_YEAR, "Check your birth year",
                f"The coach now keeps your birth year instead of your age. From the age you gave, it has {born}. If you were"
                " born in another year, change it on Home under \"Birth year, height and weight\". Then tap Done.",
                utc_text(now)))


# The to-do that asks the owner, once, whether the birth year worked out from their age is right.
CONFIRM_BIRTH_YEAR = "confirm-birth-year"


def _keep_first_unlock(db, circle: int, zone: ZoneInfo, now: datetime) -> None:
    """Of the logged unlocks only today's first after the set wake time, if there is one."""
    wake = db.execute("SELECT wake FROM sleep_schedule").fetchone()
    if wake is None:
        return
    start = datetime.combine(now.astimezone(zone).date(), datetime.strptime(wake[0], "%H:%M").time(), zone)
    db.execute("UPDATE circle SET first_unlock_at = (SELECT MIN(at_utc) FROM old_phone_unlock WHERE at_utc >= ? AND at_utc <= ?)"
               " WHERE id = ?", (utc_text(start.astimezone(timezone.utc)), utc_text(now), circle))
