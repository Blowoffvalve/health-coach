#!/usr/bin/env python3
"""Refuses an APK that contains an address of the admin's, because anyone can download it. server/cloud.sh publish-app runs it.

    android/find-addresses.py <apk> <local.properties> [address ...]

Looks for the host of every address in local.properties, and of the others given, in each unpacked file of the APK. Exits 1
if one is there, and says which setting it is, never the address: the output may end up in a log.
"""
import re
import sys
import zipfile
from pathlib import Path

NOT_ADDRESSES = ("sdk.dir", "ndk.dir", "cmake.dir")
ANYONES = ("localhost", "127.0.0.1")


def hosts(value: str) -> set[str]:
    """The hosts in a setting: one address or more, each a URL, user@host or host, with or without a port."""
    found = set()
    for address in re.split(r"[\s,]+", value.strip()):
        host = re.split(r"[/?#]", address.split("://")[-1])[0].split("@")[-1]
        host = re.sub(r":\d+$", "", host).strip("[]").lower()
        if host and host not in ANYONES:
            found.add(host)
    return found


def settings(properties: str) -> dict[str, str]:
    lines = (re.match(r"\s*([^#!\s=:][^\s=:]*)\s*[=:]\s*(.*)", line) for line in properties.splitlines())
    # Android Studio writes "https\\://".
    return {m[1]: re.sub(r"\\(.)", r"\1", m[2]) for m in lines if m and m[1] not in NOT_ADDRESSES}


def files(apk: Path):
    """(name, content) of each unpacked file, and of the APK as it is, which also has their names and the signature."""
    yield apk.name, apk.read_bytes()
    with zipfile.ZipFile(apk) as archive:
        for name in archive.namelist():
            yield name, archive.read(name)


def main(apk: str, properties: str, *addresses: str) -> int:
    wanted = {name: hosts(value) for name, value in settings(Path(properties).read_text()).items()}
    wanted["the server's settings"] = set().union(*map(hosts, addresses))
    problems = set()
    for file, content in files(Path(apk)):
        content = content.lower()
        for setting, names in wanted.items():
            # Compiled resources may hold text as UTF-16.
            if any(host.encode(coding) in content for host in names for coding in ("utf-8", "utf-16-le")):
                problems.add(f"{file} contains an address from {setting}")
    for problem in sorted(problems):
        print(f"find-addresses.py: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
