"""Bug reports: the user describes a problem in the app, and the server files it as a GitHub issue. The report is kept
on the NAS first, so one GitHub refuses (no token yet, network down) is filed later rather than lost."""
import unittest

from tests.harness import Server
from tests.test_circles import CircleApi
from tests.test_meals import Api

APP = {"version": "0.5", "android": "15", "device": "Pixel 8"}


class BugReportTests(unittest.TestCase):
    def setUp(self):
        self.s = Server().__enter__()
        self.addCleanup(self.s.__exit__, None, None, None)
        self.api = Api(self, self.s)

    def report(self, text, **extra):
        return self.api.ok("POST", "/bugs", {"text": text, "app": APP, **extra})["bug"]

    def test_a_report_becomes_an_issue_titled_by_its_first_line(self):
        bug = self.report("Weight screen shows the old number\n\nAfter saving, Home still shows yesterday's weight.",
                          id="abc-1")
        self.assertEqual(bug["issue"], {"number": 1, "url": "https://github.com/test/repo/issues/1"})
        self.assertIsNone(bug["error"])
        [filed] = self.s.issues.filed
        self.assertEqual(filed["title"], "Weight screen shows the old number")
        self.assertEqual(filed["labels"], ["bug", "needs-triage"])
        self.assertEqual(filed["body"],
                         "Weight screen shows the old number\n\nAfter saving, Home still shows yesterday's weight.\n\n"
                         "---\nFiled from the coach app (version 0.5, Android 15, Pixel 8) on 2026-12-08 15:00 UTC.")

    def test_a_long_first_line_is_cut_at_a_word_for_the_title(self):
        self.report("The missed meal screen keeps asking about the same rise even after I said I did not eat then")
        self.assertEqual(self.s.issues.filed[0]["title"],
                         "The missed meal screen keeps asking about the same rise even after I…")

    def test_without_app_details_the_footer_says_only_when(self):
        self.api.ok("POST", "/bugs", {"text": "Crash on start"})
        self.assertTrue(self.s.issues.filed[0]["body"].endswith(
            "---\nFiled from the coach app on 2026-12-08 15:00 UTC."))

    def test_sending_the_same_report_again_files_it_once(self):
        first = self.report("Crash on start", id="abc-1")
        again = self.report("Crash on start", id="abc-1")
        self.assertEqual(again, first)
        self.assertEqual(len(self.s.issues.filed), 1)

    def test_a_report_github_refuses_is_kept_and_filed_later(self):
        self.s.issues.fail = "Bad credentials"
        bug = self.report("Crash on start", id="abc-1")
        self.assertIsNone(bug["issue"])
        self.assertEqual(bug["error"], "Bad credentials")
        self.s.issues.fail = None
        self.s.coach.file_bugs()
        [listed] = self.api.ok("GET", "/bugs")["bugs"]
        self.assertEqual(listed["issue"]["number"], 1)
        self.assertIsNone(listed["error"])
        self.s.coach.file_bugs()
        self.assertEqual(len(self.s.issues.filed), 1)

    def test_without_github_configured_reports_wait(self):
        self.s.coach.issues = None
        bug = self.report("Crash on start")
        self.assertIsNone(bug["issue"])
        self.assertEqual(bug["error"], "no GitHub token on the server yet (set-github-token, with server/nas.sh or server/cloud.sh)")

    def test_reports_are_listed_newest_first(self):
        self.report("First problem")
        self.s.clock.advance(minutes=5)
        self.report("Second problem")
        listed = self.api.ok("GET", "/bugs")["bugs"]
        self.assertEqual([b["title"] for b in listed], ["Second problem", "First problem"])
        self.assertEqual(listed[0]["created"], "2026-12-08T15:05:00+00:00")

    def test_a_report_needs_words_and_not_too_many(self):
        for body in ({"text": "   "}, {}, {"text": "x" * 4001}, {"text": "ok", "id": "not an id!"},
                     {"text": "ok", "app": "0.5"}, {"text": "ok", "app": {"version": "x" * 81}}):
            status, answer = self.s.call("POST", "/bugs", body, token=self.api.token)
            self.assertEqual(status, 400, (body, answer))
        self.assertEqual(self.s.issues.filed, [])
        self.assertEqual(self.api.ok("GET", "/bugs")["bugs"], [])

    def test_a_read_only_token_cannot_file(self):
        status, token = self.s.call("POST", "/pair", {"code": self.s.coach.new_pairing_code(read_only=True)})
        status, _ = self.s.call("POST", "/bugs", {"text": "Crash"}, token=token["token"])
        self.assertEqual(status, 403)

    def test_another_persons_report_never_reaches_github(self):
        other = CircleApi(self, self.s, self.s.coach.new_circle("Folake"))
        bug = other.ok("POST", "/bugs", {"text": "zz-private", "app": APP})["bug"]
        self.assertEqual((bug["issue"], bug["error"]), (None, None))
        self.s.coach.file_bugs()
        self.assertEqual(self.s.issues.filed, [])
        # The app says who will read it before anything is typed.
        self.assertFalse(other.ok("GET", "/bugs")["public"])
        self.assertTrue(self.api.ok("GET", "/bugs")["public"])


if __name__ == "__main__":
    unittest.main()
