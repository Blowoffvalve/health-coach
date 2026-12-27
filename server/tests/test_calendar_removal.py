"""The calendar connection is gone (#78): its routes, and on upgrade every link and busy time it had stored."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests.harness import Server
from tests.test_meals import Api

# The calendar tables as the server made them, and a walk message, which could say when the user was free.
OLD = """
PRAGMA journal_mode=WAL;
CREATE TABLE phone_state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE calendar_feed (name TEXT PRIMARY KEY COLLATE NOCASE, url TEXT NOT NULL, added_utc TEXT NOT NULL);
CREATE TABLE calendar_block (calendar TEXT NOT NULL COLLATE NOCASE, start_utc TEXT NOT NULL, end_utc TEXT NOT NULL);
CREATE INDEX calendar_block_end ON calendar_block (end_utc);
CREATE TABLE calendar_poll (calendar TEXT PRIMARY KEY COLLATE NOCASE, attempt_utc TEXT NOT NULL, ok_utc TEXT, error TEXT);
CREATE TABLE notification (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, key TEXT UNIQUE,
    title TEXT NOT NULL, body TEXT NOT NULL, screen TEXT NOT NULL, created_utc TEXT NOT NULL, local_date TEXT NOT NULL,
    expires_utc TEXT NOT NULL, delivered_utc TEXT);
CREATE TABLE quiet (key TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
    screen TEXT NOT NULL, at_utc TEXT NOT NULL, held INTEGER NOT NULL);
INSERT INTO phone_state VALUES ('phone_zone', 'America/Chicago'), ('calendars_asked', '1');
INSERT INTO calendar_feed VALUES ('Work', 'https://calendar.example/SECRET-now/basic.ics', '2026-12-01T00:00:00.000Z');
INSERT INTO calendar_block VALUES ('Work', '2026-12-08T17:11:00.000Z', '2026-12-08T17:44:00.000Z');
INSERT INTO calendar_poll VALUES ('Work', '2026-12-08T14:00:00.000Z', '2026-12-08T14:00:00.000Z', NULL);
INSERT INTO notification VALUES (1, 'walk', 'walk:m1', 'Time for a short walk?',
    'You''re free until 13:07: a 10-15 minute walk now helps your body use that meal.', 'home',
    '2026-12-08T14:00:00.000Z', '2026-12-08', '2026-12-08T14:30:00.000Z', NULL);
INSERT INTO notification VALUES (2, 'meal_prompt', 'meal_prompt:2026-12-08:lunch', 'Have you eaten?', 'Lunch?', 'camera',
    '2026-12-08T14:10:00.000Z', '2026-12-08', '2026-12-08T15:10:00.000Z', NULL);
INSERT INTO quiet VALUES ('walk:m0', 'walk', 'Time for a short walk?', 'You''re free until 13:07: a walk', 'home',
    '2026-12-08T04:00:00.000Z', 0);
"""
LEFTOVERS = [b"SECRET", b"calendar.example", b"2026-12-08T17:11", b"2026-12-08T17:44", b"2026-12-05T", b"13:07",
             b"calendar", b"calendars_asked"]


class CalendarRemovalTests(unittest.TestCase):
    def old_database(self, folder):
        """A database the calendar server left, with links and busy times it had deleted but SQLite not yet wiped."""
        path = Path(folder) / "coach.db"
        db = sqlite3.connect(path)
        db.execute("PRAGMA secure_delete=OFF")
        db.executescript(OLD)
        for n in range(300):
            db.execute("INSERT INTO calendar_block VALUES ('Work', ?, '2026-12-05T10:00:00.000Z')", (f"2026-12-05T{n}",))
        db.execute("INSERT INTO calendar_feed VALUES ('Old', ?, '')", ("https://calendar.example/SECRET-old/" + "x" * 9000,))
        db.commit()
        db.execute("DELETE FROM calendar_block WHERE end_utc LIKE '2026-12-05%'")
        db.execute("DELETE FROM calendar_feed WHERE name = 'Old'")
        db.commit()
        db.close()
        self.assertIn(b"SECRET-old", path.read_bytes())
        return path

    def test_an_upgrade_leaves_no_link_or_busy_time_in_the_database_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.old_database(tmp)
            with Server(db=path, agreed=True) as s:
                api = Api(self, s)
                stored = b"".join(p.read_bytes() for p in Path(tmp).iterdir())
                for leftover in LEFTOVERS:
                    with self.subTest(leftover):
                        self.assertNotIn(leftover, stored)
                # What was sent still counts for its day, and the rest is as it was.
                sent = api.ok("GET", "/notifications?zone=America/Chicago&date=2026-12-08")["notifications"]
                self.assertEqual([(m["kind"], m["body"]) for m in sent],
                                 [("walk", "A 10-15 minute walk now helps your body use that meal."),
                                  ("meal_prompt", "Lunch?")])
                # Onboarding's answer about calendars isn't one about walking.
                self.assertEqual(api.ok("GET", "/settings/walk-times"), {"times": None})
                api.ok("PUT", "/settings/walk-times", {"times": ["12:30"]})
            with Server(db=path, agreed=True) as s:
                self.assertEqual(Api(self, s).ok("GET", "/settings/walk-times"), {"times": ["12:30"]})

    def test_an_upgrade_that_cant_finish_still_serves_and_finishes_at_the_next_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.old_database(tmp)
            # Another process reading the database keeps its files from being rewritten.
            reader = sqlite3.connect(path, isolation_level=None)
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM calendar_feed").fetchall()
            with Server(db=path, agreed=True) as s:
                self.assertEqual(Api(self, s).ok("GET", "/settings/walk-times"), {"times": None})
            reader.close()
            with Server(db=path):
                self.assertNotIn(b"SECRET", b"".join(p.read_bytes() for p in Path(tmp).iterdir()))

    def test_the_calendar_routes_are_gone(self):
        with Server() as s:
            token = s.pair()
            for method, path in (("GET", "/settings/calendars"), ("POST", "/settings/calendars"),
                                 ("DELETE", "/settings/calendars"), ("DELETE", "/settings/calendars/Work"),
                                 ("GET", "/calendar?zone=UTC")):
                with self.subTest(f"{method} {path}"):
                    body = {"name": "Work", "url": "https://calendar.example/a.ics"} if method == "POST" else None
                    self.assertEqual(s.call(method, path, body, token=token)[0], 404)


if __name__ == "__main__":
    unittest.main()
