"""What the owner's phone says about the coach app on it: the version it runs and how its last update went. The coach server keeps
that from the phone's own report (`GET /setup`), and the Mac's read-only token may read it.
"""
import datetime as dt
import http.client
import json
import shlex
import urllib.request

# How an update that the app reported reads, after "version 34". One that a newer app reports is shown as it is.
OUTCOMES = {
    "installed": "installed", "installing": "is being installed", "waits_for_exit": "installs once the phone isn't used for a while",
    "not_allowed": "may not be installed: allow it in the app, with “Allow updates”", "needs_ok": "waits for your OK in a notification",
    "play_protect": "waits for your answer to Google Play Protect", "cancelled": "was cancelled",
    "not_downloaded": "couldn't be downloaded", "damaged": "arrived damaged", "failed": "couldn't be installed"}


def read(settings, token):
    """{"version", "at", "update": None or {"version", "outcome", "at"}}, times in seconds, or None if the phone hasn't reported.
    `settings` and `token` are the files with the server's address and the token. OSError or ValueError if it can't be read now. The
    error may name the server, so it isn't for a log."""
    values = dict(word.split("=", 1) for line in settings.read_text().splitlines()
                  for word in shlex.split(line, comments=True)[:1] if "=" in word)
    if not values.get("DOMAIN"):
        raise ValueError("no address")
    request = urllib.request.Request(f"https://{values['DOMAIN']}/setup", headers={
        "Authorization": f"Bearer {token.read_text().strip()}", "User-Agent": "coach-factory"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            app = json.load(answer).get("app")  # a server from before this has none
        if app is None:
            return None
        update = app["update"]
        return {"version": int(app["version"]), "at": seconds(app["reported_at"]),
                "update": update and {"version": int(update["version"]), "outcome": str(update["outcome"]), "at": seconds(update["at"])}}
    except (http.client.HTTPException, AttributeError, KeyError, TypeError) as e:
        raise ValueError(f"not an answer: {type(e).__name__}")


def seconds(text):
    return dt.datetime.fromisoformat(text).timestamp()


def when(at):
    return f"{dt.datetime.fromtimestamp(at):%d %b %H:%M}"


def in_words(update):
    """How an update went: "version 34 installed, 30 Dec 14:05"."""
    return f"version {update['version']} {OUTCOMES.get(update['outcome'], update['outcome'])}, {when(update['at'])}"
