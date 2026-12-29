"""python -m coach serve | pair-code [--read-only] | admin-link | reset-authenticator | notify-test | ask-test
                       | publish-app <apk> <version code> <version name> <sha256> <signer> [--trial] | release-app <version code>
                       | import-circle <database> [--dry-run] | report

pair-code --read-only: a code that pairs a token which can only read (GET), for looking at the data from the Mac.
admin-link: a sign-in link for the admin, which works once within 48 hours; the admin page also asks for a code.
reset-authenticator: for a lost authenticator. Signs the admin out everywhere and prints a link that sets up a new one.
ask-test: sends the message the admin gets when someone asks for a sign-in link.
publish-app: makes an APK already in the data folder the version phones update to (server/nas.sh publish-app runs it).
With --trial only the admin's phone does; release-app then gives that build to every phone.
             <signer> is the SHA-256 of its signing certificate.
import-circle: copies the one circle in another coach server's database into the admin's own here, which must be empty
             (coach/import_circle.py). Prints how many rows each table gave. --dry-run: checks and counts, and writes nothing.
report: how fresh the admin's data is, which prompts went out, and what runs (coach/report.py). Never a reading.

Settings come from the environment:
  COACH_HOST  address to listen on: the NAS's Tailscale IP, so nothing else can reach it, or on the public server
              127.0.0.1, where only the HTTPS proxy beside it can (required for serve)
  COACH_PORT  default 8765
  COACH_DB    default /data/coach.db
  OPENROUTER_API_KEY  the meal-estimate model's key; lives only on the server. Without it, meal logging answers 503.
  OPENROUTER_MODEL    a vision model with zero-data-retention endpoints; default in coach/openrouter.py
  GITHUB_TOKEN  files bug reports from the app as issues: a fine-grained token, Issues read and write on one repo.
                Without it, reports are kept and filed once it is set.
  GITHUB_REPO   default Blowoffvalve/health-coach
  COACH_URL     the web pages' address in sign-in links; default http://COACH_HOST:COACH_PORT. With https:// the cookie
                is sent over HTTPS only.
  COACH_PLACE   where this server is, for the privacy notice: home (default) or germany
  HOSTING_USD   what this server costs a month, in US dollars, counted with AI against the ceiling; default 0
  SIGN_IN_NTFY_URL    the ntfy topic told when someone asks for a sign-in link, or running costs near the ceiling: the
                      deploys' one. Without it, both only show on the admin page.
  SIGN_IN_NTFY_TOKEN  that topic's access token, if it needs one
"""
import errno
import os
import sys
import threading
import time
from pathlib import Path

from coach.app_release import NotPublished
from coach.consent import HOME
from coach.github import DEFAULT_REPO, GitHub
from coach.import_circle import ImportRefused, import_circle
from coach.ntfy import Ntfy
from coach.openrouter import DEFAULT_MODEL, OpenRouter
from coach.report import report
from coach.server import PAIRING_CODE_LIFETIME, Coach, make_http_server

# How often the scheduler runs the coach engine (uploads of samples run it too).
TICK_EVERY = 60
# How often bug reports GitHub refused are tried again.
BUGS_EVERY = 15 * 60
# How often the running costs are checked.
COSTS_EVERY = 60 * 60
# How often alerts waiting for a caregiver's browser are sent.
PUSH_EVERY = 5


def scheduler(coach: Coach) -> None:
    while True:
        time.sleep(TICK_EVERY)
        try:
            coach.tick()
        except Exception as e:
            # Keep the scheduler alive; the next tick tries again.
            print(f"engine tick failed: {e!r}", flush=True)


def bug_filer(coach: Coach) -> None:
    while True:
        try:
            coach.file_bugs()
        except Exception as e:
            print(f"filing bug reports failed: {e!r}", flush=True)
        time.sleep(BUGS_EVERY)


def cost_watch(coach: Coach) -> None:
    while True:
        try:
            coach.check_spending()
        except Exception as e:
            print(f"checking the running costs failed: {e!r}", flush=True)
        time.sleep(COSTS_EVERY)


def pusher(coach: Coach) -> None:
    while True:
        try:
            coach.send_pushes()
        except Exception as e:
            print(f"sending alerts failed: {e!r}", flush=True)
        time.sleep(PUSH_EVERY)


def web_push(folder: Path):
    """What sends caregivers' alerts, with its key beside the database; None without HTTPS, as browsers take none then."""
    url = web_url() or ""
    if not url.startswith("https://"):
        return None
    from coach.push import WebPush
    return WebPush(folder / "push-key.pem", url)


def model_client():
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        return None
    return OpenRouter(api_key=key, model=os.environ.get("OPENROUTER_MODEL", "").strip() or DEFAULT_MODEL)


def issue_client():
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        return None
    return GitHub(token=token, repo=os.environ.get("GITHUB_REPO", "").strip() or DEFAULT_REPO)


def push_client():
    url = os.environ.get("SIGN_IN_NTFY_URL", "").strip()
    return Ntfy(url, os.environ.get("SIGN_IN_NTFY_TOKEN", "").strip()) if url else None


def web_url() -> str | None:
    """Where the web pages are; None if neither setting says."""
    host = os.environ.get("COACH_HOST", "").strip()
    return os.environ.get("COACH_URL", "").strip().rstrip("/") or (
        f"http://{host}:{os.environ.get('COACH_PORT', '8765')}" if host else None)


def serve(coach: Coach) -> None:
    host = os.environ.get("COACH_HOST")
    if not host:
        sys.exit("COACH_HOST must be the NAS's Tailscale IP (tailscale ip -4), or 127.0.0.1 behind the HTTPS proxy;"
                 " refusing to listen everywhere")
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
    threading.Thread(target=bug_filer, args=(coach,), daemon=True).start()
    threading.Thread(target=cost_watch, args=(coach,), daemon=True).start()
    threading.Thread(target=pusher, args=(coach,), daemon=True).start()
    if coach.web_push is None:
        print("COACH_URL isn't https: caregivers see alerts on their page, but get no message about them", flush=True)
    if coach.model is None:
        print("OPENROUTER_API_KEY is not set: meal photos can't be estimated (set-key, with server/nas.sh or server/cloud.sh)", flush=True)
    if coach.issues is None:
        print("GITHUB_TOKEN is not set: bug reports are kept until it is (set-github-token, with server/nas.sh or server/cloud.sh)", flush=True)
    if coach.push is None:
        print("SIGN_IN_NTFY_URL is not set: requests for a sign-in link only show on the admin page"
              " (set-sign-in-ntfy, with server/nas.sh or server/cloud.sh)", flush=True)
    http.serve_forever()


def revision() -> str:
    """The commit this code came from: the REVISION file a deploy writes beside the package (/app in the image)."""
    try:
        return (Path(__file__).resolve().parent.parent / "REVISION").read_text().strip() or "unknown"
    except OSError:
        return "unknown"


def main(argv: list[str]) -> None:
    command = argv[1] if len(argv) > 1 else "serve"
    db = Path(os.environ.get("COACH_DB", "/data/coach.db"))
    db.parent.mkdir(parents=True, exist_ok=True)
    serving = command == "serve"
    coach = Coach(db, model=model_client() if serving else None, issues=issue_client() if serving else None,
                  push=push_client(), url=web_url(), revision=revision(),
                  place=os.environ.get("COACH_PLACE", "").strip() or HOME,
                  hosting_usd=float(os.environ.get("HOSTING_USD", "").strip() or 0),
                  web_push=web_push(db.parent) if serving else None)
    if command == "serve":
        serve(coach)
    elif command == "pair-code":
        minutes = int(PAIRING_CODE_LIFETIME.total_seconds() // 60)
        if "--read-only" in argv[2:]:
            print(f"Read-only pairing code: {coach.new_pairing_code(read_only=True)} (use it within {minutes} minutes)")
        else:
            print(f"Pairing code: {coach.new_pairing_code()} (enter it in the app within {minutes} minutes)")
    elif command in ("admin-link", "reset-authenticator"):
        secret = coach.reset_authenticator() if command == "reset-authenticator" else coach.new_sign_in_link(coach.store.admin())
        print(f"Open this within 48 hours; it works once: {coach.url or ''}/in/{secret}")
    elif command == "ask-test":
        if coach.push is None:
            sys.exit("SIGN_IN_NTFY_URL is not set")
        try:
            coach.tell_admin()
        except (OSError, ValueError) as e:
            # The kind only: the message may name the topic.
            sys.exit(f"ntfy didn't take the message ({type(e).__name__})")
        print("Sent.")
    elif command == "publish-app" and len(argv) in (7, 8) and argv[7:] in ([], ["--trial"]):
        apk, version_code, version_name, sha256, signer = argv[2:7]
        trial = bool(argv[7:])
        try:
            coach.app.publish(Path(apk), int(version_code), version_name, sha256, signer, trial)
        except NotPublished as e:
            sys.exit(f"Not published: {e}")
        print(f"Published version {version_code} ({version_name}){', for the admin only' if trial else ''}.")
    elif command == "release-app" and len(argv) == 3 and argv[2].isdigit():
        try:
            release = coach.app.release(int(argv[2]))
        except NotPublished as e:
            sys.exit(f"Not released: {e}")
        print(f"Released version {release.version_code} ({release.version_name}) to every phone.")
    elif command == "import-circle" and len(argv) in (3, 4) and argv[3:] in ([], ["--dry-run"]):
        dry_run = bool(argv[3:])
        try:
            counts = import_circle(coach.store, Path(argv[2]), coach.clock(), dry_run)
        except ImportRefused as e:
            sys.exit(f"Nothing was imported: {e}")
        print("Dry run: nothing was written. It would import:" if dry_run else "Imported:")
        for table, n in counts.items():
            print(f"  {table:<24}{n:>8}")
    elif command == "report":
        print("\n".join(report(coach)))
    elif command == "notify-test":
        # The running server picks it up from the database within a second and sends it down the open stream.
        try:
            sent = coach.send_test()
        except ValueError as e:
            sys.exit(str(e))
        print(f"Test notification {sent['id']} queued; the phone shows it now if connected, or when it reconnects"
              " within the hour.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
