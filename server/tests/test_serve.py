"""What `python -m coach serve` listens on, and what sign-in links start with when nothing says."""
import os
import unittest
from unittest import mock

from coach import __main__ as cli
from tests.harness import Server


class ServeTests(unittest.TestCase):
    def test_it_listens_on_this_machine_only_whatever_the_environment_says(self):
        for env in ({}, {"COACH_HOST": "0.0.0.0"}, {"COACH_HOST": "::"}, {"COACH_HOST": "100.64.0.1", "COACH_URL": "https://coach.example"}):
            with self.subTest(env), Server() as s, mock.patch.dict(os.environ, {"COACH_PORT": "0", **env}), \
                    mock.patch.object(cli.threading, "Thread"), mock.patch.object(cli, "make_http_server", wraps=cli.make_http_server) as make, \
                    mock.patch("http.server.ThreadingHTTPServer.serve_forever", autospec=True) as forever, mock.patch("builtins.print"):
                cli.serve(s.coach)
                [http] = forever.call_args.args
                self.addCleanup(http.server_close)
                self.assertEqual(http.server_address[0], "127.0.0.1")
                self.assertEqual(make.call_count, 1)

    def test_links_start_with_the_address_that_is_set(self):
        with mock.patch.dict(os.environ, {"COACH_URL": "https://coach.example/", "COACH_HOST": "0.0.0.0"}):
            self.assertEqual(cli.web_url(), "https://coach.example")
        with mock.patch.dict(os.environ, {"COACH_URL": "", "COACH_HOST": "0.0.0.0", "COACH_PORT": "8765"}):
            self.assertEqual(cli.web_url(), "http://127.0.0.1:8765")


if __name__ == "__main__":
    unittest.main()
