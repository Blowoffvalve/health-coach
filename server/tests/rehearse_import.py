"""Rehearses moving a circle to the public server (#118) on copies: nothing here writes to the files it is given.

    server/nas.sh copy-db ~/.config/coach/nas.db      # from the repo root: a copy of each server's database
    server/cloud.sh copy-db ~/.config/coach/cloud.db
    python3 server/tests/rehearse_import.py ~/.config/coach/nas.db ~/.config/coach/cloud.db

Imports the first into a scratch copy of the second with this checkout's code, then compares row counts, what the GET routes
answer over 20 days (the clock stopped at the last upload), and every other circle's rows. Prints counts and names of tables and
routes, never what is in them. Delete both copies afterwards. Exits 1 on a difference that isn't expected."""
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
# Run as a script, from anywhere.
sys.path.insert(0, str(SERVER))
from coach import consent, import_circle, schema  # noqa: E402
from coach.server import Coach  # noqa: E402
from tests.rehearse_upgrade import ask  # noqa: E402

# Fields that say something about the server rather than the circle, by route: message ids are new, every message counts as delivered.
ITS_OWN = {"/notifications": {"id", "delivered"}}


def without(answer, names):
    if isinstance(answer, dict):
        return {k: without(v, names) for k, v in answer.items() if k not in names}
    return [without(v, names) for v in answer] if isinstance(answer, list) else answer


def others(path: Path, circle: int, owner: int) -> dict:
    """The rows of everyone but this circle and its owner."""
    with closing(sqlite3.connect(path)) as db:
        found = {t: db.execute(f"SELECT * FROM {t} WHERE {c} <> ? ORDER BY rowid", ({"circle_id": circle, "person_id": owner}[c],))
                 .fetchall() for t, c in schema.SCOPE.items()}
        for table, mine in (("person", owner), ("circle", circle)):
            found[table] = db.execute(f"SELECT * FROM {table} WHERE id <> ? ORDER BY id", (mine,)).fetchall()
        return {**found, **{t: db.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()
                            for t in schema.TABLES if t not in found}}


def main(source: Path, target: Path) -> int:
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        nas, cloud = Path(tmp) / "nas.db", Path(tmp) / "cloud.db"
        shutil.copy(source, nas)
        shutil.copy(target, cloud)
        with closing(sqlite3.connect(nas)) as db:
            at = db.execute("SELECT last_upload_at FROM circle").fetchone()[0]
        coach = Coach(cloud, clock=lambda: datetime.now(timezone.utc))
        try:
            owner = coach.store.admin()
            circle = coach.store.own_circle(owner)
            if circle != coach.store.circles()[0][0]:
                sys.exit("the admin's circle isn't the server's first, whose phone `ask` pairs")
            before = others(cloud, circle, owner)
            dry = import_circle.import_circle(coach.store, nas, coach.clock(), dry_run=True)
            started = coach.timer()
            counts = import_circle.import_circle(coach.store, nas, coach.clock())
            print(f"imported in {coach.timer() - started:.1f} s; the server can't write meanwhile")
            if dry != counts:
                problems.append("dry run")
            changed = [t for t, rows in others(cloud, circle, owner).items() if rows != before[t]]
            print(f"other circles: {'CHANGED in ' + ', '.join(changed) if changed else 'unchanged'}")
            problems += changed
            print(f"{'table':<24}{'NAS':>8}{'here':>8}")
            for table, n in counts.items():
                whose = {"circle_id": circle, "person_id": owner}[schema.SCOPE[table]]
                got = coach.store.read(f"SELECT COUNT(*) FROM {table} WHERE {schema.SCOPE[table]} = ?", (whose,))[0][0]
                # These keep the rows the new server had of its own.
                ok = got == n or table in ("to_do", "settings_change", "notification", "consent", "bug_report") and got > n
                print(f"{table:<24}{n:>8}{got:>8}{'' if got == n else '  (its own too)' if ok else '  WRONG'}")
                problems += [] if ok else [table]
            if coach.store.read("PRAGMA foreign_key_check") or coach.store.read("PRAGMA integrity_check") != [("ok",)]:
                problems.append("integrity")
            # The answers the phone will give, as far as the NAS's owner had given them, so the routes answer.
            data = coach.circle(circle).data
            with closing(sqlite3.connect(nas)) as db:
                said = dict(db.execute("SELECT asked_about, agreed AND withdrawn_at IS NULL FROM consent ORDER BY id"))
            for about, agreed in said.items():
                data.record_consent(about, bool(agreed), consent.VERSIONS[about], "rehearsal", coach.clock())
        finally:
            coach.close()
        was, now_is = ask(SERVER, nas, at), ask(SERVER, cloud, at)
        same = 0
        for path in was:
            route = path.split("?")[0]
            a, b = (without(x[path], ITS_OWN.get(route, ())) for x in (was, now_is))
            if a == b:
                same += 1
            else:
                problems.append(path)
        print(f"answers: {same} of {len(was)} routes and days the same")
    print("DIFFERENT: " + ", ".join(problems) if problems else "Everything came over, nothing else changed.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*map(Path, sys.argv[1:])) if len(sys.argv) == 3 else __doc__)
