"""The database behind the coach. `Store` is the file; `CircleData` is one circle's part of it, and the only way the
routes, the scheduler and the pollers reach a circle's rows: it adds the circle to every statement itself, so a query
can't forget it. Who may reach a circle at all (`membership`, `phone`) is `Store`'s: it is asked before there is one."""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from coach import schema, upgrade

# How long a database call waits for another process's lock, in seconds.
DB_TIMEOUT = 10

# What a person can be to a circle (`Store.roles`, GLOSSARY.md). A primary caregiver is a caregiver too.
OWNER, PRIMARY, CAREGIVER, ADMIN = "owner", "primary caregiver", "caregiver", "admin"


class Store:
    def __init__(self, path: Path, now: datetime):
        """Opens the database, making it if it is new and upgrading it if it is older. Raises upgrade.UpgradeError,
        with the file as it was, if it can't be upgraded."""
        # One connection for every thread. Re-entrant, so a query inside a transaction is part of it.
        self._lock = threading.RLock()
        self._open = False
        # Deleted text may still be in the write-ahead log: another process was reading when it was last emptied.
        self._log_waiting = False
        self._path = Path(path)
        self._db = sqlite3.connect(path, check_same_thread=False, timeout=DB_TIMEOUT)
        try:
            # Off by default in SQLite, and per connection.
            self._db.execute("PRAGMA foreign_keys=ON")
            # What is deleted or rewritten is overwritten with zeros, not left readable in free space.
            self._db.execute("PRAGMA secure_delete=ON")
            upgrade.bring_up_to_date(self._db, self._path, now)
            # WAL lets `python -m coach pair-code` write while the server is running.
            self._db.execute("PRAGMA journal_mode=WAL")
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def transaction(self):
        """Everything inside happens together or not at all, with no other thread in between. One inside another is part
        of the outer one."""
        with self._lock:
            if self._open:
                yield self._db
                return
            self._open = True
            try:
                with self._db:
                    yield self._db
            finally:
                self._open = False

    def read(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # Who there is ---------------------------------------------------------------------

    def add_person(self, account_name: str, is_admin: bool) -> int:
        with self.transaction() as db:
            return schema.add_person(db, account_name, is_admin)

    def add_circle(self, now: datetime, owner_name: str) -> int:
        with self.transaction() as db:
            return schema.add_circle(db, now, owner_name=owner_name)[0]

    def add_caregiver(self, circle_id: int, person_id: int, name: str, now: datetime, is_primary: bool, is_nearby: bool,
                      owner_alias: str | None) -> None:
        """Gives a person a place in a circle that isn't their own (ValueError). They see nothing until `allow`."""
        if self.own_circle(person_id) == circle_id:
            raise ValueError("an owner can't be a caregiver in their own circle")
        with self.transaction() as db:
            db.execute("INSERT INTO membership (circle_id, person_id, is_primary, is_nearby, caregiver_circle_alias,"
                       " owner_alias, joined_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (circle_id, person_id, int(is_primary), int(is_nearby), name, owner_alias, schema.utc_text(now)))

    def allow(self, circle_id: int, person_id: int, now: datetime) -> None:
        """The owner lets a caregiver see the circle. Allowing twice keeps the first time."""
        with self.transaction() as db:
            db.execute("UPDATE membership SET allowed_at = ? WHERE circle_id = ? AND person_id = ? AND allowed_at IS NULL",
                       (schema.utc_text(now), circle_id, person_id))

    def own_circle(self, person_id: int) -> int | None:
        """The circle a person owns, None if they own none."""
        return next((c for (c,) in self.read("SELECT id FROM circle WHERE owner_id = ?", (person_id,))), None)

    def roles(self, person_id: int, circle_id: int) -> frozenset[str]:
        """What a person is to a circle, several at once if they are: empty if nothing, or there is no such circle. A
        caregiver is one only while the owner allows it."""
        for owner, admin, caregiver, primary in self.read(
                "SELECT owner_id = person.id, is_admin, membership.person_id IS NOT NULL, is_primary"
                " FROM circle JOIN person ON person.id = ?"
                " LEFT JOIN membership ON membership.circle_id = circle.id AND membership.person_id = person.id"
                " AND allowed_at IS NOT NULL AND ended_at IS NULL WHERE circle.id = ?", (person_id, circle_id)):
            held = {OWNER: owner, ADMIN: admin, CAREGIVER: caregiver, PRIMARY: primary}
            return frozenset(role for role, has in held.items() if has)
        return frozenset()

    def owner_name(self, circle_id: int, reader_id: int) -> str:
        """What one reader calls a circle's owner: the caregiver's own name for them, or the owner's name."""
        return self.read("SELECT COALESCE(owner_alias, owner_name) FROM circle LEFT JOIN membership"
                         " ON circle_id = circle.id AND person_id = ? WHERE circle.id = ?", (reader_id, circle_id))[0][0]

    def circles(self) -> list[tuple[int, int]]:
        """Every circle, oldest first: (its id, its owner's person id)."""
        return self.read("SELECT id, owner_id FROM circle ORDER BY id")

    # Phones ---------------------------------------------------------------------------

    def add_pairing_code(self, code_hash: str, person_id: int, expires: str, read_only: bool) -> None:
        """A code that pairs a phone of this person."""
        with self.transaction() as db:
            db.execute("INSERT INTO pairing_code (code_hash, person_id, expires_at, read_only) VALUES (?, ?, ?, ?)",
                       (code_hash, person_id, expires, int(read_only)))

    def pair(self, code_hash: str, token_hash: str, now: datetime) -> bool:
        """Uses up a pairing code and stores the phone it pays for, in place of the person's phone until now; False if the
        code is unknown or expired. A read-only token replaces nothing."""
        with self.transaction() as db:
            row = db.execute("DELETE FROM pairing_code WHERE code_hash = ? RETURNING expires_at, person_id, read_only",
                             (code_hash,)).fetchone()
            if row is None or datetime.fromisoformat(row[0]) <= now:
                return False
            _, person_id, read_only = row
            if not read_only:
                db.execute("UPDATE phone SET revoked_at = ? WHERE person_id = ? AND read_only = 0 AND revoked_at IS NULL",
                           (schema.utc_text(now), person_id))
            db.execute("INSERT INTO phone (person_id, token_hash, read_only, paired_at) VALUES (?, ?, ?, ?)",
                       (person_id, token_hash, read_only, schema.utc_text(now)))
        return True

    def phone(self, token_hash: str) -> tuple[int, bool] | None:
        """Whose a token is: (person id, whether it can only read); None if there is no such token or it was revoked."""
        for person_id, read_only in self.read("SELECT person_id, read_only FROM phone WHERE token_hash = ?"
                                              " AND revoked_at IS NULL", (token_hash,)):
            return person_id, bool(read_only)
        return None

    def paired_at(self, person_id: int) -> str | None:
        """When the person's phone was paired; None without one."""
        return next((t for (t,) in self.read("SELECT paired_at FROM phone WHERE person_id = ? AND read_only = 0"
                                             " AND revoked_at IS NULL", (person_id,))), None)

    # Leaving nothing behind -----------------------------------------------------------

    def empty_log(self) -> None:
        """Empties the write-ahead log into the database file, so what was just deleted can't be read there either. If
        another process is reading, `housekeeping` tries again."""
        with self._lock:
            try:
                upgrade.empty_log(self._db)
                self._log_waiting = False
            except sqlite3.OperationalError:
                self._log_waiting = True

    def housekeeping(self, now: datetime) -> None:
        if self._log_waiting:
            self.empty_log()
        with self.transaction() as db:
            upgrade.forget_copies(db, self._path, now)


class CircleData:
    """One circle's rows. Each call names a table in `schema.SCOPE` (KeyError for any other) and says nothing about the
    circle: a `where` narrows within it (an OR in it too). `columns`, `where` and `then` are SQL, so they come from this code
    and never from a request, and never hold a subquery: that would be outside the circle."""

    def __init__(self, store: Store, circle_id: int, owner_id: int):
        self._store = store
        self.transaction = store.transaction
        self.empty_log = store.empty_log
        self.circle_id, self.owner_id = circle_id, owner_id
        self._whose = {"circle_id": circle_id, "person_id": owner_id}

    def _mine(self, table: str, where: str) -> tuple[str, int]:
        column = schema.SCOPE[table]
        return f"{column} = ?" + (f" AND ({where})" if where else ""), self._whose[column]

    def rows(self, table: str, columns: str, where: str = "", args: tuple = (), then: str = "") -> list[tuple]:
        """`then`: what follows the WHERE, such as an ORDER BY; its arguments come last in `args`."""
        mine, whose = self._mine(table, where)
        return self._store.read(f"SELECT {columns} FROM {table} WHERE {mine} {then}", (whose, *args))

    def row(self, table: str, columns: str, where: str = "", args: tuple = (), then: str = "") -> tuple | None:
        return next(iter(self.rows(table, columns, where, args, then)), None)

    def add(self, table: str, clash: str = "ABORT", **values) -> int | None:
        """Adds a row and returns its rowid. `clash`, when the key is taken: ABORT raises, IGNORE keeps the row there
        (and answers None), REPLACE replaces it."""
        column = schema.SCOPE[table]
        values = {column: self._whose[column], **values}
        with self.transaction() as db:
            done = db.execute(f"INSERT OR {clash} INTO {table} ({', '.join(values)}) VALUES"
                              f" ({', '.join('?' * len(values))})", tuple(values.values()))
            return done.lastrowid if done.rowcount else None

    def change(self, table: str, values: dict, where: str = "", args: tuple = ()) -> int:
        """Sets `values` (column -> value) on the rows `where` names; returns how many."""
        mine, whose = self._mine(table, where)
        with self.transaction() as db:
            return db.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in values)} WHERE {mine}",
                              (*values.values(), whose, *args)).rowcount

    def remove(self, table: str, where: str = "", args: tuple = ()) -> int:
        mine, whose = self._mine(table, where)
        with self.transaction() as db:
            return db.execute(f"DELETE FROM {table} WHERE {mine}", (whose, *args)).rowcount

    # The circle itself, and its owner -------------------------------------------------

    def about(self, column: str):
        """One column of the circle's own row."""
        return self._store.read(f"SELECT {column} FROM circle WHERE id = ?", (self.circle_id,))[0][0]

    def set_about(self, column: str, value) -> None:
        with self.transaction() as db:
            db.execute(f"UPDATE circle SET {column} = ? WHERE id = ?", (value, self.circle_id))

    @property
    def time_zone(self) -> str:
        """The owner's: where their phone was at its latest upload, UTC until the first one."""
        return self._store.read("SELECT time_zone FROM person WHERE id = ?", (self.owner_id,))[0][0]

    @time_zone.setter
    def time_zone(self, name: str) -> None:
        with self.transaction() as db:
            db.execute("UPDATE person SET time_zone = ? WHERE id = ?", (name, self.owner_id))
