"""Imports a circle from another coach server's database: the admin's own, from the NAS to the public server (#118).

It goes into the circle the admin already has here, under the ids of this server, in one transaction, after copying this
database beside itself. Whatever could go wrong is checked first; then nothing has changed. How people sign in doesn't move:
phones, browsers and the authenticator stay each server's own. The owner is asked for their consent again, because the
privacy notice names another place here.

Counts and names of tables are all this ever says: never what is in a row."""
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from coach import schema, upgrade
from coach.schema import utc_text
from coach.store import Store

# The tables that are imported, each after those its rows point to. `tests/test_import_circle.py` fails on a table in neither this
# nor NOT_COPIED.
COPIED = ("consent", "circle_module", "circle_condition", "settings_change", "health_record", "typed_blood_pressure",
          "blood_pressure_target", "measure_reminder", "measure_skipped", "watch_set_up", "device_reminder", "first_up", "explained_day", "body_profile", "calorie_budget",
          "meal_window", "sleep_schedule", "walk_time", "meal", "notification", "weight", "glucose_rise_dismissed", "to_do",
          "burn_correction", "medicine", "dose_time", "alert", "dose", "medicine_reminders", "spoken_sentence", "lab_report", "lab_picture", "time_off",
          "bug_report")
# `person` and `circle` have their row here already: PERSON and CIRCLE say what becomes of each column. An old server with
# anyone in `membership` is refused.
NOT_COPIED = ("person", "circle", "membership", "invitation", "one_time_code", "web_session", "sign_in_request", "phone",
              "phone_report", "push_subscription", "deleted_circle")
# A circle with any of these isn't empty, and nothing is imported into it.
HEALTH = ("health_record", "typed_blood_pressure", "meal", "weight", "body_profile", "circle_condition", "glucose_rise_dismissed", "burn_correction",
          "medicine", "alert", "lab_report")
# Settings, and first up: the ones here make way. Rows of the other tables are added to those here.
REPLACED = ("circle_module", "calorie_budget", "meal_window", "sleep_schedule", "walk_time", "medicine_reminders", "first_up",
            "blood_pressure_target", "measure_reminder", "measure_skipped", "watch_set_up", "device_reminder", "explained_day")
# Tables whose ids are this server's own, in one sequence for all circles.
OWN_IDS = ("notification", "consent", "settings_change")

# What becomes of each column: KEEP this server's, MOVE the old one's, FILL it in if this server has nothing there, or take
# the old NAME unless nobody had given one.
KEEP, MOVE, FILL, NAME = "keep", "move", "fill", "name"
PERSON = {"id": KEEP, "time_zone": MOVE, "account_name": NAME, "is_admin": KEEP, "totp_secret": KEEP, "home": MOVE,
          "quiet_start": FILL, "quiet_end": FILL, "digest_cadence": KEEP, "delivery": FILL}
CIRCLE = {"id": KEEP, "owner_id": KEEP, "created_at": MOVE, "last_upload_at": MOVE, "first_unlock_at": MOVE,
          "morning_unlock_at": MOVE, "not_up_after": MOVE,
          "meal_times_chosen": MOVE, "walk_times_chosen": MOVE, "owner_name": NAME, "phone_back_at": KEEP}


@dataclass(frozen=True)
class Ids:
    """The circle and its owner, by one server's ids."""
    circle: int
    owner: int

    def whose(self, table: str) -> int:
        """What `schema.SCOPE`'s column of a table holds for their rows."""
        return {"circle_id": self.circle, "person_id": self.owner}[schema.SCOPE[table]]


class ImportRefused(Exception):
    """Nothing was imported, and this database is as it was. The message never says what is in a row."""


def import_circle(store: Store, source: Path, now: datetime, dry_run: bool = False) -> dict[str, int]:
    """Copies the one circle in the database `source` into the admin's circle; answers how many rows each table gave.
    `dry_run`: checks and counts only. ImportRefused, with nothing changed, if it can't."""
    try:
        with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as old:
            # One read transaction: every check and copy sees the same rows.
            old.execute("BEGIN")
            there = _only_circle(old)
            counts = {table: old.execute(f"SELECT COUNT(*) FROM {table} WHERE {schema.SCOPE[table]} = ?",
                                         (there.whose(table),)).fetchone()[0] for table in COPIED}
            here = target(store)
            if dry_run:
                _refuse_unless_empty(store, here.circle)
                return counts
            _copy_in(store, old, there, here, now)
            return counts
    except (sqlite3.Error, OSError) as e:
        raise ImportRefused(f"one of the databases can't be read or written ({type(e).__name__})") from e


def _only_circle(old: sqlite3.Connection) -> Ids:
    """The old database's circle and its owner, once it is sure that everything in it is theirs."""
    version = old.execute("PRAGMA user_version").fetchone()[0]
    if version != schema.VERSION:
        raise ImportRefused(f"its schema version is {version}, this server's {schema.VERSION}: run the same commit on both")
    circles = old.execute("SELECT id, owner_id FROM circle").fetchall()
    if len(circles) != 1:
        raise ImportRefused(f"it has {len(circles)} circles, not one")
    if old.execute("SELECT 1 FROM membership").fetchone():
        raise ImportRefused("it has caregivers, or had")
    if old.execute("SELECT 1 FROM time_off WHERE on_at IS NULL").fetchone():
        raise ImportRefused("coach is turned off there: turn it back on first")
    [(circle, owner)] = circles
    for table in COPIED:
        for column, to in _links(old, table).items():
            mine = {"person": owner, "circle": circle}[to]
            if old.execute(f"SELECT 1 FROM {table} WHERE {column} <> ?", (mine,)).fetchone():
                raise ImportRefused(f"a row in {table} is about someone other than the owner")
    return Ids(circle, owner)


def target(store: Store) -> Ids:
    """The admin's own circle here."""
    owner = store.admin()
    circle = None if owner is None else store.own_circle(owner)
    if circle is None:
        raise ImportRefused("the admin has no circle on this server")
    return Ids(circle, owner)


def _refuse_unless_empty(store: Store, circle: int) -> None:
    # What is imported would be deleted with it.
    if store.off_since(circle):
        raise ImportRefused("coach is turned off on this server: turn it back on first")
    for table in HEALTH:
        if store.read(f"SELECT 1 FROM {table} WHERE circle_id = ? LIMIT 1", (circle,)):
            raise ImportRefused(f"the admin's circle on this server already has health data (in {table})")


def _links(db: sqlite3.Connection, table: str) -> dict[str, str]:
    """The columns that name a person or a circle, and which of the two."""
    return {row[3]: row[2] for row in db.execute(f"PRAGMA foreign_key_list({table})") if row[2] in ("person", "circle")}


def _copy_in(store: Store, old: sqlite3.Connection, there: Ids, here: Ids, now: datetime) -> None:
    copy, copying = upgrade.before_import(store.path), False
    try:
        with store.transaction() as db:
            # Nobody else can write from here on, so the check, the copy and the import see the same rows.
            db.execute("BEGIN IMMEDIATE")
            _refuse_unless_empty(store, here.circle)
            copying = True
            upgrade.copy_database(store.path, copy, now)
            _set_row(db, "person", PERSON, old, there.owner, here.owner)
            _set_row(db, "circle", CIRCLE, old, there.circle, here.circle)
            for table in COPIED:
                _copy_table(db, old, table, here)
            _settle(db, here, now)
    except BaseException:
        # Refused before it was made, a copy there is an earlier import's.
        if copying:
            upgrade.forget_unfinished(store.path)
            copy.unlink(missing_ok=True)
        raise


def _set_row(db, table: str, columns: dict[str, str], old: sqlite3.Connection, old_id: int, new_id: int) -> None:
    moved = [column for column, becomes in columns.items() if becomes != KEEP]
    values = old.execute(f"SELECT {', '.join(moved)} FROM {table} WHERE id = ?", (old_id,)).fetchone()
    how = {MOVE: "?", FILL: "COALESCE({0}, ?)", NAME: "COALESCE(NULLIF(?, '" + schema.UNNAMED + "'), {0})"}
    db.execute(f"UPDATE {table} SET {', '.join(f'{c} = {how[columns[c]].format(c)}' for c in moved)} WHERE id = ?",
               (*values, new_id))


def _copy_table(db, old: sqlite3.Connection, table: str, here: Ids) -> None:
    ids = {"circle": here.circle, "person": here.owner}
    links = _links(old, table)
    columns = [row[1] for row in old.execute(f"PRAGMA table_info({table})") if row[1] != "id" or table not in OWN_IDS]
    # A person who isn't there, such as who answered a dose nobody has, stays not there.
    values = ["?" if c not in links else f"CASE WHEN ? IS NOT NULL THEN {ids[links[c]]} END" for c in columns]
    if table in REPLACED:
        db.execute(f"DELETE FROM {table} WHERE circle_id = ?", (here.circle,))
    # The same to-do or message key on both: the one with the history counts. Anything else that clashes stops the import.
    clash = "REPLACE" if table in ("to_do", "notification") else "ABORT"
    try:
        db.executemany(f"INSERT OR {clash} INTO {table} ({', '.join(columns)}) VALUES ({', '.join(values)})",
                       old.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY rowid"))
    except sqlite3.IntegrityError as e:
        # SQLite's message names the rule and its columns, never a value.
        raise ImportRefused(f"a row in {table} can't be added here: {e}") from e


def _settle(db, here: Ids, now: datetime) -> None:
    """What the move itself changes in what came over."""
    at = utc_text(now)
    # The privacy notice names another place here, so every yes ends and the app asks again.
    db.execute("UPDATE consent SET withdrawn_at = ? WHERE circle_id = ? AND agreed = 1 AND withdrawn_at IS NULL", (at, here.circle))
    # The phone had these from the old server: expired, no stream here sends them again.
    db.execute("UPDATE notification SET expires_utc = ? WHERE circle_id = ? AND status = 'sent' AND expires_utc > ?",
               (at, here.circle, at))
    db.execute("UPDATE to_do SET done_utc = ? WHERE circle_id = ? AND id = ? AND done_utc IS NULL"
               " AND (SELECT totp_secret FROM person WHERE id = ?) IS NOT NULL", (at, here.circle, schema.SET_UP_ADMIN, here.owner))
