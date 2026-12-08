"""Coach server: one user, SQLite, JSON over HTTP, reachable only over Tailscale.

`Coach` holds the behaviour and is driven by an injectable clock; `make_http_server` puts it on a socket.
"""
import hashlib
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PAIRING_CODE_LIFETIME = timedelta(minutes=10)

SCHEMA = """
CREATE TABLE IF NOT EXISTS pairing_code (
    code_hash  TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_token (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
-- One row per Health Connect record. `key` is the record id, or source|type|start when there is none,
-- so re-uploads replace rather than add. Times are UTC; offsets are the record's own, in seconds.
CREATE TABLE IF NOT EXISTS sample (
    key          TEXT PRIMARY KEY,
    record_id    TEXT,
    type         TEXT NOT NULL,
    source       TEXT NOT NULL,
    start_utc    TEXT NOT NULL,
    end_utc      TEXT,
    start_offset INTEGER,
    end_offset   INTEGER,
    value        REAL NOT NULL,
    received_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sample_type_start ON sample (type, start_utc);
CREATE INDEX IF NOT EXISTS sample_record_id ON sample (record_id);
-- Latest value the phone reported, e.g. phone_zone: the zone "today" follows when a request doesn't name one.
CREATE TABLE IF NOT EXISTS phone_state (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Value field per sample type in the upload payload.
VALUE_FIELD = {"steps": "count"}


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Coach:
    def __init__(self, db_path: Path, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.clock = clock
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False, timeout=10)
        # WAL lets `python -m coach pair-code` write while the server is running.
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    # Operator side (run on the NAS) -------------------------------------------------

    def new_pairing_code(self) -> str:
        """A one-time code for the app's pairing screen, valid for PAIRING_CODE_LIFETIME."""
        code = f"{secrets.randbelow(10**8):08d}"
        expires = self.clock() + PAIRING_CODE_LIFETIME
        with self._lock, self._db:
            self._db.execute("INSERT INTO pairing_code VALUES (?, ?)", (_hash(code), expires.isoformat()))
        return code

    # API ------------------------------------------------------------------------------

    def handle(self, method: str, target: str, headers, body: bytes) -> tuple[int, object]:
        """Dispatches one request; returns (status, JSON-able body)."""
        url = urlsplit(target)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            if (method, url.path) == ("POST", "/pair"):
                return 200, self._pair(_json(body))
            self._authenticate(headers)
            if (method, url.path) == ("POST", "/samples"):
                return 200, self._ingest(_json(body))
            if (method, url.path) == ("GET", "/today"):
                return 200, self._today(query)
            raise ApiError(404, "not found")
        except ApiError as e:
            return e.status, {"error": e.message}

    def _pair(self, payload: dict) -> dict:
        code = str(payload.get("code", "")).strip()
        now = self.clock()
        with self._lock, self._db:
            row = self._db.execute(
                "DELETE FROM pairing_code WHERE code_hash = ? RETURNING expires_at", (_hash(code),)
            ).fetchone()
            if row is None or datetime.fromisoformat(row[0]) <= now:
                raise ApiError(403, "pairing code is wrong, used or expired")
            token = secrets.token_urlsafe(32)
            self._db.execute("INSERT INTO app_token VALUES (?, ?)", (_hash(token), now.isoformat()))
        return {"token": token}

    def _authenticate(self, headers) -> None:
        auth = headers.get("Authorization") or ""
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        with self._lock:
            found = token and self._db.execute(
                "SELECT 1 FROM app_token WHERE token_hash = ?", (_hash(token),)
            ).fetchone()
        if not found:
            raise ApiError(401, "missing or unknown app token")

    def _ingest(self, payload: dict) -> dict:
        """Stores a batch of samples and applies deletions. Idempotent: replaying a batch changes nothing."""
        samples = payload.get("samples", [])
        deleted = payload.get("deleted", [])
        if not isinstance(samples, list) or not isinstance(deleted, list):
            raise ApiError(400, "samples and deleted must be lists")
        zone = _zone(payload["zone"]) if payload.get("zone") is not None else None
        rows = [_sample_row(s, self.clock()) for s in samples]
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO sample (key, record_id, type, source, start_utc, end_utc,"
                " start_offset, end_offset, value, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            if zone:
                self._db.execute("INSERT OR REPLACE INTO phone_state VALUES ('phone_zone', ?)", (zone.key,))
            self._db.executemany("DELETE FROM sample WHERE record_id = ?", [(str(d),) for d in deleted])
        return {"stored": len(rows), "deleted": len(deleted)}

    def _phone_zone(self) -> str:
        """The zone from the phone's latest upload; UTC until the first one."""
        with self._lock:
            row = self._db.execute("SELECT value FROM phone_state WHERE name = 'phone_zone'").fetchone()
        return row[0] if row else "UTC"

    def _today(self, query: dict) -> dict:
        zone = _zone(query.get("zone") or self._phone_zone())
        day = self.clock().astimezone(zone).date()
        start = datetime.combine(day, datetime.min.time(), zone)
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), zone)
        with self._lock:
            totals = self._db.execute(
                "SELECT source, SUM(value) FROM sample WHERE type = 'steps' AND start_utc >= ? AND start_utc < ?"
                " GROUP BY source",
                (_utc_text(start), _utc_text(end)),
            ).fetchall()
        # Fitbit and the phone both count steps; adding them would double-count, so take the busiest source.
        steps = max((int(total) for _, total in totals), default=0)
        return {"date": day.isoformat(), "zone": zone.key, "steps": steps}


def _utc_text(t: datetime) -> str:
    """Fixed-width UTC text, so stored times sort and compare as strings."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _time(value, field: str) -> datetime:
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        raise ApiError(400, f"{field} is not an ISO time")
    if t.tzinfo is None:
        raise ApiError(400, f"{field} needs a UTC offset")
    return t


def _offset(value, field: str):
    if value is None:
        return None
    if not isinstance(value, int) or abs(value) > 18 * 3600:
        raise ApiError(400, f"{field} must be seconds from UTC")
    return value


def _sample_row(s, now: datetime) -> tuple:
    if not isinstance(s, dict):
        raise ApiError(400, "each sample must be an object")
    kind = s.get("type")
    if kind not in VALUE_FIELD:
        raise ApiError(400, f"unknown sample type: {kind!r}")
    source = s.get("source")
    if not source or not isinstance(source, str):
        raise ApiError(400, "sample needs a source app")
    start = _utc_text(_time(s.get("start"), "start"))
    end = _utc_text(_time(s["end"], "end")) if s.get("end") is not None else None
    value = s.get(VALUE_FIELD[kind])
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(400, f"{kind} sample needs a numeric {VALUE_FIELD[kind]}")
    record_id = str(s["id"]) if s.get("id") else None
    key = record_id or f"{source}|{kind}|{start}"
    return (key, record_id, kind, source, start, end,
            _offset(s.get("start_offset"), "start_offset"), _offset(s.get("end_offset"), "end_offset"),
            value, _utc_text(now))


def _zone(name) -> ZoneInfo:
    try:
        return ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError):
        raise ApiError(400, "zone must be an IANA time zone such as America/Chicago")


def _json(body: bytes) -> dict:
    try:
        value = json.loads(body or b"{}")
    except ValueError:
        raise ApiError(400, "body is not JSON")
    if not isinstance(value, dict):
        raise ApiError(400, "body must be a JSON object")
    return value


MAX_BODY = 10 * 1024 * 1024


def make_http_server(coach: Coach, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _serve(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                status, payload = 413, {"error": "body too large"}
            else:
                status, payload = coach.handle(self.command, self.path, self.headers, self.rfile.read(length))
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _serve

        def log_message(self, fmt, *args):
            # Silent: request lines carry no health data, but there's nothing useful to log either.
            pass

    return ThreadingHTTPServer((host, port), Handler)
