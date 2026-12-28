"""How the server is doing, for `python -m coach report`: what it runs, how fresh the admin's own data is, which prompts went out.

Types, apps, times and counts only, never a reading. Of other circles just when their phone was last heard from, as the admin
page shows it: which kinds of data someone has says something about their health."""
from datetime import datetime, timedelta

from coach import schema, upgrade
from coach.schema import utc_text

# How far back prompts are counted.
PROMPTS_SINCE = 14


def report(coach) -> list[str]:
    """The lines to print."""
    store, now = coach.store, coach.clock()
    build = coach.app.latest()
    lines = [f"now: {utc_text(now)}", f"running: {coach.revision}", f"app published: {build.version_name if build else 'none'}",
             _database(store.read("PRAGMA user_version")[0][0]), *_copies(store.path, now)]
    admin = store.admin()
    for circle, owner in store.circles():
        lines.append(f"circle {circle}{' (yours)' if owner == admin else ''}: last upload {store.last_upload(circle) or 'never'}")
    own = store.own_circle(admin)
    if own is None:
        return lines
    data = coach.circle(own).data
    lines += ["", "Your data, by type and app (UTC)", f"{'type':<20}{'newest':<26}{'received':<26}{'count':>8}  app"]
    for kind, source, newest, received, n in data.rows(
            "health_record", "type, source, MAX(COALESCE(end_utc, start_utc)), MAX(received_at), COUNT(*)",
            then="GROUP BY type, source ORDER BY type, source"):
        lines.append(f"{kind:<20}{newest:<26}{received:<26}{n:>8}  {source}")
    lines += ["", f"Your messages, last {PROMPTS_SINCE} days", f"{'kind':<20}{'sent':>6}{'kept back':>11}{'delivered':>11}  latest"]
    since = utc_text(now - timedelta(days=PROMPTS_SINCE))
    for kind, sent, kept, delivered, latest in data.rows(
            "notification", "kind, SUM(status = 'sent'), SUM(status <> 'sent'), SUM(delivered_utc IS NOT NULL), MAX(created_utc)",
            "recipient_id = ? AND created_utc > ?", (data.owner_id, since), "GROUP BY kind ORDER BY kind"):
        lines.append(f"{kind:<20}{sent:>6}{kept:>11}{delivered:>11}  {latest}")
    [(no, latest)] = data.rows("glucose_rise_dismissed", "COUNT(*), MAX(answered_at)")
    return [*lines, f"answered \"I didn't eat\": {no}, latest {latest or '-'}"]


def _database(version: int) -> str:
    said = {schema.VERSION: "up to date", schema.UPGRADED: "upgraded, old rows NOT WIPED yet"}
    return f"database: version {version}, {said.get(version, f'NOT what the code expects ({schema.VERSION})')}"


def _copies(path, now: datetime) -> list[str]:
    """The copies made before upgrades and an import, and whether one is overdue: the server looks every minute, so an hour's grace."""
    lines = []
    for copy in upgrade.copies(path):
        if copy.exists():
            age = now.timestamp() - copy.stat().st_mtime
            overdue = age > upgrade.COPY_KEPT.total_seconds() + 3600
            lines.append(f"copy: {copy.name}, {age / 86400:.1f} days old{', OVERDUE' if overdue else ''}")
    return lines or ["copies: none left"]
