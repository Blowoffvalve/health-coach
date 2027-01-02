"""Rehearses the upgrade to this checkout on a copy of a real database: nothing here writes to the file it is given.

    server/cloud.sh copy-db ~/.config/coach/coach.db  # from the repo root: a copy of the server's database
    python3 server/tests/rehearse_upgrade.py ~/.config/coach/coach.db

Runs the code that made the database (from git) on one scratch copy and this checkout's on another, both with the clock stopped
at the last upload, asks both every GET route and compares. Prints counts and which answers differ, never what is in them.
Delete the copy afterwards. Exits 1 on a difference that isn't expected."""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
# The last commit on `main` with each older version there is a step from, by the version it left a database at. One goes when
# its step does (`coach/upgrade.py`).
MADE_BY = {24: "168d956229a3026a933f847dd5a089f36147e486420759ff2d93ed74effbd410",  # the turning-off server
           26: "99a5ca06367e8fed62f9e5aa9298ff1f6eeaf34d388ce6643161358718718274",  # the ladder server
           28: "66bf655bffaa410247f0da3832beb1bc3dfd5109df662ce24e4e381647b693fb",  # the one that could change a medicine's times
           30: "8c6323d9b1582109a940dc85a9c49b833c2a695bf0e1e032310d653d67c1aebb",  # the one with first up
           32: "c78630f5dc0ddf2dd15b76ec55320ad22940f68e808b41d144751e11707cb4ec",  # the one with blood pressure
           34: "99d9653610a6049c101d5cb00a726f62656b4284c47dd9f732add29d8a091e01",  # the one with reminders to measure it
           36: "26fc6626af03aa26424488b6da74c26c1efc36dd9c587d6e35d633b479314052",  # the one that says what measured each record
           38: "66bbb68c3451b0bb2154ea2eac49bcfac61cb02814e50f4e2b283d0f4fc21a4b",  # the one that keeps what phones report
           40: "493721c3879db8391de692b6994cf644b4fd0b354ae1638fe193415047d6e6b6",  # the one that reminds when a device stops sending
           42: "55ea4cc8007b6d3a84ccd58f29002be26bcf130be8172b9856451a89122cda12",  # the one that keeps days with a reason
           44: "5e91c63ec4af7310dab00b21e0d89a6c895a793ee91daf212f179a9ee5ea702f",  # the one that takes readings said aloud
           46: "495eda9f94392a97286676ed0c0263e0e9f2ef7c827e35ac2ec0e0b1c14b88a7",  # the one with the guided setup
           48: "e22e582142b9572b9e65ca9c43345f2410ef7fecb354e57903a36a5f045db4ff",  # the one that puts measuring off until the evening
           50: "b30476394844ca110943f6320003de35f04a71722e0cbcab2a074602d917d1b3",  # the one whose caregivers confirm their time zone
           52: "6378d3b3c4eed7b406f30956ac149e8ebd1732447b7e4641ba2f293d45700d27",  # the one that numbers a phone's reports
           54: "ce934cf26f52cebd5e25c987b1ed4cdfd3cf03a3e764a6a3d333000ad1e6a02e",  # the one that tells of an offline phone
           56: "41953664fb97f3d104780788a159911eca1f96e95d9cd36817cf549ffacc2368",  # the one that tells of notifications that are off
           58: "66f6c33699a97b9b9b926d4e0df30fba27a88db532130ccd2e6e3f23dd96b3ec",  # the one that tells the admin through ntfy only
           62: "d0e1be1468f5e20bae55e8aeb85724a3cd7cc09557a5987ca1c6b3ac20e7517b"}  # the one with a choice of the alarm's full screen

# Chores for running the server, which are no to-dos since #219: the upgrade removes the open ones, and messages about them that no phone has had.
CHORES = ("running-costs-%", "back-up-signing-key", "back-up-app-key", "missed-meal-review")

# Run in each version's own process: opens the database named, answers every route as JSON.
ASK = """
import json, sys
from datetime import datetime, timedelta
from pathlib import Path
from coach.server import Coach
db, at, days = Path(sys.argv[1]), datetime.fromisoformat(sys.argv[2]), int(sys.argv[3])
coach = Coach(db, clock=lambda: at)
code = coach.new_pairing_code()
token = coach.handle("POST", "/pair", {}, json.dumps({"code": code}).encode())[1]["token"]
paths = ["/today", "/status", "/meals/recent", "/weights?days=366", "/reminders", "/rises", "/bugs", "/profile",
         "/settings/budget", "/settings/meal-windows", "/settings/walk-times", "/settings/sleep"]
paths += [f"/samples?type={t}" for t in ("steps", "heart_rate", "resting_heart_rate", "hrv", "sleep", "exercise",
                                         "calories_burned", "blood_glucose")]
for n in range(days):
    day = (at - timedelta(days=n)).date()
    paths += [f"/meals?date={day}", f"/notifications?date={day}"]
out = {p: coach.handle("GET", p, {"Authorization": f"Bearer {token}"}, b"") for p in paths}
coach.close()
json.dump(out, sys.stdout)
"""


def counts(path: Path) -> dict[str, int]:
    """How many rows each table has."""
    with closing(sqlite3.connect(path)) as db:
        names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        return {n: db.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names}


def ask(code: Path, db: Path, at: str) -> dict:
    out = subprocess.run([sys.executable, "-c", ASK, str(db), at, "20"], cwd=code, capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(code)})
    if out.returncode:
        sys.exit(f"{code}: {out.stderr[-1500:]}")
    return json.loads(out.stdout)


def is_kept(old, new) -> bool:
    """Whether an answer still says all it did; it may say more."""
    if isinstance(old, dict) and isinstance(new, dict):
        return all(key in new and is_kept(value, new[key]) for key, value in old.items())
    if isinstance(old, list) and isinstance(new, list):
        return len(old) == len(new) and all(map(is_kept, old, new))
    return old == new


def main(source: Path) -> int:
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        old_file, new_file = tmp / "old.db", tmp / "new.db"
        for copy in (old_file, new_file):
            shutil.copy(source, copy)
        with closing(sqlite3.connect(old_file)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            # An odd one was upgraded but not wiped yet: the same tables as the next.
            made_by = MADE_BY.get(version + version % 2)
            if made_by is None:
                sys.exit(f"the database is version {version}; this rehearses the upgrade from {', '.join(map(str, MADE_BY))}")
            at = db.execute("SELECT last_upload_at FROM circle ORDER BY id").fetchone()[0]
            # Gone from the old one too, so that only what shouldn't have changed is compared.
            for chore in CHORES:
                db.execute("DELETE FROM to_do WHERE id LIKE ? AND done_utc IS NULL", (chore,))
                db.execute("DELETE FROM notification WHERE key LIKE ? AND delivered_utc IS NULL", (f"reminder:{chore}",))
            db.commit()
        if at is None:
            sys.exit("the first circle's phone has sent nothing yet: there is nothing to compare")
        archive = subprocess.run(["git", "archive", made_by, "coach"], cwd=SERVER, capture_output=True, check=True)
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(tmp / "old", filter="data")

        # Each opens its file, pairs a phone and answers, so whatever that adds is in both.
        before = ask(tmp / "old", old_file, at)
        started = time.monotonic()
        after = ask(SERVER, new_file, at)
        print(f"{source.stat().st_size / 1e6:.0f} MB, version {version}; upgraded and answered every route in {time.monotonic() - started:.1f} s")
        was, now = counts(old_file), counts(new_file)
        for table in sorted(was | now):
            old, new = was.get(table), now.get(table)
            ok = old == new or old is None
            print(f"{table:<24}{'new' if old is None else old:>8}{'gone' if new is None else new:>8}{'' if ok else '  WRONG'}")
            problems += [] if ok else [table]
        with closing(sqlite3.connect(new_file)) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
                problems.append("integrity")
        different = [path for path in before if not is_kept(before[path], after[path])]
        print(f"answers: {len(before) - len(different)} of {len(before)} routes and days the same")
        problems += different
    print("DIFFERENT: " + ", ".join(problems) if problems else "Nothing lost, nothing changed.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])) if len(sys.argv) == 2 else __doc__)
