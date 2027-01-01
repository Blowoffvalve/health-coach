"""The admin's own ntfy topic (#219): `server/cloud.sh set-admin-ntfy`, run for real against a folder that stands in for the server, and which
topic the server then uses."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coach.__main__ import push_client
from tests.test_publish_app import script

SERVER = Path(__file__).resolve().parent.parent
TOPIC = "https://ntfy.example/long-topic_1"
# Runs what it is sent in the stand-in folder. Docker is only written down.
SSH = """#!/bin/sh
for command; do :; done
printf '%s\\n' "$*" >> "$FAKES/log"
[ ! -e "$FAKES/server-down" ] || exit 255
sh -c "$(printf '%s' "$command" | sed "s#/srv/appdata/coach#$FAKES/coach#g")"
"""
DOCKER = """#!/bin/sh
echo "docker $*" >> "$FAKES/log"
"""


class SetAdminTopic(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "coach/coach").mkdir(parents=True)
        shutil.copy(SERVER / "coach/__main__.py", self.tmp / "coach/coach")
        shutil.copy(SERVER / "cloud.sh", self.tmp)
        self.settings = self.tmp / "coach/.env"
        self.settings.write_text("COACH_URL=https://c.example\nSIGN_IN_NTFY_URL=https://ntfy.example/deploys\nSIGN_IN_NTFY_TOKEN=\nHOSTING_USD=8\n")
        for name, text in (("ssh", SSH), ("docker", DOCKER), ("stty", "#!/bin/sh\n"), ("sleep", "#!/bin/sh\n")):
            script(self.tmp / "bin" / name, text)

    def run_it(self, typed):
        return subprocess.run(["sh", str(self.tmp / "cloud.sh"), "set-admin-ntfy"], input=typed, capture_output=True, text=True, timeout=30,
                              env={**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "FAKES": str(self.tmp), "DOMAIN": "c.example"})

    def test_it_saves_the_topic_restarts_and_sends_a_test_without_showing_it(self):
        for token in ("tk_1", ""):
            with self.subTest(token=token):
                done = self.run_it(f"{TOPIC}\n{token}\n")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.settings.read_text(),
                                 f"COACH_URL=https://c.example\nHOSTING_USD=8\nADMIN_NTFY_URL={TOPIC}\nADMIN_NTFY_TOKEN={token}\n")
                self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
                log = (self.tmp / "log").read_text()
                self.assertIn("docker compose up -d --force-recreate", log)
                self.assertIn("docker compose exec coach python -m coach ask-test", log)
                for secret in ("long-topic_1", "tk_1"):
                    self.assertNotIn(secret, done.stdout + done.stderr + log)

    def refused(self, why, typed=f"{TOPIC}\n\n"):
        before = self.settings.read_text()
        done = self.run_it(typed)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(why, done.stderr)
        self.assertNotIn("topic_1", done.stdout + done.stderr)
        self.assertEqual(self.settings.read_text(), before)

    def test_what_isnt_a_topics_address_is_refused(self):
        for url in ("", "topic_1", "http://ntfy.example/topic_1", "https://ntfy.example/", "https://ntfy.example/topic_1 x", "https://ntfy.example/topic_1$A"):
            with self.subTest(url):
                self.refused("isn't the https:// address", f"{url}\n\n")
        self.refused("a token has only", f"{TOPIC}\nto ken\n")

    def test_before_its_deploy_or_out_of_reach_nothing_changes(self):
        (self.tmp / "server-down").touch()
        self.refused("can't be reached")
        (self.tmp / "server-down").unlink()
        (self.tmp / "coach/coach/__main__.py").write_text("SIGN_IN_NTFY_URL")
        self.refused("deploy it first")


class WhichTopicTests(unittest.TestCase):
    def topic(self, **env):
        with mock.patch.dict(os.environ, env, clear=True):
            push, is_admins = push_client()
        return push and (push._url, push._token), is_admins

    def test_the_admins_own_and_until_it_is_set_the_deploys(self):
        before = {"SIGN_IN_NTFY_URL": "https://n/deploys", "SIGN_IN_NTFY_TOKEN": "old"}
        self.assertEqual(self.topic(), (None, False))
        self.assertEqual(self.topic(**before), (("https://n/deploys", "old"), False))
        self.assertEqual(self.topic(**before, ADMIN_NTFY_URL=""), (("https://n/deploys", "old"), False))
        self.assertEqual(self.topic(**before, ADMIN_NTFY_URL="https://n/admin"), (("https://n/admin", ""), True))


if __name__ == "__main__":
    unittest.main()
