"""The database behind the coach. `Store` is the file; `CircleData` is one circle's part of it, and the only way the
routes, the scheduler and the pollers reach a circle's rows: it adds the circle to every statement itself, so a query
can't forget it."""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from coach import schema, upgrade

# How long a database call waits for another process's lock, in seconds.
DB_TIMEOUT = 10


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

    def add_circle(self, now: datetime) -> int:
        with self.transaction() as db:
            return schema.add_circle(db, now)[0]

    def circles(self) -> list[tuple[int, int]]:
        """Every circle, oldest first: (its id, its owner's person id)."""
        return self.read("SELECT id, owner_id FROM circle ORDER BY id")

    def add_pairing_code(self, code_hash: str, circle_id: int, expires: str, read_only: bool) -> None:
        """A code that pairs a phone of the circle's owner."""
        with self.transaction() as db:
            db.execute("INSERT INTO pairing_code (code_hash, person_id, expires_at, read_only)"
                       " SELECT ?, owner_id, ?, ? FROM circle WHERE id = ?", (code_hash, expires, int(read_only), circle_id))

    def pair(self, code_hash: str, token_hash: str, now: datetime) -> bool:
        """Uses up a pairing code and stores the token it pays for; False if the code is unknown or expired."""
        with self.transaction() as db:
            row = db.execute("DELETE FROM pairing_code WHERE code_hash = ? RETURNING expires_at, person_id, read_only",
                             (code_hash,)).fetchone()
            if row is None or datetime.fromisoformat(row[0]) <= now:
                return False
            db.execute("INSERT INTO app_token (token_hash, person_id, created_at, read_only) VALUES (?, ?, ?, ?)",
                       (token_hash, row[1], now.isoformat(), row[2]))
        return True

    def token(self, token_hash: str) -> tuple[int, bool] | None:
        """Whose a token is: (the circle its person owns, whether it can only read); None if there is no such token."""
        for circle_id, read_only in self.read("SELECT circle.id, read_only FROM app_token JOIN circle ON owner_id = person_id"
                                              " WHERE token_hash = ?", (token_hash,)):
            return circle_id, bool(read_only)
        return None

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
            upgrade.forget_copy(db, self._path, now)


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
