"""The published build of the Android app: one APK and what phones are told about it, in the server's data folder.

`app/<version>.apk` is a build; `app/latest.json` names the published one. The build is in place before latest.json is
replaced, in one step, so a phone never sees half of one.
"""
import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO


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

    def latest(self) -> Release | None:
        try:
            return Release(**json.loads(self._latest.read_text()))
        except FileNotFoundError:
            return None

    def open(self) -> tuple[Release, BinaryIO] | None:
        """The published build and its open APK, or None with nothing published."""
        release = self.latest()
        return (release, self._apk(release.version_code).open("rb")) if release else None

    def publish(self, upload: Path, version_code: int, version_name: str, sha256: str, signer: str) -> None:
        """Makes `upload` the published build and takes the file; NotPublished if phones couldn't install it over the
        last one, or if it isn't the file with this `sha256`. `upload` must be on the data folder's disk."""
        try:
            before = self.latest()
            if before and version_code <= before.version_code:
                raise NotPublished(f"version {version_code} is not higher than the published {before.version_code}")
            if before and signer != before.signer:
                raise NotPublished("it is signed with another key than the published build, so no phone could install it")
            with upload.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha256:
                    raise NotPublished("the upload is damaged (its SHA-256 differs)")
                os.fsync(f.fileno())
            self._folder.mkdir(exist_ok=True)
            release = Release(version_code, version_name, upload.stat().st_size, sha256, signer)
            os.replace(upload, self._apk(version_code))
            new = self._latest.with_suffix(".new")
            new.write_text(json.dumps(asdict(release)))
            os.replace(new, self._latest)
        finally:
            upload.unlink(missing_ok=True)
        # The last one stays: a phone may have just been told to fetch it.
        keep = {self._apk(r.version_code) for r in (before, release) if r}
        for old in self._folder.glob("*.apk"):
            if old not in keep:
                old.unlink()

    def _apk(self, version_code: int) -> Path:
        return self._folder / f"{version_code}.apk"
