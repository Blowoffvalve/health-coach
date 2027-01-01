"""android/play-upload.py against a stand-in for Google Play on this computer."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

SCRIPT = Path(__file__).resolve().parents[2] / "android/play-upload.py"
spec = importlib.util.spec_from_file_location("play_upload", SCRIPT)
play_upload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(play_upload)

PRIVATE = rsa.generate_private_key(65537, 2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
EDITS = "/androidpublisher/v3/applications/coach.app/edits"


class Google(BaseHTTPRequestHandler):
    def _do(self):
        fake = self.server.fake
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        step = f"{self.command} {self.path}"
        fake.steps.append(step)
        status, answer = 200, {}
        if step == fake.fails:
            status, answer = 403, {"error": {"message": "The caller does not have permission"}}
        elif self.path == "/token":
            answer = {"access_token": "secret-token"}
        elif self.headers["Authorization"] != "Bearer secret-token":
            status = 401
        elif step == f"POST {EDITS}":
            answer = {"id": "7"}
        elif step == f"GET {EDITS}/7/tracks/internal":
            answer = {"track": "internal", "releases": fake.live}
        elif step == f"GET {EDITS}/7/tracks/alpha":
            answer = {"track": "alpha", "releases": fake.others}
        elif step == f"PUT {EDITS}/7/tracks/alpha":
            fake.others = json.loads(body)["releases"]
        elif step == f"POST /upload{EDITS}/7/bundles?uploadType=media":
            fake.bundle, answer = body, {"versionCode": fake.reads}
        elif step == f"PUT {EDITS}/7/tracks/internal":
            fake.planned = json.loads(body)["releases"]
        elif step == f"POST {EDITS}/7:commit":
            fake.live = fake.planned or fake.live
        elif self.command != "DELETE":
            status = 404
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    do_GET = do_POST = do_PUT = do_DELETE = _do

    def log_message(self, *args):
        pass


class PlayUploadTests(unittest.TestCase):
    def setUp(self):
        self.steps, self.fails, self.live, self.planned, self.bundle, self.reads = [], None, [], None, None, 12
        self.others = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), Google)
        server.fake = self
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key = folder / "key.json"
        self.key.write_text(json.dumps({"client_email": "robot@example.com", "private_key": PRIVATE}))
        self.aab = folder / "coach.aab"
        with zipfile.ZipFile(self.aab, "w") as z:
            z.writestr("base/dex/classes.dex", "the app")
        self.aab.with_suffix(".version").write_text("12\n")
        here = f"http://127.0.0.1:{server.server_port}"
        play = play_upload.Play
        self.enterContext(mock.patch.object(play_upload, "KEY", self.key))
        self.enterContext(mock.patch.object(play_upload, "Play", lambda key: play(key, here, here + "/token")))

    def run_it(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = play_upload.main(str(self.aab), *args)
        self.assertNotIn("secret-token", out.getvalue())
        self.assertNotIn("PRIVATE KEY", out.getvalue())
        return code, out.getvalue()

    def assert_nothing_released(self, why):
        before = self.live
        code, said = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn(why, said)
        self.assertIs(self.live, before)

    def test_it_is_released_to_internal_testing(self):
        code, said = self.run_it("Meals load faster.")
        self.assertEqual((code, said), (0, "Version 12 is now on Google Play's internal testing\n"))
        self.assertEqual(self.bundle, self.aab.read_bytes())
        self.assertEqual(self.live, [{"versionCodes": ["12"], "status": "completed",
                                      "releaseNotes": [{"language": "en-US", "text": "Meals load faster."}]}])

    def test_notes_are_cut_to_what_google_takes(self):
        self.run_it("x" * 501)
        self.assertEqual(len(self.live[0]["releaseNotes"][0]["text"]), 500)

    def test_a_second_run_changes_nothing(self):
        self.run_it()
        self.steps.clear()
        self.assertEqual(self.run_it(), (0, "Version 12 is already on Google Play's internal testing\n"))
        self.assertFalse([s for s in self.steps if "bundles" in s or "commit" in s])

    def test_an_older_version_is_refused(self):
        self.live = [{"versionCodes": ["13"], "status": "completed"}]
        self.assert_nothing_released("12 is not higher than 13")

    def test_a_step_google_refuses_releases_nothing_and_leaves_no_edit(self):
        for step in (f"POST /upload{EDITS}/7/bundles?uploadType=media", f"PUT {EDITS}/7/tracks/internal", f"POST {EDITS}/7:commit"):
            with self.subTest(step=step):
                self.fails = step
                self.assert_nothing_released("The caller does not have permission (403)")
                self.assertEqual(self.steps[-1], f"DELETE {EDITS}/7")

    def test_another_bundle_than_was_built_is_refused(self):
        self.reads = 99
        self.assert_nothing_released("Google read version 99, not 12")

    def to_others(self, version):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return play_upload.main("--to-others", version), out.getvalue()

    def test_a_version_is_given_to_the_other_owners_without_another_upload(self):
        self.assertEqual(self.to_others("12"), (0, "Version 12 is now on closed testing\n"))
        self.assertEqual(self.others, [{"versionCodes": ["12"], "status": "completed"}])
        self.assertIsNone(self.bundle)
        for version in ("12", "11"):  # a second run, and an older one
            self.assertEqual(self.to_others(version), (0, f"Closed testing has version {version} already, or a newer one\n"))
        self.assertEqual(self.others[0]["versionCodes"], ["12"])

    def test_closed_testing_that_isnt_set_up_is_an_error(self):
        self.fails = f"POST {EDITS}/7:commit"
        self.assertEqual(self.to_others("12")[0], 1)

    def test_without_the_key_it_says_what_is_missing(self):
        self.key.unlink()
        self.assert_nothing_released("key.json is missing")


class LauncherTests(unittest.TestCase):
    """Started by a Python without `cryptography` (-S: no installed packages), as the factory's was."""

    def start(self, **env):
        with tempfile.TemporaryDirectory() as tmp:
            script, launcher = Path(tmp).resolve() / "android/play-upload.py", Path(tmp).resolve() / "python.sh"
            script.parent.mkdir()
            shutil.copy(SCRIPT, script)
            launcher.write_text('#!/bin/sh\necho "python.sh $*"\n')
            launcher.chmod(0o755)
            done = subprocess.run([sys.executable, "-S", str(script), "--to-others", "7"], capture_output=True, text=True, timeout=30,
                                  env={**{k: v for k, v in os.environ.items() if k != "COACH_PYTHON"}, **env})
            return done, f"python.sh {script} --to-others 7\n"

    def test_it_starts_again_with_the_python_that_has_it(self):
        done, started = self.start()
        self.assertEqual((done.returncode, done.stdout), (0, started), done.stderr)

    def test_it_does_so_only_once(self):
        done, _ = self.start(COACH_PYTHON="1")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("cryptography", done.stderr)


if __name__ == "__main__":
    unittest.main()
