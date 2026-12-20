"""GET /status says which code is running, so a deploy can be confirmed from the phone or the Mac."""
import unittest

from tests.harness import Server


class RevisionTests(unittest.TestCase):
    def test_status_names_the_deployed_revision(self):
        with Server(revision="3f2c1aa") as s:
            self.assertEqual(s.call("GET", "/status", token=s.pair())[1]["revision"], "3f2c1aa")

    def test_a_server_not_deployed_from_a_commit_says_unknown(self):
        with Server() as s:
            self.assertEqual(s.call("GET", "/status", token=s.pair())[1]["revision"], "unknown")
