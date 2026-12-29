"""server/deploy/coach-deploy, the server's deploy from GitHub, run for real against a fake GitHub API, a fake docker and
a fake ntfy.

The fake docker "starts" the server by writing .running in the app folder; the fake health URL answers 401 (up)
once it is there, unless the code deployed has a BROKEN file (a commit whose server doesn't come up).
"""
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "coach-deploy"
REPO = "owner/health-coach"
OLD, NEW = "a" * 40, "b" * 40


class FakeGitHub:
    """main's head, each commit's check runs, and each commit's tarball (server/ files)."""

    def __init__(self, app_dir: Path):
        self.head = NEW
        self.checks: dict[str, list[dict]] = {}
        self.code: dict[str, dict[str, str]] = {}
        self.down = False
        self.app_dir = app_dir
        self.messages: list[dict] = []  # what ntfy was sent
        self.ntfy_down = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/health":
                    up = (fake.app_dir / ".running").exists() and not (fake.app_dir / "BROKEN").exists()
                    return self.answer(401 if up else 503, b"{}")
                if fake.down:
                    return self.answer(503, b"{}")
                prefix = f"/repos/{REPO}/"
                path = self.path[len(prefix):] if self.path.startswith(prefix) else ""
                if path == "commits/main":
                    commit = {"message": f"Commit {fake.head[:7]}\n\nMore detail."}
                    return self.answer(200, json.dumps({"sha": fake.head, "commit": commit}).encode())
                if path.startswith("commits/") and "/check-runs" in path:
                    sha = path.split("/")[1]
                    return self.answer(200, json.dumps({"check_runs": fake.checks.get(sha, [])}).encode())
                if path.startswith("tarball/") and path[8:] in fake.code:
                    return self.answer(200, fake.tarball(path[8:]))
                self.answer(404, b"{}")

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                if self.path != "/ntfy-topic" or fake.ntfy_down:
                    return self.answer(503, b"{}")
                fake.messages.append({"title": self.headers.get("Title"), "priority": self.headers.get("Priority"),
                                      "tags": self.headers.get("Tags"), "click": self.headers.get("Click"),
                                      "auth": self.headers.get("Authorization"), "body": body})
                self.answer(200, b"{}")

            def answer(self, status, body):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True).start()

    def tarball(self, sha: str) -> bytes:
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for name, text in self.code[sha].items():
                data = text.encode()
                info = tarfile.TarInfo(f"health-coach-{sha[:7]}/server/{name}")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return out.getvalue()

    def ci(self, sha: str, conclusion: str | None, app: str = "github-actions"):
        self.checks[sha] = [{"conclusion": conclusion, "app": {"slug": app}, "started_at": "2026-12-20T10:00:00Z"}]

    def close(self):
        self.http.shutdown()
        self.http.server_close()


def server_code(version: str, broken: bool = False) -> dict[str, str]:
    files = {"compose.yaml": "services: {}\n", "coach/server.py": f"# {version}\n", "tests/test_x.py": "",
             "cloud.sh": "", "deploy/coach-deploy": ""}
    if broken:
        files["BROKEN"] = ""
    return files


class DeployFixture(unittest.TestCase):
    """The server before a deploy: the old commit running, with its database and secrets; fake GitHub, docker, ntfy."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = self.tmp / "app"
        self.state = self.tmp / "state"
        (self.app / "coach").mkdir(parents=True)
        (self.app / "data").mkdir()
        (self.app / "coach/server.py").write_text("# old\n")
        (self.app / "compose.yaml").write_text("services: {}\n")
        (self.app / "REVISION").write_text(OLD + "\n")
        (self.app / "data/coach.db").write_text("the database")
        (self.app / ".env").write_text("OPENROUTER_API_KEY=secret\n")
        (self.app / ".running").write_text("")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        self.docker_log = self.tmp / "docker.log"
        (bin_dir / "docker").write_text(f'#!/bin/sh\necho "$@" >> {self.docker_log}\ntouch .running\n')
        (bin_dir / "docker").chmod(0o755)
        self.github = FakeGitHub(self.app)
        self.github.code[NEW] = server_code("new")
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "COACH_DEPLOY_CONF": "/nonexistent", "NTFY_CONF": "/nonexistent",
                    "REPO": REPO, "GITHUB_API": self.github.url, "APP_DIR": str(self.app),
                    "STATE_DIR": str(self.state), "HEALTH_URL": f"{self.github.url}/health", "HEALTH_WAIT": "4",
                    "CI_WAIT": "0", "CI_POLL": "1"}

    def tearDown(self):
        self.github.close()
        shutil.rmtree(self.tmp)

    def run_deploy(self, **env):
        return subprocess.run(["bash", str(SCRIPT)], env={**self.env, **env}, capture_output=True, text=True,
                              timeout=60)

    def status(self) -> str:
        return (self.state / "status").read_text().split(" ", 1)[1].strip()

    def docker_runs(self) -> int:
        return len(self.docker_log.read_text().splitlines()) if self.docker_log.exists() else 0



class DeployTests(DeployFixture):
    def test_a_commit_whose_ci_passed_is_deployed_and_data_and_secrets_stay(self):
        self.github.ci(NEW, "success")
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.app / "coach/server.py").read_text(), "# new\n")
        self.assertEqual((self.app / "REVISION").read_text().strip(), NEW)
        self.assertEqual((self.app / "data/coach.db").read_text(), "the database")
        self.assertEqual((self.app / ".env").read_text(), "OPENROUTER_API_KEY=secret\n")
        for not_copied in ("tests", "cloud.sh", "deploy"):
            self.assertFalse((self.app / not_copied).exists(), not_copied)
        self.assertEqual(self.docker_log.read_text().strip(), "compose up -d --build")
        self.assertEqual(self.status(), "deployed bbbbbbb")

    def test_the_commit_already_deployed_is_left_alone(self):
        self.github.ci(NEW, "success")
        self.run_deploy()
        self.run_deploy()
        self.assertEqual(self.docker_runs(), 1)

    def test_it_waits_while_ci_runs_and_deploys_once_ci_passes(self):
        self.github.ci(NEW, None)
        self.run_deploy()
        self.assertEqual(self.status(), "waiting for CI on bbbbbbb")
        self.assertEqual((self.app / "coach/server.py").read_text(), "# old\n")
        self.github.ci(NEW, "success")
        self.run_deploy()
        self.assertEqual(self.status(), "deployed bbbbbbb")

    def test_one_run_waits_for_ci_and_stays_with_its_commit_when_another_is_merged(self):
        # With merges closer together than CI takes, one that followed the newest would never deploy.
        self.github.ci(NEW, None)
        def meanwhile():
            self.github.head = "c" * 40
            self.github.ci("c" * 40, None)
            self.github.ci(NEW, "success")
        timer = threading.Timer(0.5, meanwhile)
        timer.start()
        self.addCleanup(timer.cancel)
        self.run_deploy(CI_WAIT="20")
        self.assertEqual(self.status(), "deployed bbbbbbb")
        self.run_deploy()
        self.assertEqual(self.status(), "waiting for CI on ccccccc")

    def test_ci_that_never_ends_is_left_for_the_next_run(self):
        self.github.ci(NEW, None)
        self.assertEqual(self.run_deploy(CI_WAIT="1").returncode, 0)
        self.assertEqual((self.status(), self.docker_runs()), ("waiting for CI on bbbbbbb", 0))

    def test_ci_that_fails_while_it_waits_is_not_deployed(self):
        self.github.ci(NEW, None)
        timer = threading.Timer(0.5, self.github.ci, (NEW, "failure"))
        timer.start()
        self.addCleanup(timer.cancel)
        self.run_deploy(CI_WAIT="20")
        self.assertEqual((self.status(), self.docker_runs()), ("CI failure on bbbbbbb: not deployed", 0))

    def test_a_commit_whose_ci_failed_is_never_deployed(self):
        self.github.ci(NEW, "failure")
        self.run_deploy()
        self.github.ci(NEW, "success")  # a re-run that passed is the next commit's business, not this one's
        self.run_deploy()
        self.assertEqual(self.status(), "CI failure on bbbbbbb: not deployed")
        self.assertEqual(self.docker_runs(), 0)

    def test_only_github_actions_own_check_counts(self):
        self.github.ci(NEW, "success", app="someone-elses-app")
        self.run_deploy()
        self.assertEqual(self.status(), "waiting for CI on bbbbbbb")
        self.assertEqual(self.docker_runs(), 0)

    def test_a_commit_that_doesnt_come_up_is_rolled_back_and_not_retried_at_once(self):
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        result = self.run_deploy()
        self.assertEqual(result.returncode, 1)
        self.assertEqual((self.app / "coach/server.py").read_text(), "# old\n")
        self.assertEqual((self.app / "REVISION").read_text().strip(), OLD)
        self.assertEqual((self.app / "data/coach.db").read_text(), "the database")
        self.assertEqual(self.status(), f"bbbbbbb didn't come up (attempt 1 of 3); put back {OLD}")
        self.run_deploy()
        self.assertEqual(self.docker_runs(), 2)  # the deploy and the roll-back; no retry within the hour

    def test_a_database_the_failed_commit_upgraded_is_put_back(self):
        # What the new server does before it fails: copies the database, then changes it.
        docker = self.tmp / "bin" / "docker"
        docker.write_text(docker.read_text() + 'if [ -f BROKEN ] && [ "$2" = up ]; then sleep 0.05; cp data/coach.db'
                          ' data/coach.db.before-circles; echo upgraded > data/coach.db; echo log > data/coach.db-wal; fi\n')
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        self.run_deploy()
        self.assertEqual((self.app / "data/coach.db").read_text(), "the database")
        self.assertEqual([p.name for p in (self.app / "data").iterdir()], ["coach.db"])
        self.assertEqual(self.docker_log.read_text().splitlines(),
                         ["compose up -d --build", "compose down", "compose up -d --build"])

    def test_if_the_server_cant_be_stopped_the_old_code_still_goes_back_and_the_database_isnt_touched(self):
        docker = self.tmp / "bin" / "docker"
        docker.write_text(docker.read_text() + '[ "$2" != down ] || exit 1\n'
                          'if [ -f BROKEN ]; then sleep 0.05; cp data/coach.db data/coach.db.before-circles; fi\n')
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        self.run_deploy()
        self.assertEqual((self.app / "coach/server.py").read_text(), "# old\n")
        self.assertTrue((self.app / "data/coach.db.before-circles").exists())
        self.assertIn("put back", self.status())

    def test_a_copy_an_earlier_deploy_left_is_not_put_back(self):
        copy = self.app / "data/coach.db.before-circles"
        copy.write_text("a week old")
        os.utime(copy, (time.time() - 60, time.time() - 60))
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        self.run_deploy()
        self.assertEqual((self.app / "data/coach.db").read_text(), "the database")

    def test_a_failed_commit_is_retried_after_an_hour_at_most_three_times(self):
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        for _ in range(4):
            self.run_deploy(RETRY_AFTER="0")
        self.assertEqual(self.docker_runs(), 6)
        self.assertIn("attempt 3 of 3", self.status())

    def test_a_new_commit_after_a_failed_one_is_deployed(self):
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        self.run_deploy()
        fixed = "c" * 40
        self.github.head = fixed
        self.github.code[fixed] = server_code("fixed")
        self.github.ci(fixed, "success")
        self.run_deploy()
        self.assertEqual(self.status(), "deployed ccccccc")
        self.assertEqual((self.app / "coach/server.py").read_text(), "# fixed\n")

    def test_github_out_of_reach_changes_nothing(self):
        self.github.down = True
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0)
        self.assertFalse((self.state / "status").exists())
        self.assertEqual(self.docker_runs(), 0)



class NtfyTests(DeployFixture):
    """With ntfy set up, every deploy and every failure to deploy sends one message; nothing else does."""

    def ntfy(self, **env):
        return self.run_deploy(NTFY_URL=f"{self.github.url}/ntfy-topic", NTFY_TOKEN="tk_secret", **env)

    def test_a_deploy_sends_one_message_naming_the_commit(self):
        self.github.ci(NEW, "success")
        self.ntfy()
        self.ntfy()
        self.assertEqual(self.github.messages, [{
            "title": "Coach deployed bbbbbbb", "priority": "default", "tags": "rocket",
            "click": f"https://github.com/{REPO}/commit/{NEW}", "auth": "Bearer tk_secret",
            "body": "Commit bbbbbbb"}])

    def test_a_commit_that_doesnt_come_up_sends_an_urgent_message(self):
        self.github.code[NEW] = server_code("new", broken=True)
        self.github.ci(NEW, "success")
        self.ntfy()
        [message] = self.github.messages
        self.assertEqual((message["title"], message["priority"], message["tags"]),
                         ("Coach deploy failed: bbbbbbb", "high", "warning"))
        self.assertEqual(message["body"], f"Commit bbbbbbb\nbbbbbbb didn't come up (attempt 1 of 3); put back {OLD}")

    def test_a_commit_whose_ci_failed_says_it_was_not_deployed(self):
        self.github.ci(NEW, "failure")
        self.ntfy()
        self.assertEqual([(m["title"], m["body"]) for m in self.github.messages],
                         [("Coach not deployed: bbbbbbb", "Commit bbbbbbb\nCI failure on bbbbbbb: not deployed")])

    def test_waiting_for_ci_sends_nothing(self):
        self.github.ci(NEW, None)
        self.ntfy()
        self.assertEqual(self.github.messages, [])

    def test_without_a_token_no_authorization_is_sent(self):
        self.github.ci(NEW, "success")
        self.run_deploy(NTFY_URL=f"{self.github.url}/ntfy-topic")
        self.assertIsNone(self.github.messages[0]["auth"])

    def test_notify_test_sends_one_message_and_deploys_nothing(self):
        self.github.ci(NEW, "success")
        result = subprocess.run(["bash", str(SCRIPT), "notify-test"], capture_output=True, text=True, timeout=30,
                                env={**self.env, "NTFY_URL": f"{self.github.url}/ntfy-topic"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(m["title"], m["click"]) for m in self.github.messages],
                         [("Coach deploys: ntfy works", f"https://github.com/{REPO}")])
        self.assertEqual(self.docker_runs(), 0)

    def test_the_ntfy_settings_file_is_read_from_the_state_folder(self):
        self.state.mkdir()
        (self.state / "ntfy").write_text(f"NTFY_URL='{self.github.url}/ntfy-topic'\nNTFY_TOKEN='tk_file'\n")
        self.github.ci(NEW, "success")
        self.run_deploy(NTFY_CONF="")
        self.assertEqual(self.github.messages[0]["auth"], "Bearer tk_file")

    def test_notify_test_fails_when_ntfy_is_out_of_reach(self):
        self.github.ntfy_down = True
        result = subprocess.run(["bash", str(SCRIPT), "notify-test"], capture_output=True, text=True, timeout=30,
                                env={**self.env, "NTFY_URL": f"{self.github.url}/ntfy-topic"})
        self.assertEqual(result.returncode, 1)

    def test_ntfy_out_of_reach_doesnt_stop_the_deploy(self):
        self.github.ntfy_down = True
        self.github.ci(NEW, "success")
        result = self.ntfy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.status(), "deployed bbbbbbb")


if __name__ == "__main__":
    unittest.main()
