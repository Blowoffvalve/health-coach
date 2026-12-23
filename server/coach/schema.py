"""The database's tables. The agreed model for all of them is in issue #50.

Every table is STRICT (a value of the wrong type is refused), every yes/no column is checked to be 0 or 1, and every
link is a foreign key; `tests/test_circles.py` fails on a table that isn't. A table holding a circle's data has the
circle's id in its key. Times are UTC text of one width (`utc_text`), so they sort and compare as strings."""
from datetime import datetime, timezone

# PRAGMA user_version. 0: new, or from the single-user server (before #68). 1: upgraded, but the file still has the old
# rows in its free space (`coach.upgrade` rebuilds it). 2: this schema.
UPGRADED, VERSION = 1, 2

TABLES = {
    # Anyone in the system; so far only owners (#69 adds the rest). Their phone keeps `time_zone` up to date as they
    # travel: it decides when their day starts, when a request doesn't name a zone.
    "person": """
    id        INTEGER PRIMARY KEY,
    time_zone TEXT NOT NULL DEFAULT 'UTC'
""",
    # One owner's data. `last_upload_at`: when the phone last sent health records. `first_unlock_at`: the phone's first unlock
    # after the usual wake time, today's once there is one: a sign the owner is up when nothing else says so (the Fitbit
    # charging overnight, the phone on the nightstand). The `chosen` columns tell "wants none" from "not asked yet".
    "circle": """
    id                INTEGER PRIMARY KEY,
    owner_id          INTEGER NOT NULL UNIQUE REFERENCES person (id),
    created_at        TEXT NOT NULL,
    last_upload_at    TEXT,
    first_unlock_at   TEXT,
    meal_times_chosen INTEGER NOT NULL DEFAULT 0 CHECK (meal_times_chosen IN (0, 1)),
    walk_times_chosen INTEGER NOT NULL DEFAULT 0 CHECK (walk_times_chosen IN (0, 1))
""",
    # `read_only` 1: the code pairs a read-only token (below).
    "pairing_code": """
    code_hash  TEXT PRIMARY KEY NOT NULL,
    person_id  INTEGER NOT NULL REFERENCES person (id),
    expires_at TEXT NOT NULL,
    read_only  INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1))
""",
    # Tokens never expire. `read_only` 1: GET requests only, and not the notification stream (it marks messages
    # delivered, taking them from the phone): for looking at the data from the Mac without being able to change it.
    "app_token": """
    token_hash TEXT PRIMARY KEY NOT NULL,
    person_id  INTEGER NOT NULL REFERENCES person (id),
    created_at TEXT NOT NULL,
    read_only  INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1))
""",
    # One row per Health Connect record. `key` is the record's id, or source|type|start when it has none, so re-uploads
    # replace rather than add. Offsets are the record's own, in seconds.
    "health_record": """
    circle_id    INTEGER NOT NULL REFERENCES circle (id),
    key          TEXT NOT NULL,
    type         TEXT NOT NULL,
    source       TEXT NOT NULL,
    start_utc    TEXT NOT NULL,
    end_utc      TEXT,
    start_offset INTEGER,
    end_offset   INTEGER,
    value        REAL NOT NULL,
    received_at  TEXT NOT NULL,
    detail       TEXT,
    PRIMARY KEY (circle_id, key)
""",
    # The owner's body, with their newest `weight`: the budget's burn estimate when Fitbit burn is missing or stale, and
    # the rate for the rest of the day when it is not.
    "body_profile": """
    circle_id  INTEGER PRIMARY KEY REFERENCES circle (id),
    sex        TEXT NOT NULL,
    birth_year INTEGER NOT NULL,
    height_cm  REAL NOT NULL
""",
    # The numbers behind the daily calorie target; no row means the server's BUDGET_DEFAULTS.
    "calorie_budget": """
    circle_id       INTEGER PRIMARY KEY REFERENCES circle (id),
    deficit         INTEGER NOT NULL,
    floor           INTEGER NOT NULL,
    activity_factor REAL NOT NULL
""",
    # The usual meal times, as local HH:MM. No rows means no prompts once `circle.meal_times_chosen`.
    "meal_window": """
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    name      TEXT NOT NULL,
    start     TEXT NOT NULL,
    end       TEXT NOT NULL,
    PRIMARY KEY (circle_id, name)
""",
    # The usual sleep, as local HH:MM; the window may cross midnight. No row means not asked yet. `wind_down_check`: the
    # device or routine check the wind-down reminder names, if one is set.
    "sleep_schedule": """
    circle_id       INTEGER PRIMARY KEY REFERENCES circle (id),
    bedtime         TEXT NOT NULL,
    wake            TEXT NOT NULL,
    wind_down_check TEXT
""",
    # When a walk reminder goes, as local HH:MM. No rows means no reminder once `circle.walk_times_chosen`.
    "walk_time": """
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    time      TEXT NOT NULL,
    PRIMARY KEY (circle_id, time)
""",
    # One row per logged meal. `eaten_utc` is when it was eaten; `eaten_offset` the phone's UTC offset then, in seconds,
    # so the meal keeps its local time. `items` is a JSON list of {"name", "kcal"}; `total_kcal` can differ from it (a
    # total typed by hand wins). `notes` is a JSON list of what the owner said the estimate got wrong, oldest first;
    # `not_eaten` one, as `items`, of what they took off because they didn't eat it; each null if nothing.
    # A deleted meal keeps only its id and `deleted_at`, so an upload retried after the delete can't bring it back.
    "meal": """
    circle_id    INTEGER NOT NULL REFERENCES circle (id),
    id           TEXT NOT NULL,
    eaten_utc    TEXT,
    eaten_offset INTEGER,
    caption      TEXT,
    items        TEXT,
    total_kcal   INTEGER,
    created_at   TEXT,
    deleted_at   TEXT,
    notes        TEXT,
    not_eaten    TEXT,
    PRIMARY KEY (circle_id, id),
    CHECK (CASE WHEN deleted_at IS NULL
           THEN eaten_utc IS NOT NULL AND eaten_offset IS NOT NULL AND items IS NOT NULL AND total_kcal IS NOT NULL
                AND created_at IS NOT NULL
           ELSE COALESCE(eaten_utc, eaten_offset, caption, items, total_kcal, created_at, notes, not_eaten) IS NULL END)
""",
    # One row per message to a person, or kept from them. `status`: 'sent'; 'held' while they sleep, until they wake
    # (sending it makes a new row, so its id is newer than any the phone has shown); or 'dropped' for good. `id` is the
    # stream's event id, one sequence for all circles. `key` is the engine's name for the message (null for tests),
    # unique so a prompt goes out once. `local_date` is the phone's day when it was sent, for the daily cap. Past
    # `expires_utc` it is no longer delivered. `delivered_utc`: when the phone confirmed it.
    "notification": """
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    circle_id     INTEGER NOT NULL REFERENCES circle (id),
    recipient_id  INTEGER NOT NULL REFERENCES person (id),
    status        TEXT NOT NULL CHECK (status IN ('sent', 'held', 'dropped')),
    kind          TEXT NOT NULL,
    key           TEXT,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    screen        TEXT NOT NULL,
    created_utc   TEXT NOT NULL,
    local_date    TEXT,
    expires_utc   TEXT,
    delivered_utc TEXT,
    UNIQUE (circle_id, recipient_id, key),
    CHECK (status <> 'sent' OR (local_date IS NOT NULL AND expires_utc IS NOT NULL))
""",
    # Weights typed in; the newest by `measured_utc` is the current weight. `measured_offset` is the phone's UTC offset
    # then, in seconds. `id` is the phone's, so a retried upload doesn't add the weight twice.
    "weight": """
    circle_id       INTEGER NOT NULL REFERENCES circle (id),
    id              TEXT NOT NULL,
    measured_utc    TEXT NOT NULL,
    measured_offset INTEGER NOT NULL,
    weight_kg       REAL NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (circle_id, id)
""",
    # Rises in glucose answered "I didn't eat", by when the rise started: the coach asks about them no more.
    "glucose_rise_dismissed": """
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    start_utc   TEXT NOT NULL,
    answered_at TEXT NOT NULL,
    PRIMARY KEY (circle_id, start_utc)
""",
    # What the owner has to do later, so they never have to remember it: due from `due_utc`, listed on Home and notified
    # once, until `done_utc`. The server schedules each from the data; `id` names it. The routes call these reminders.
    "to_do": """
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    id        TEXT NOT NULL,
    title     TEXT NOT NULL,
    body      TEXT NOT NULL,
    due_utc   TEXT NOT NULL,
    done_utc  TEXT,
    PRIMARY KEY (circle_id, id)
""",
    # The budget's burn correction, one row per weekly report that set it (`week`: the report's day, from which it
    # applies): kcal/day added to the burn estimate so the target follows the real weight trend (`coach/weekly.py`).
    # `detail`: the numbers it came from, JSON. A day's budget uses the latest correction on or before that day.
    "burn_correction": """
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    week       TEXT NOT NULL,
    correction INTEGER NOT NULL,
    detail     TEXT NOT NULL,
    PRIMARY KEY (circle_id, week)
""",
    # Bug reports from the app, filed as GitHub issues (`coach/github.py`). Kept here first, so a report GitHub refuses
    # is filed later; `issue_number`/`issue_url` once filed, `error` why the latest try failed.
    "bug_report": """
    person_id    INTEGER NOT NULL REFERENCES person (id),
    id           TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    created_utc  TEXT NOT NULL,
    issue_number INTEGER,
    issue_url    TEXT,
    error        TEXT,
    PRIMARY KEY (person_id, id)
""",
}

INDEXES = (
    "CREATE INDEX health_record_type_start ON health_record (circle_id, type, start_utc)",
    "CREATE INDEX meal_eaten ON meal (circle_id, eaten_utc)",
    "CREATE INDEX weight_measured ON weight (circle_id, measured_utc)",
)

# The tables one circle's code may use (`coach.store.CircleData`), each with the column that says whose a row is: the
# circle, or for what belongs to a person rather than a circle, its owner.
SCOPE = {table: "circle_id" for table in TABLES if table not in ("person", "circle", "pairing_code", "app_token")}
SCOPE["bug_report"] = "person_id"


def create(db) -> None:
    """Makes the tables. Statement by statement: `executescript` would end the transaction this runs in."""
    for name, columns in TABLES.items():
        db.execute(f"CREATE TABLE {name} ({columns}) STRICT")
    for index in INDEXES:
        db.execute(index)


def add_circle(db, now: datetime, time_zone: str = "UTC") -> tuple[int, int]:
    """A new circle with its owner; returns (circle id, owner's person id)."""
    owner = db.execute("INSERT INTO person (time_zone) VALUES (?)", (time_zone,)).lastrowid
    circle = db.execute("INSERT INTO circle (owner_id, created_at) VALUES (?, ?)", (owner, utc_text(now))).lastrowid
    return circle, owner


def utc_text(t: datetime) -> str:
    """Fixed-width UTC text, so stored times sort and compare as strings."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
