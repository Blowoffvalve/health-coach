"""The calendar connection is gone (#78): so are its routes."""
import unittest

from tests.harness import Server


class CalendarRemovalTests(unittest.TestCase):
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
