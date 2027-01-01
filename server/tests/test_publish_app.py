"""server/cloud.sh publish-app and release-app, run for real in a small checkout with a fake Android build, against the coach
server's own commands and a fake GitHub (`gh`)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
ANDROID = SERVER.parent / "android"
KEY = "a1" * 32
ADDRESS = "coach.secret-place.example"

# Each build is a version higher than the last, and holds what is in android/app.txt.
BUILD = """#!/usr/bin/env python3
import json, pathlib, zipfile
android = pathlib.Path(__file__).resolve().parent
out = android / "coach/build/outputs/apk/release"
out.mkdir(parents=True, exist_ok=True)
meta = out / "output-metadata.json"
version = json.loads(meta.read_text())["elements"][0]["versionCode"] + 1 if meta.exists() else 101
meta.write_text(json.dumps({"elements": [{"versionCode": version, "versionName": "0.5"}]}))
with zipfile.ZipFile(out / "coach-release.apk", "w", zipfile.ZIP_DEFLATED) as apk:
    apk.writestr("classes.dex", f"{version} " + (android / "app.txt").read_text())
"""
# Runs the coach command on this computer, with the server's /data in $DATA.
SSH = """#!/usr/bin/env python3
import os, re, shlex, subprocess, sys
if os.path.exists(os.environ["FAKES"] + "/server-down"):
    sys.exit(255)
args = shlex.split(re.search(r"python -m coach (.*)", sys.argv[-1])[1].replace("/data/", os.environ["DATA"] + "/"))
sys.exit(subprocess.run([sys.executable, "-m", "coach", *args], cwd=os.environ["SERVER"]).returncode)
"""
RSYNC = """#!/bin/sh
for a; do from=$to to=$a; done
cp "$from" "$DATA/${to##*/}"
"""
# gh release view|create|upload|edit|list|delete, and gh auth status. Its Releases are in releases.json.
GH = """#!/usr/bin/env python3
import json, os, pathlib, sys
fakes = pathlib.Path(os.environ["FAKES"])
if sys.argv[1] == "auth":
    sys.exit((fakes / "signed-out").exists())
do, args = sys.argv[2], sys.argv[3:]
if (fakes / f"no-{do}").exists():
    sys.exit("HTTP 502")
file = fakes / "releases.json"
releases = json.loads(file.read_text()) if file.exists() else {}
option = lambda name: args[args.index(name) + 1]
assert option("-R") == "Blowoffvalve/health-coach"
tag = args[0]
if do == "list":
    print("\\n".join(t for t, r in releases.items() if r["draft"]))
elif do == "create":
    assert tag not in releases and "--draft" in args
    releases[tag] = {"draft": True, "commit": option("--target"), "notes": sys.stdin.read(), "apk": None}
elif tag not in releases:
    sys.exit("release not found")
elif do == "view":
    print("draft" if releases[tag]["draft"] else "public", *(["coach.apk"] if releases[tag]["apk"] else []))
elif do == "upload":
    assert releases[tag]["draft"] and pathlib.Path(args[1]).name == "coach.apk"
    releases[tag]["apk"] = pathlib.Path(args[1]).read_bytes().hex()
elif do == "edit":
    assert "--draft=false" in args and "--latest" in args
    releases[tag]["draft"] = False
elif do == "delete":
    del releases[tag]
file.write_text(json.dumps(releases))
"""


def script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class PublishApp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo, self.data, self.fakes = self.tmp / "repo", self.tmp / "data", self.tmp / "fakes"
        for folder in (self.repo / "server", self.data, self.fakes, self.tmp / "home"):
            folder.mkdir(parents=True)
        shutil.copy(SERVER / "cloud.sh", self.repo / "server")
        script(self.repo / "android/build.sh", BUILD)
        shutil.copy(ANDROID / "find-addresses.py", self.repo / "android")
        script(self.repo / "android/sign-release.sh", '#!/bin/sh\n[ ! -e "$FAKES/no-key" ] || exit 1\n[ -f "$2" ] && touch "$FAKES/signed"\n')
        (self.repo / "android/app.txt").write_text("the app")
        (self.repo / ".gitignore").write_text("build/\nlocal.properties\n")
        script(self.tmp / "sdk/build-tools/36.0.0/apksigner", f"#!/bin/sh\necho 'Signer #1 certificate SHA-256 digest: {KEY}'\n")
        self.properties = self.repo / "android/local.properties"
        self.properties.write_text(f"sdk.dir={self.tmp}/sdk\ncoach.server=https\\://{ADDRESS}\n")
        for name, text in (("ssh", SSH), ("rsync", RSYNC), ("gh", GH)):
            script(self.tmp / "bin" / name, text)
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT")},
                    "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "HOME": str(self.tmp / "home"), "SERVER": str(SERVER),
                    "FAKES": str(self.fakes), "DATA": str(self.data), "COACH_DB": str(self.data / "coach.db"),
                    "DOMAIN": "coach.other-place.example",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        self.env.pop("GITHUB_REPO", None)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.tmp / "origin")], check=True, env=self.env)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", str(self.tmp / "origin"))
        self.commit()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, push=True):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a change")
        if push:
            self.git("push", "-q", "origin", "HEAD:main")

    def cloud(self, *args):
        return subprocess.run(["sh", str(self.repo / "server/cloud.sh"), *args], env=self.env, capture_output=True, text=True, timeout=60)

    def ok(self, *args):
        done = self.cloud(*args)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def refused(self, why, *args):
        done = self.cloud(*(args or ("publish-app",)))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(why, done.stderr)
        return done

    def releases(self):
        file = self.fakes / "releases.json"
        return json.loads(file.read_text()) if file.exists() else {}

    def on_server(self, name="latest"):
        file = self.data / f"app/{name}.json"
        return json.loads(file.read_text()) if file.exists() else None

    def assert_nothing_published(self):
        self.assertEqual((self.releases(), self.on_server()), ({}, None))


class PublishTests(PublishApp):
    def test_it_is_signed_for_phones_with_the_old_key_too(self):
        self.ok("publish-app")
        self.assertTrue((self.fakes / "signed").exists())

    def test_nothing_is_published_if_it_cant_be_signed(self):
        (self.fakes / "no-key").touch()
        self.assertNotEqual(self.cloud("publish-app").returncode, 0)
        self.assert_nothing_published()

    def test_both_places_get_the_same_file(self):
        self.assertIn("Published version 101 (0.5).", self.ok("publish-app").stdout)
        release = self.releases()["v101"]
        apk = bytes.fromhex(release["apk"])
        sha256 = hashlib.sha256(apk).hexdigest()
        self.assertEqual(self.on_server()["sha256"], sha256)
        self.assertEqual((self.data / "app/101.apk").read_bytes(), apk)
        self.assertFalse(release["draft"])
        self.assertEqual(release["commit"], self.git("rev-parse", "HEAD"))
        self.assertIn(sha256, release["notes"])
        self.assertIn(KEY, release["notes"])

    def test_the_next_time_is_a_new_build(self):
        self.ok("publish-app")
        self.ok("publish-app")
        self.assertEqual(list(self.releases()), ["v101", "v102"])

    def test_uncommitted_changes_are_refused(self):
        (self.repo / "android/app.txt").write_text("changed")
        self.refused("uncommitted changes")
        self.git("checkout", "-q", ".")
        (self.repo / "android/New.kt").write_text("built in too")
        self.refused("uncommitted changes")
        self.assert_nothing_published()

    def test_a_commit_that_isnt_on_main_is_refused(self):
        (self.repo / "android/app.txt").write_text("changed")
        self.commit(push=False)
        self.refused("isn't on main")
        self.assert_nothing_published()

    def test_an_older_commit_of_main_can_be_published(self):
        old = self.git("rev-parse", "HEAD")
        (self.repo / "android/app.txt").write_text("changed")
        self.commit()
        self.git("switch", "-q", "--detach", old)
        self.ok("publish-app")
        self.assertEqual(self.releases()["v101"]["commit"], old)

    def test_without_github_nothing_is_published(self):
        (self.fakes / "signed-out").touch()
        self.refused("gh auth login")
        self.assert_nothing_published()

    def test_an_apk_with_an_address_is_refused_without_printing_it(self):
        for address in (ADDRESS, self.env["DOMAIN"]):
            (self.repo / "android/app.txt").write_text(f"connects to https://{address}/ by itself")
            self.commit()
            done = self.refused("nothing was published")
            self.assertIn("classes.dex contains an address", done.stderr)
            self.assertNotIn(address, done.stdout + done.stderr)
        self.assert_nothing_published()

    def test_local_properties_needs_no_server(self):
        self.properties.write_text(f"sdk.dir={self.tmp}/sdk\n")
        self.ok("publish-app")


class BrokenOffTests(PublishApp):
    def test_when_the_server_fails_github_isnt_tried_and_the_next_run_finishes(self):
        (self.fakes / "server-down").touch()
        self.refused("the upload to the coach server failed")
        self.assert_nothing_published()
        (self.fakes / "server-down").unlink()
        self.ok("publish-app")
        self.assertEqual((list(self.releases()), self.on_server()["version_code"]), (["v101"], 101))

    def test_when_github_fails_at_any_step_the_next_run_finishes_with_the_same_build(self):
        for version, step in enumerate(("view", "create", "upload", "edit"), 101):
            with self.subTest(step):
                (self.fakes / f"no-{step}").touch()
                self.refused(f"the coach server has version {version}, but the upload to GitHub failed")
                self.assertEqual(self.on_server()["version_code"], version)
                (self.fakes / f"no-{step}").unlink()
                self.assertIn(f"Published version {version} ", self.ok("publish-app").stdout)
                release = self.releases()[f"v{version}"]
                self.assertFalse(release["draft"])
                self.assertEqual(hashlib.sha256(bytes.fromhex(release["apk"])).hexdigest(), self.on_server()["sha256"])

    def test_another_commit_gets_a_build_of_its_own(self):
        (self.fakes / "no-create").touch()
        self.refused("GitHub failed")
        (self.fakes / "no-create").unlink()
        (self.repo / "android/app.txt").write_text("changed")
        self.commit()
        self.ok("publish-app")
        self.assertEqual({t: r["commit"] for t, r in self.releases().items()}, {"v102": self.git("rev-parse", "HEAD")})


class TrialTests(PublishApp):
    def test_a_trial_is_a_draft_until_it_is_released(self):
        self.ok("publish-app", "--trial")
        self.ok("publish-app", "--trial")
        self.assertEqual([r["draft"] for r in self.releases().values()], [True, True])
        self.assertIsNone(self.on_server())
        self.ok("release-app", "102")
        # The older trial goes, as it does on the server.
        self.assertEqual({t: r["draft"] for t, r in self.releases().items()}, {"v102": False})
        self.assertEqual(self.on_server()["version_code"], 102)

    def test_a_release_that_github_missed_can_be_repeated(self):
        self.ok("publish-app", "--trial")
        (self.fakes / "no-edit").touch()
        self.refused("couldn't be made public", "release-app", "101")
        self.assertEqual(self.on_server()["version_code"], 101)
        (self.fakes / "no-edit").unlink()
        self.ok("release-app", "101")
        self.assertFalse(self.releases()["v101"]["draft"])

    def test_a_trial_from_before_github_releases_goes_to_phones_only(self):
        self.ok("publish-app", "--trial")
        (self.fakes / "releases.json").unlink()
        self.assertIn("no GitHub Release", self.ok("release-app", "101").stderr)
        self.assertEqual((self.releases(), self.on_server()["version_code"]), ({}, 101))


class AddressTests(unittest.TestCase):
    def check(self, content: bytes, properties: str, *addresses: str):
        with tempfile.TemporaryDirectory() as tmp:
            apk, settings = Path(tmp, "a.apk"), Path(tmp, "local.properties")
            settings.write_text(properties)
            with zipfile.ZipFile(apk, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("res/x.xml", content)
            return subprocess.run([sys.executable, str(ANDROID / "find-addresses.py"), str(apk), str(settings), *addresses],
                                  capture_output=True, text=True)

    def test_each_address_is_looked_for(self):
        for content, properties in ((b"x my-nas y", "coach.cleartextHosts=other, my-nas"),
                                    (b"x 100.64.1.2:9 y", "coach.server=http\\://100.64.1.2\\:8765"),
                                    (b"x Coach.Example.org y", "coach.server = https://coach.example.org/"),
                                    ("coach.example.org".encode("utf-16-le"), "anything.else=https://coach.example.org")):
            with self.subTest(properties):
                done = self.check(content, properties)
                self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(self.check(b"x coach.example.org y", "", "coach.example.org").returncode, 1)

    def test_the_rest_is_fine(self):
        for content, properties in ((b"https", "coach.server=https://coach.example.org"), (b"/opt/sdk", "sdk.dir=/opt/sdk"),
                                    (b"localhost", "coach.server=http://localhost:8765"), (b"my-nas", "#coach.server=http://my-nas")):
            with self.subTest(properties):
                self.assertEqual(self.check(content, properties, "", "").returncode, 0)


if __name__ == "__main__":
    unittest.main()
