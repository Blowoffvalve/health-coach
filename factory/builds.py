"""Which build of the app may go to every phone. The rules alone: nothing here is stored or sent.

Each entry is one merged issue: {"id", "version" (None if the app didn't change), "at", "checks", "medicine" (a check is about
medicine reminders or alarms), "urgent", "answer" (None, "works" or "wrong"), "fixed" (the first version after the fix)}.
The factory also keeps there, once: "on_phone" (what the owner's phone reported when it had this version) and "told_late".
"""
import datetime as dt

ON_TRIAL = dt.timedelta(days=2)


def holds(entry, version):
    """Why this entry keeps `version` from every phone, or None. A build has everything the ones before it have."""
    if entry["version"] is None or entry["version"] > version:
        return None
    if entry["answer"] == "wrong" and not (entry.get("fixed") and entry["fixed"] <= version):
        return f"something is wrong in version {entry['version']} (#{entry['issue']})"
    if entry["medicine"] and entry["answer"] is None:
        return f"the check about medicines or alarms of version {entry['version']} (#{entry['issue']}) isn't answered"
    return None


def to_release(entries, released, now, urgent=False):
    """The newest version that may go to every phone, and why newer ones may not. `urgent`: without the days on trial."""
    why = []
    for version in sorted({e["version"] for e in entries if e["version"] and e["version"] > released}, reverse=True):
        reasons = [reason for e in entries if (reason := holds(e, version))]
        at = max(e["at"] for e in entries if e["version"] == version)
        if not urgent and now.timestamp() - at < ON_TRIAL.total_seconds():
            reasons.append(f"version {version} has been on your phone for less than 2 days")
        if not reasons:
            return version, why
        why += [r for r in reasons if r not in why]
    return None, why


def last_time(now, hour, weekday=None):
    """The last time it was `hour` o'clock (on `weekday`, 0 being Monday)."""
    at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    while at > now or (weekday is not None and at.weekday() != weekday):
        at = (at - dt.timedelta(days=1)).replace(hour=hour)
    return at
