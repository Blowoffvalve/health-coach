"""What `python -m coach serve` listens on, and what sign-in links start with when nothing says."""
import http.client
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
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

    def test_it_stops_when_docker_asks(self):
        # Its own exit, not death by the signal: as a container's first process it would never get that, and Docker waits 10 s to kill it.
        with tempfile.TemporaryDirectory() as folder:
            server = subprocess.Popen([sys.executable, "-u", "-m", "coach", "serve"], cwd=Path(__file__).parents[1], stdout=subprocess.PIPE,
                                      text=True, env={"PATH": os.environ["PATH"], "COACH_DB": f"{folder}/coach.db", "COACH_PORT": "0"})
            self.addCleanup(server.stdout.close)
            self.addCleanup(server.wait)
            self.addCleanup(server.kill)
            port = int(server.stdout.readline().rsplit(":", 1)[1])
            open_still = http.client.HTTPConnection("127.0.0.1", port, timeout=10)  # as the apps' streams are
            self.addCleanup(open_still.close)
            open_still.connect()
            open_still.sock.sendall(b"GET /today HTTP/1.1\r\n")
            server.send_signal(signal.SIGTERM)
            self.assertEqual(server.wait(timeout=5), 0)


if __name__ == "__main__":
    unittest.main()
