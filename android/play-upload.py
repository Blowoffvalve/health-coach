#!/usr/bin/env python3
"""Uploads an app bundle to Google Play and releases it to internal testing, where only the admin is a tester (ADR 0004).

    android/play-upload.py <bundle.aab> [release notes]
    android/play-upload.py --to-others <version>    gives a version that was uploaded before to the other owners, on closed testing

The key is ~/.config/coach/play-api.json, of a service account that may release Coach to testing tracks and nothing else. Google sees none of
it until the last step, the commit: whatever fails before leaves the track as it was. A bundle that is on the track already is fine, so a
run that broke off can be repeated. Never prints the key or what it signs in with.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
except ImportError:
    # Started by a Python without it, as the factory's may be: start again with the one that has it. Once only.
    if __name__ != "__main__" or os.environ.get("COACH_PYTHON"):
        raise
    os.environ["COACH_PYTHON"] = "1"
    launcher = str(Path(__file__).resolve().parent.parent / "python.sh")
    os.execv(launcher, [launcher, *sys.argv])

KEY = Path.home() / ".config/coach/play-api.json"
GOOGLE = "https://androidpublisher.googleapis.com"
SIGN_IN = "https://oauth2.googleapis.com/token"
APP = "coach.app"
TRACK, OTHERS = "internal", "alpha"  # internal testing, and the closed testing track
NOTES_MOST = 500  # Google's limit


class Refused(Exception):
    """Google said no; the message is what it said."""

    def __init__(self, doing: str, status: int, said: str):
        super().__init__(f"{doing}: {said} ({status})")
        self.said = said


class Play:
    def __init__(self, key: dict, google: str = GOOGLE, sign_in: str = SIGN_IN):
        self._google, self._path = google, f"/androidpublisher/v3/applications/{APP}/edits"
        self._token = self._sign_in(key, sign_in)

    @staticmethod
    def _send(doing: str, method: str, url: str, body: bytes | None, headers: dict, limit: int = 60) -> dict:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, headers, method=method), timeout=limit) as answer:
                return json.loads(answer.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                error = json.loads(e.read())["error"]
                said = error if isinstance(error, str) else error["message"]
            except (ValueError, KeyError, TypeError):
                said = "no reason given"
            raise Refused(doing, e.code, said) from None

    def _sign_in(self, key: dict, url: str) -> str:
        part = lambda content: base64.urlsafe_b64encode(content).rstrip(b"=")
        now = int(time.time())
        claim = {"iss": key["client_email"], "scope": "https://www.googleapis.com/auth/androidpublisher", "aud": SIGN_IN, "iat": now,
                 "exp": now + 600}
        text = part(b'{"alg":"RS256","typ":"JWT"}') + b"." + part(json.dumps(claim).encode())
        signed = serialization.load_pem_private_key(key["private_key"].encode(), None).sign(text, padding.PKCS1v15(), hashes.SHA256())
        form = {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": (text + b"." + part(signed)).decode()}
        return self._send("signing in", "POST", url, urllib.parse.urlencode(form).encode(), {})["access_token"]

    def _call(self, doing: str, method: str, path: str, body: dict | None = None) -> dict:
        return self._send(doing, method, self._google + self._path + path, None if body is None else json.dumps(body).encode(),
                          {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"})

    def release(self, bundle: Path, version: int, notes: str) -> bool:
        """Releases `bundle` to TRACK; False if `version` is there already."""
        edit = self._call("opening an edit", "POST", "", {})["id"]
        try:
            there = self._on(edit, TRACK)
            if version in there:
                self._throw_away(edit)
                return False
            if there and version < max(there):
                raise Refused("uploading", 400, f"version {version} is not higher than {max(there)}, which testers have")
            took = self._send("uploading", "POST", f"{self._google}/upload{self._path}/{edit}/bundles?uploadType=media", bundle.read_bytes(),
                              {"Authorization": f"Bearer {self._token}", "Content-Type": "application/octet-stream"}, limit=300)["versionCode"]
            if took != version:
                raise Refused("uploading", 400, f"Google read version {took}, not {version}")
            self._call("releasing", "PUT", f"/{edit}/tracks/{TRACK}", {"track": TRACK, "releases": [
                {"versionCodes": [str(version)], "status": "completed", "releaseNotes": [{"language": "en-US", "text": notes[:NOTES_MOST]}]}]})
            self._call("committing", "POST", f"/{edit}:commit")
        except BaseException:
            self._throw_away(edit)
            raise
        return True

    def give_to_others(self, version: int) -> bool:
        """Releases a version that is at Google already to OTHERS, as it is; False if they have it or a newer one."""
        edit = self._call("opening an edit", "POST", "", {})["id"]
        try:
            if max(self._on(edit, OTHERS), default=0) >= version:
                self._throw_away(edit)
                return False
            self._call("releasing", "PUT", f"/{edit}/tracks/{OTHERS}", {"track": OTHERS, "releases": [
                {"versionCodes": [str(version)], "status": "completed"}]})
            self._call("committing", "POST", f"/{edit}:commit")
        except BaseException:
            self._throw_away(edit)
            raise
        return True

    def _on(self, edit: str, track: str) -> list[int]:
        releases = self._call("reading the track", "GET", f"/{edit}/tracks/{track}").get("releases", [])
        return [int(v) for r in releases if r["status"] == "completed" for v in r.get("versionCodes", [])]

    def _throw_away(self, edit: str) -> None:
        try:
            self._call("throwing the edit away", "DELETE", f"/{edit}")
        except (Refused, OSError):
            pass  # Google drops it by itself after a while


def version_of(bundle: Path) -> int:
    """The version code Gradle wrote beside the bundle's build, so that a wrong file is noticed before it is out."""
    name = bundle.with_suffix(".version")
    return int(name.read_text())


def main(path: str, notes: str = "Small improvements.") -> int:
    bundle = Path(path)
    try:
        if path == "--to-others":
            new = Play(json.loads(KEY.read_text())).give_to_others(int(notes))
            print(f"Version {notes} is now on closed testing" if new else f"Closed testing has version {notes} already, or a newer one")
            return 0
        if not zipfile.is_zipfile(bundle):
            raise Refused("reading the bundle", 400, "it isn't a bundle")
        version = version_of(bundle)
        new = Play(json.loads(KEY.read_text())).release(bundle, version, notes)
    except FileNotFoundError as e:
        print(f"play-upload.py: {e.filename} is missing", file=sys.stderr)
        return 1
    except (Refused, OSError) as e:
        print(f"play-upload.py: nothing was released: {e}", file=sys.stderr)
        return 1
    print(f"Version {version} is {'now' if new else 'already'} on Google Play's {TRACK} testing")
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
