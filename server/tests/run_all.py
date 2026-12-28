"""Runs every server test on a new database and on one upgraded from the newest older version, as CI does.

    python3 tests/run_all.py  # from server/

Each test file runs in its own process, side by side, because the tests mostly wait. Prints the output of the files
that failed; exits 1 if any did."""
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
DATABASES = {"new": "", "upgraded": "newest"}  # name -> COACH_TEST_UPGRADED
AT_ONCE = 2 * min(os.cpu_count() or 4, 6)


def run(database: str, module: str) -> tuple[str, str, float, subprocess.CompletedProcess]:
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-m", "unittest", f"tests.{module}"], cwd=SERVER, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env={**os.environ, "COACH_TEST_UPGRADED": DATABASES[database]})
    return database, module, time.monotonic() - started, done


def main() -> int:
    modules = sorted(p.stem for p in (SERVER / "tests").glob("test_*.py"))
    ran, failed, times = dict.fromkeys(DATABASES, 0), [], []
    started = time.monotonic()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for result in as_completed([pool.submit(run, d, m) for d in DATABASES for m in modules]):
            database, module, took, done = result.result()
            times.append((took, f"{module} ({database})"))
            count = re.search(r"^Ran (\d+) tests?", done.stdout, re.M)
            ran[database] += int(count[1]) if count else 0
            if done.returncode:
                failed.append(f"{module} ({database})")
                print(f"== FAILED: {failed[-1]}\n{done.stdout}", flush=True)
    for database, count in ran.items():
        print(f"{count} tests on the {database} database")
    print(f"{time.monotonic() - started:.0f} s; slowest: "
          + ", ".join(f"{name} {took:.0f} s" for took, name in sorted(times, reverse=True)[:3]))
    if failed:
        print("Failed: " + ", ".join(sorted(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
