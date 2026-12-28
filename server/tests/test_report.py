"""`python -m coach report`: what the admin can see about how the server does, without any health values."""
import contextlib
import io
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from coach import __main__ as cli
from coach import upgrade
from coach.report import report
from tests.harness import LINGO, Server, sample
from tests.test_circles import MARKS, CircleApi, fill

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.s = self.enterContext(Server(start=NOW, revision="abc123"))
        self.mine = CircleApi(self, self.s)

    def lines(self):
        return report(self.s.coach)

    def test_it_says_how_fresh_each_type_is_and_which_messages_went_out(self):
        fill(self.mine)
        said = self.lines()
        self.assertIn("running: abc123", said)
        [steps] = [x for x in said if x.startswith("steps ")]
        self.assertRegex(steps, r"2026-12-08T09:15:00\.000Z +2026-12-08T15:00:00\.000Z +1  com\.google")
        [test] = [x for x in said if x.startswith("test ")]
        self.assertRegex(test, r"test +1 +0 +0  2026-12-08T15:00")

    def test_it_never_says_a_reading_or_anything_someone_typed(self):
        fill(self.mine)
        for mark in (*(m for m in MARKS if m != "zz-"), "zz-suya", "zz-pill", "zz-bug", "egusi"):
            self.assertNotIn(mark, "\n".join(self.lines()))

    def test_of_another_circle_it_says_only_when_the_phone_was_last_heard_from(self):
        theirs = CircleApi(self, self.s, self.s.coach.new_circle("Ada"))
        theirs.ok("POST", "/samples", {"samples": [sample("blood_glucose", "g", NOW - timedelta(hours=1), source=LINGO, mg_dl=100)]})
        said = "\n".join(self.lines())
        self.assertIn("circle 2: last upload 2026-12-08T15:00", said)
        for secret in ("Ada", "blood_glucose", LINGO):
            self.assertNotIn(secret, said)

    def test_a_copy_the_server_should_have_deleted_is_pointed_out(self):
        copy = upgrade.before_import(self.s.path)
        copy.touch()
        for days, overdue in ((6, False), (8, True)):
            at = (NOW - timedelta(days=days)).timestamp()
            os.utime(copy, (at, at))
            [line] = [x for x in self.lines() if x.startswith("copy: coach.db.at-import")]
            self.assertEqual("OVERDUE" in line, overdue)

    def test_the_command_prints_it(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"COACH_DB": str(self.s.path)}), contextlib.redirect_stdout(out):
            cli.main(["coach", "report"])
        self.assertIn("database: version", out.getvalue())


if __name__ == "__main__":
    unittest.main()
