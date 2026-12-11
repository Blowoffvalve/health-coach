"""python -m coach serve | pair-code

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
import time
from pathlib import Path

from coach.openrouter import DEFAULT_MODEL, OpenRouter
from coach.server import PAIRING_CODE_LIFETIME, Coach, make_http_server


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
        print(f"Pairing code: {coach.new_pairing_code()} (enter it in the app within {minutes} minutes)")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
