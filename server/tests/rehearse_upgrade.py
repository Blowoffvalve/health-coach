"""Rehearses the upgrade to this checkout on a copy of a real database: nothing here writes to the file it is given.

    server/nas.sh copy-db ~/.config/coach/coach.db  # from the repo root: a copy of the NAS's database
    python3 server/tests/rehearse_upgrade.py ~/.config/coach/coach.db

Runs the code that made the database (from git: the single-user server's, the first circles server's,
the people server's, the web sign-in server's, the consent server's, the settings-change server's, the conditions server's, the Simple Home server's, the invitations server's, the medicines server's or the preferences server's) on one scratch copy and this checkout's on another, both with the clock stopped at the last upload, asks both every GET route and compares. Prints counts and which answers
differ, never what is in them. Exits 1 on a difference that isn't expected."""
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
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
SINGLE_USER = "31a1c1eaf106019e519a76703e898093b2580a9030d70e2ec302cd205442c0db"
FIRST_CIRCLES = "079cc38841ad3c47d459392ed4f38cc2cd83614a714d10ea37da1172692497d7"
PEOPLE = "96cc24b878e015937e6de5fc96834251a8aaa84de1c67366b119c399d976a578"
SIGN_IN = "2565739c809593fca465ee97b1f50fe11b4e07e5457a8f42ee4d820b731697fa"
SETTINGS_CHANGE = "7452ea8a4cecbcca02c9630a8579cad846158dfd7a4eee2cdbe9a41728e3b07f"
CONDITIONS = "08a78c7f33f119d6aae407e2021ce90c4379858f63d99b897a884cbf48904a6f"
SIMPLE_HOME = "5b252215ffda23bcf1bb1c4eecf843e6e73daaaa00da331d18396e8f37d3b506"
INVITATIONS = "61ee41dfe3b66f76d0776b54f9631a551abcfa932e926324e4112980a7031ffb"
MEDICINES = "a9611d2c9035a5887796fd327f8c93f5c311b9fcb01814385f20fa9fac70a7c8"
PREFERENCES = "92dce0f643d6a3db2fb71cd5ed4c9b9a0fea45adb03ca346771100a34bea5ba5"
CONSENT = "2a1413aa7ebce24f70c2914b4a77b750298d6ed96293d22d93d863b59a1e1333"
RENAMED = {"sample": "health_record", "budget_setting": "calorie_budget", "recalibration": "burn_correction",
           "reminder": "to_do", "profile": "body_profile", "sleep_setting": "sleep_schedule",
           "rise_declined": "glucose_rise_dismissed"}
SAME = ("meal_window", "walk_time", "meal", "weight", "bug_report")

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


def count(db, table, where="1"):
    return db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]


def ask(code: Path, db: Path, at: str) -> dict:
    out = subprocess.run([sys.executable, "-c", ASK, str(db), at, "20"], cwd=code, capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(code)})
    if out.returncode:
        sys.exit(f"{code}: {out.stderr[-1500:]}")
    return json.loads(out.stdout)


def main(source: Path) -> int:
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        old_file, new_file = tmp / "old.db", tmp / "new.db"
        for copy in (old_file, new_file):
            shutil.copy(source, copy)
        old = sqlite3.connect(old_file)
        version = old.execute("PRAGMA user_version").fetchone()[0]
        single_user, people, sign_in = version == 0, version >= 3, version >= 5
        archive = subprocess.run(["git", "archive", SINGLE_USER if single_user else PREFERENCES if version >= 19 else MEDICINES if version >= 17 else INVITATIONS if version >= 15 else SIMPLE_HOME if version >= 13 else CONDITIONS if version >= 11 else SETTINGS_CHANGE if version >= 9 else CONSENT if version >= 7 else SIGN_IN if sign_in else PEOPLE if people else FIRST_CIRCLES, "coach"], cwd=SERVER,
                                 capture_output=True, check=True)
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(tmp / "old", filter="data")
        tokens = "phone" if people else "app_token"
        renamed = {tokens: "phone", "one_time_code" if sign_in else "pairing_code": "one_time_code", **(RENAMED if single_user else {n: n for n in RENAMED.values()})}
        counts = {t: count(old, t) for t in (*renamed, *SAME)}
        if single_user:
            at = dict(old.execute("SELECT name, value FROM phone_state"))["last_upload"]
            kept_back = count(old, "quiet", "key NOT IN (SELECT key FROM notification WHERE key IS NOT NULL)")
            messages = {"sent": count(old, "notification"), "kept back": kept_back}
        else:
            at = old.execute("SELECT last_upload_at FROM circle").fetchone()[0]
            messages = {"sent": count(old, "notification", "status = 'sent'"),
                        "kept back": count(old, "notification", "status <> 'sent'")}
        full = count(old, tokens, "read_only = 0" + (" AND revoked_at IS NULL" if people else ""))
        old.close()

        started = time.monotonic()
        after = ask(SERVER, new_file, at)
        took = time.monotonic() - started
        new = sqlite3.connect(new_file)
        print(f"{source.stat().st_size / 1e6:.0f} MB; upgraded and answered every route in {took:.1f} s")
        print(f"{'was':<16}{'rows':>8}   {'is':<24}{'rows':>8}")
        expected = {t: (renamed.get(t, t), n) for t, n in counts.items()}
        # The rehearsal pairs once. From the single-user server, a weight held only in the profile and the birth-year
        # question are each one row more.
        extra = {tokens: 1, **({"to_do": count(new, "to_do", "id = 'admin-sign-in'")} if people and not sign_in else {}), **({"weight": count(new, "weight", "id = 'from-profile'"),
                                     "reminder": count(new, "to_do", "id = 'confirm-birth-year'")} if single_user else {})}
        for table, (now, n) in expected.items():
            got = count(new, now, "id <> 'new-medication'" if now == "to_do" else "1")
            ok = got == n + extra.get(table, 0)
            print(f"{table:<16}{n:>8}   {now:<24}{got:>8}{'' if got == n else ' (expected)' if ok else '  WRONG'}")
            problems += [] if ok else [table]
        for label, status in (("sent", "status = 'sent'"), ("kept back", "status <> 'sent'")):
            got, n = count(new, "notification", status), messages[label]
            print(f"{'messages':<16}{n:>8}   {'notification, ' + label:<24}{got:>8}{'' if got == n else '  WRONG'}")
            problems += [] if got == n else [label]
        # The upgrade keeps one phone of several; then the rehearsal's own takes its place.
        print(f"phones that could sign in: {full} before; the upgrade keeps the first")
        if count(new, "phone", "read_only = 0 AND revoked_at IS NULL") != 1:
            problems.append("phone")
        if new.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or new.execute("PRAGMA foreign_key_check").fetchone():
            problems.append("integrity")
        new.close()

        before = ask(tmp / "old", old_file, at)
        same = 0
        for path in before:
            a, b = before[path], after[path]
            if single_user and path == "/reminders":
                b[1]["reminders"] = [r for r in b[1]["reminders"] if r["id"] != "confirm-birth-year"]
            if path == "/reminders" and not sign_in:
                b[1]["reminders"] = [r for r in b[1]["reminders"] if r["id"] != "admin-sign-in"]
            if path == "/bugs" and not sign_in:
                b[1].pop("public")
            # Every older circle that has agreed is told once about medicine reminders.
            if path == "/reminders":
                b[1]["reminders"] = [r for r in b[1]["reminders"] if r["id"] != "new-medication"]
            if single_user and path.startswith("/weights"):
                b[1]["weights"] = [w for w in b[1]["weights"] if w["id"] != "from-profile"]
            if a == b:
                same += 1
            else:
                problems.append(path)
        print(f"answers: {same} of {len(before)} routes and days the same")
    print("DIFFERENT: " + ", ".join(problems) if problems else "Nothing lost, nothing changed.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])) if len(sys.argv) == 2 else __doc__)
