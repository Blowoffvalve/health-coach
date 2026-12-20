"""The GitHub client against a local stand-in for GitHub's create-issue endpoint."""
import unittest

from coach.github import GitHub, Issue, IssueError
from tests.test_openrouter import StandIn


def client(stand_in):
    return GitHub(token="test-token", repo="owner/repo", base_url=stand_in.url.removesuffix("/api/v1"), timeout=5)


class GitHubTests(unittest.TestCase):
    def test_creates_the_issue_on_the_repo_with_the_token(self):
        with StandIn() as gh:
            gh.status = 201
            gh.reply = {"number": 42, "html_url": "https://github.com/owner/repo/issues/42"}
            issue = client(gh).create_issue("Crash on start", "It crashed.", ["bug"])
            self.assertEqual(issue, Issue(42, "https://github.com/owner/repo/issues/42"))
            [(path, headers, body)] = gh.requests
            self.assertEqual(path, "/repos/owner/repo/issues")
            self.assertEqual(headers["Authorization"], "Bearer test-token")
            self.assertEqual(body, {"title": "Crash on start", "body": "It crashed.", "labels": ["bug"]})

    def test_a_refusal_says_why_without_the_token(self):
        with StandIn() as gh:
            gh.status = 401
            gh.reply = {"message": "Bad credentials"}
            with self.assertRaises(IssueError) as caught:
                client(gh).create_issue("t", "b", [])
            self.assertEqual(str(caught.exception), "GitHub answered 401: Bad credentials")
            self.assertNotIn("test-token", str(caught.exception))

    def test_unreachable_is_an_issue_error(self):
        with self.assertRaises(IssueError):
            GitHub(token="t", repo="o/r", base_url="http://127.0.0.1:9", timeout=2).create_issue("t", "b", [])


if __name__ == "__main__":
    unittest.main()
