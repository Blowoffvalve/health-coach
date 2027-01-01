"""The published build of the Android app: one APK and what phones are told about it, in the server's data folder.

`app/<version>.apk` is a build; `app/latest.json` names the published one. The build is in place before latest.json is
replaced, in one step, so a phone never sees half of one. A build on trial, named by `app/trial-<version>.json`, goes to the
admin's phone only, until it is released to every phone as it is.
"""
import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO


# The app's key before #111 and the one since: the SHA-256 of their certificates. Google Play refuses the first, an Android debug key. Phones
# take the change because builds carry the old key's word for the new one (android/sign-release.sh). There is no way back.
MOVED_KEYS = ("1f7990acb8c92a45f0799ac98e3637a7ae11ef3dbe1b0e7288663301f1242f7e",
              "2982c28c1e81e57ca7bf1a75ce46fde87b5c35bd22e1add18a9f85224c258260")


class NotPublished(Exception):
    """The build was refused; the message says why."""


@dataclass(frozen=True)
class Release:
    version_code: int
    version_name: str
    size: int
    sha256: str
    signer: str  # SHA-256 of the signing certificate

    def for_phones(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "signer"}


class AppReleases:
    def __init__(self, folder: Path):
        self._folder = folder
        self._latest = folder / "latest.json"

    def latest(self, trials: bool = False) -> Release | None:
        """The build for every phone, or with `trials` the newest one, on trial or not."""
        builds = self._trials() if trials else []
        if self._latest.exists():
            builds.append(Release(**json.loads(self._latest.read_text())))
        return max(builds, key=lambda r: r.version_code, default=None)

    def _trials(self) -> list[Release]:
        return [Release(**json.loads(p.read_text())) for p in self._folder.glob("trial-*.json")]

    def open(self, trials: bool = False) -> tuple[Release, BinaryIO] | None:
        """The build `latest` names and its open APK, or None with nothing published."""
        release = self.latest(trials)
        return (release, self._apk(release.version_code).open("rb")) if release else None

    def publish(self, upload: Path, version_code: int, version_name: str, sha256: str, signer: str,
                trial: bool = False) -> None:
        """Makes `upload` the published build, or one on trial, and takes the file; NotPublished if phones couldn't install it over the
        last one, or if it isn't the file with this `sha256`. `upload` must be on the data folder's disk.
        Publishing the same build again changes nothing, so a publish that broke off can be repeated."""
        try:
            done = [r for r in (self.latest(), *(self._trials() if trial else [])) if r]
            if any((r.version_code, r.sha256, r.signer) == (version_code, sha256, signer) for r in done):
                return
            before = self.latest(trials=True)
            if before and version_code <= before.version_code:
                raise NotPublished(f"version {version_code} is not higher than the published {before.version_code}")
            if before and signer != before.signer and (before.signer, signer) != MOVED_KEYS:
                raise NotPublished("it is signed with another key than the published build, so no phone could install it")
            with upload.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha256:
                    raise NotPublished("the upload is damaged (its SHA-256 differs)")
                os.fsync(f.fileno())
            self._folder.mkdir(exist_ok=True)
            release = Release(version_code, version_name, upload.stat().st_size, sha256, signer)
            os.replace(upload, self._apk(version_code))
            if trial:
                self._name(release, self._trial(version_code))
            else:
                self._make_latest(release)
        finally:
            upload.unlink(missing_ok=True)

    def release(self, version_code: int) -> Release:
        """Gives every phone the build that was on trial; NotPublished if there is none with this version. One that every phone
        has already is fine, so a release that broke off can be repeated."""
        latest = self.latest()
        if latest and latest.version_code == version_code:
            return latest
        found = [r for r in self._trials() if r.version_code == version_code]
        if not found:
            raise NotPublished(f"version {version_code} is not on trial")
        self._make_latest(found[0])
        return found[0]

    def _make_latest(self, release: Release) -> None:
        before = self.latest()
        self._name(release, self._latest)
        for trial in self._trials():
            if trial.version_code <= release.version_code:
                self._trial(trial.version_code).unlink()
        # The last one stays: a phone may have just been told to fetch it.
        keep = {self._apk(r.version_code) for r in (before, release, *self._trials()) if r}
        for old in self._folder.glob("*.apk"):
            if old not in keep:
                old.unlink()

    def _name(self, release: Release, file: Path) -> None:
        new = file.with_suffix(".new")
        new.write_text(json.dumps(asdict(release)))
        os.replace(new, file)

    def _trial(self, version_code: int) -> Path:
        return self._folder / f"trial-{version_code}.json"

    def _apk(self, version_code: int) -> Path:
        return self._folder / f"{version_code}.apk"
