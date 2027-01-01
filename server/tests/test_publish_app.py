"""android/publish.sh, run for real in a small checkout with a fake Android build and a fake upload to Google Play."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ANDROID = Path(__file__).resolve().parents[2] / "android"
ADDRESS = "coach.secret-place.example"

# Each build is a version higher than the last, and holds what is in android/app.txt.
BUILD = """#!/usr/bin/env python3
import json, pathlib, sys, zipfile
android = pathlib.Path(__file__).resolve().parent
assert ":coach:testDebugUnitTest" in sys.argv and ":coach:bundleRelease" in sys.argv
meta = android / "coach/build/intermediates/merged_manifests/release/processReleaseManifest/output-metadata.json"
meta.parent.mkdir(parents=True, exist_ok=True)
version = json.loads(meta.read_text())["elements"][0]["versionCode"] + 1 if meta.exists() else 101
meta.write_text(json.dumps({"elements": [{"versionCode": version}]}))
out = android / "coach/build/outputs/bundle/release"
out.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(out / "coach-release.aab", "w", zipfile.ZIP_DEFLATED) as bundle:
    bundle.writestr("base/dex/classes.dex", f"{version} " + (android / "app.txt").read_text())
"""
UPLOAD = """import os, pathlib, sys
if os.path.exists(os.environ["FAKES"] + "/google-down"):
    sys.exit("nothing was released")
bundle = pathlib.Path(sys.argv[1])
with open(os.environ["FAKES"] + "/uploads", "a") as f:
    f.write(bundle.with_suffix(".version").read_text())
"""


def script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo, self.fakes = self.tmp / "repo", self.tmp / "fakes"
        self.key = self.tmp / "home/.config/coach/play-upload.jks"
        for folder in (self.repo / "android", self.fakes, self.key.parent):
            folder.mkdir(parents=True)
        self.key.write_text("a key")
        for name in ("publish.sh", "find-addresses.py"):
            shutil.copy(ANDROID / name, self.repo / "android")
        script(self.repo / "android/build.sh", BUILD)
        script(self.repo / "python.sh", '#!/bin/sh\nexec python3 "$@"\n')
        (self.repo / "android/play-upload.py").write_text(UPLOAD)
        (self.repo / "android/app.txt").write_text("the app")
        (self.repo / ".gitignore").write_text("build/\nlocal.properties\n")
        (self.repo / "android/local.properties").write_text(f"sdk.dir=/sdk\ncoach.server=https\\://{ADDRESS}\n")
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT")},
                    "HOME": str(self.tmp / "home"), "FAKES": str(self.fakes), "DOMAIN": "coach.other-place.example",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.tmp / "origin")], check=True, env=self.env)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", str(self.tmp / "origin"))
        self.commit()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def commit(self, push=True):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a change")
        if push:
            self.git("push", "-q", "origin", "HEAD:main")

    def publish(self):
        return subprocess.run([str(self.repo / "android/publish.sh")], env=self.env, capture_output=True, text=True, timeout=60)

    def uploads(self):
        file = self.fakes / "uploads"
        return [int(v) for v in file.read_text().split()] if file.exists() else []

    def ok(self):
        done = self.publish()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def refused(self, why):
        before = self.uploads()
        done = self.publish()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(why, done.stderr)
        self.assertEqual(self.uploads(), before)
        return done.stdout + done.stderr

    def test_the_bundle_goes_to_google_play(self):
        self.assertIn("\nPublished version 101\n", self.ok())  # the factory reads this line
        self.assertEqual(self.uploads(), [101])

    def test_one_that_broke_off_goes_on_with_the_same_version(self):
        (self.fakes / "google-down").touch()
        self.refused("nothing was released")
        (self.fakes / "google-down").unlink()
        self.assertIn("Going on with the bundle", self.ok())
        self.assertEqual(self.uploads(), [101])

    def test_a_new_commit_gets_a_build_of_its_own(self):
        (self.fakes / "google-down").touch()
        self.refused("nothing was released")
        (self.fakes / "google-down").unlink()
        (self.repo / "android/app.txt").write_text("the app, mended")
        self.commit()
        self.ok()
        self.assertEqual(self.uploads(), [102])

    def test_only_what_is_on_main_is_published(self):
        (self.repo / "android/New.kt").write_text("x")
        self.refused("uncommitted changes")
        self.commit(push=False)
        self.refused("isn't on main")

    def test_a_servers_address_in_the_app_stops_it_unsaid(self):
        for address in (ADDRESS, "coach.other-place.example"):
            with self.subTest(address=address):
                (self.repo / "android/app.txt").write_text(f"https://{address}/")
                self.commit()
                self.assertNotIn(address, self.refused("nothing was published"))

    def test_without_the_upload_key_nothing_is_built(self):
        self.key.unlink()
        self.assertNotIn("== App tests", self.refused("the key that signs uploads is missing"))

    def test_without_the_servers_address_it_cant_be_checked_for_it(self):
        del self.env["DOMAIN"]
        self.refused("has no DOMAIN")


if __name__ == "__main__":
    unittest.main()
