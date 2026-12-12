"""python -m coach serve | pair-code [--read-only] | notify-test

pair-code --read-only: a code that pairs a token which can only read (GET), for looking at the data from the Mac.

Settings come from the environment:
  COACH_HOST  address to listen on: the NAS's Tailscale IP, so nothing else can reach it (required for serve)
  COACH_PORT  default 8765
  COACH_DB    default /data/coach.db
  OPENROUTER_API_KEY  the meal-estimate model's key; lives only on the NAS. Without it, meal logging answers 503.
  OPENROUTER_MODEL    a vision model with zero-data-retention endpoints; default in coach/openrouter.py
"""
import errno
import os
import sys
import threading
import time
from pathlib import Path

from coach.openrouter import DEFAULT_MODEL, OpenRouter
from coach.server import PAIRING_CODE_LIFETIME, Coach, make_http_server

# How often the scheduler runs the coach engine (uploads of samples run it too).
TICK_EVERY = 60
# How often the calendars the user added in the app are read.
POLL_EVERY = 15 * 60


def scheduler(coach: Coach) -> None:
    while True:
        time.sleep(TICK_EVERY)
        try:
            coach.tick()
        except Exception as e:
            # Keep the scheduler alive; the next tick tries again.
            print(f"engine tick failed: {e!r}", flush=True)


def poller(coach: Coach) -> None:
    while True:
        try:
            coach.poll_calendars()
        except Exception as e:
            print(f"calendar poll failed: {e!r}", flush=True)
        time.sleep(POLL_EVERY)


def model_client():
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        return None
    return OpenRouter(api_key=key, model=os.environ.get("OPENROUTER_MODEL", "").strip() or DEFAULT_MODEL)


def serve(coach: Coach) -> None:
    host = os.environ.get("COACH_HOST")
    if not host:
        sys.exit("COACH_HOST must be the NAS's Tailscale IP (tailscale ip -4); refusing to listen everywhere")
    port = int(os.environ.get("COACH_PORT", "8765"))
    while True:
        try:
            http = make_http_server(coach, host, port)
            break
        except OSError as e:
            # After a reboot Docker can start before tailscaled has put the address on tailscale0.
            if e.errno != errno.EADDRNOTAVAIL:
                raise
            print(f"{host} not up yet, retrying in 5 s", flush=True)
            time.sleep(5)
    print(f"coach listening on {host}:{port}", flush=True)
    threading.Thread(target=scheduler, args=(coach,), daemon=True).start()
    threading.Thread(target=poller, args=(coach,), daemon=True).start()
    if coach.model is None:
        print("OPENROUTER_API_KEY is not set: meal photos can't be estimated (server/nas.sh set-key)", flush=True)
    http.serve_forever()


def main(argv: list[str]) -> None:
    command = argv[1] if len(argv) > 1 else "serve"
    db = Path(os.environ.get("COACH_DB", "/data/coach.db"))
    db.parent.mkdir(parents=True, exist_ok=True)
    coach = Coach(db, model=model_client() if command == "serve" else None)
    if command == "serve":
        serve(coach)
    elif command == "pair-code":
        minutes = int(PAIRING_CODE_LIFETIME.total_seconds() // 60)
        if "--read-only" in argv[2:]:
            print(f"Read-only pairing code: {coach.new_pairing_code(read_only=True)} (use it within {minutes} minutes)")
        else:
            print(f"Pairing code: {coach.new_pairing_code()} (enter it in the app within {minutes} minutes)")
    elif command == "notify-test":
        # The running server picks it up from the database within a second and sends it down the open stream.
        sent = coach.send_test()
        print(f"Test notification {sent['id']} queued; the phone shows it now if connected, or when it reconnects"
              " within the hour.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
