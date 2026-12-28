-- The database the invitations server (#74) made, before medicines (#56).
CREATE TABLE person (
    id           INTEGER PRIMARY KEY,
    time_zone    TEXT NOT NULL DEFAULT 'UTC',
    account_name TEXT NOT NULL DEFAULT 'Owner',
    is_admin     INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    totp_secret  TEXT,
    home         TEXT NOT NULL DEFAULT 'simple' CHECK (home IN ('simple', 'full'))
) STRICT;
CREATE TABLE circle (
    id                INTEGER PRIMARY KEY,
    owner_id          INTEGER NOT NULL UNIQUE REFERENCES person (id),
    created_at        TEXT NOT NULL,
    last_upload_at    TEXT,
    first_unlock_at   TEXT,
    meal_times_chosen INTEGER NOT NULL DEFAULT 0 CHECK (meal_times_chosen IN (0, 1)),
    walk_times_chosen INTEGER NOT NULL DEFAULT 0 CHECK (walk_times_chosen IN (0, 1)),
    owner_name        TEXT NOT NULL DEFAULT 'Owner'
) STRICT;
CREATE TABLE membership (
    circle_id              INTEGER NOT NULL REFERENCES circle (id),
    person_id              INTEGER NOT NULL REFERENCES person (id),
    is_primary             INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    is_nearby              INTEGER NOT NULL DEFAULT 0 CHECK (is_nearby IN (0, 1)),
    caregiver_circle_alias TEXT NOT NULL,
    owner_alias            TEXT,
    allowed_at             TEXT,
    joined_at              TEXT,
    ended_at               TEXT,
    ended_by               INTEGER REFERENCES person (id),
    PRIMARY KEY (circle_id, person_id)
) STRICT;
CREATE TABLE invitation (
    token_hash             TEXT PRIMARY KEY NOT NULL,
    circle_id              INTEGER NOT NULL REFERENCES circle (id),
    caregiver_circle_alias TEXT NOT NULL,
    is_primary             INTEGER NOT NULL CHECK (is_primary IN (0, 1)),
    expires_at             TEXT NOT NULL,
    used_by                INTEGER REFERENCES person (id),
    typed_name             TEXT
) STRICT;
CREATE TABLE one_time_code (
    code_hash  TEXT PRIMARY KEY NOT NULL,
    person_id  INTEGER NOT NULL REFERENCES person (id),
    purpose    TEXT NOT NULL CHECK (purpose IN ('pair', 'sign_in')),
    read_only  INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1)),
    expires_at TEXT NOT NULL,
    used_at    TEXT,
    browser    TEXT
) STRICT;
CREATE TABLE web_session (
    token_hash    TEXT PRIMARY KEY NOT NULL,
    person_id     INTEGER NOT NULL REFERENCES person (id),
    browser       TEXT NOT NULL,
    last_visit_at TEXT NOT NULL,
    admin_until   TEXT
) STRICT;
CREATE TABLE sign_in_request (
    id         INTEGER PRIMARY KEY,
    person_id  INTEGER REFERENCES person (id),
    typed_name TEXT,
    browser    TEXT NOT NULL,
    asked_at   TEXT NOT NULL,
    handled_at TEXT,
    CHECK (person_id IS NOT NULL OR typed_name IS NOT NULL)
) STRICT;
CREATE TABLE phone (
    id         INTEGER PRIMARY KEY,
    person_id  INTEGER NOT NULL REFERENCES person (id),
    token_hash TEXT NOT NULL UNIQUE,
    read_only  INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1)),
    paired_at  TEXT NOT NULL,
    revoked_at TEXT
) STRICT;
CREATE TABLE consent (
    id              INTEGER PRIMARY KEY,
    circle_id       INTEGER NOT NULL REFERENCES circle (id),
    asked_about     TEXT NOT NULL,
    agreed          INTEGER NOT NULL CHECK (agreed IN (0, 1)),
    text_version    TEXT NOT NULL,
    answered_at     TEXT NOT NULL,
    who_was_present TEXT NOT NULL,
    withdrawn_at    TEXT,
    CHECK (withdrawn_at IS NULL OR agreed = 1)
) STRICT;
CREATE TABLE circle_module (
    circle_id    INTEGER NOT NULL REFERENCES circle (id),
    module       TEXT NOT NULL,
    is_on        INTEGER NOT NULL CHECK (is_on IN (0, 1)),
    suggested_by TEXT,
    PRIMARY KEY (circle_id, module)
) STRICT;
CREATE TABLE circle_condition (
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    condition  TEXT NOT NULL,
    entered_by INTEGER NOT NULL REFERENCES person (id),
    entered_at TEXT NOT NULL,
    PRIMARY KEY (circle_id, condition)
) STRICT;
CREATE TABLE settings_change (
    id        INTEGER PRIMARY KEY,
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    person_id INTEGER NOT NULL REFERENCES person (id),
    setting   TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    at_utc    TEXT NOT NULL
) STRICT;
CREATE TABLE health_record (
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
) STRICT;
CREATE TABLE body_profile (
    circle_id  INTEGER PRIMARY KEY REFERENCES circle (id),
    sex        TEXT NOT NULL,
    birth_year INTEGER NOT NULL,
    height_cm  REAL NOT NULL
) STRICT;
CREATE TABLE calorie_budget (
    circle_id       INTEGER PRIMARY KEY REFERENCES circle (id),
    deficit         INTEGER NOT NULL,
    floor           INTEGER NOT NULL,
    activity_factor REAL NOT NULL
) STRICT;
CREATE TABLE meal_window (
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    name      TEXT NOT NULL,
    start     TEXT NOT NULL,
    end       TEXT NOT NULL,
    PRIMARY KEY (circle_id, name)
) STRICT;
CREATE TABLE sleep_schedule (
    circle_id       INTEGER PRIMARY KEY REFERENCES circle (id),
    bedtime         TEXT NOT NULL,
    wake            TEXT NOT NULL,
    wind_down_check TEXT
) STRICT;
CREATE TABLE walk_time (
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    time      TEXT NOT NULL,
    PRIMARY KEY (circle_id, time)
) STRICT;
CREATE TABLE meal (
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
) STRICT;
CREATE TABLE notification (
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
) STRICT;
CREATE TABLE weight (
    circle_id       INTEGER NOT NULL REFERENCES circle (id),
    id              TEXT NOT NULL,
    measured_utc    TEXT NOT NULL,
    measured_offset INTEGER NOT NULL,
    weight_kg       REAL NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (circle_id, id)
) STRICT;
CREATE TABLE glucose_rise_dismissed (
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    start_utc   TEXT NOT NULL,
    answered_at TEXT NOT NULL,
    PRIMARY KEY (circle_id, start_utc)
) STRICT;
CREATE TABLE to_do (
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    id        TEXT NOT NULL,
    title     TEXT NOT NULL,
    body      TEXT NOT NULL,
    due_utc   TEXT NOT NULL,
    done_utc  TEXT,
    PRIMARY KEY (circle_id, id)
) STRICT;
CREATE TABLE burn_correction (
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    week       TEXT NOT NULL,
    correction INTEGER NOT NULL,
    detail     TEXT NOT NULL,
    PRIMARY KEY (circle_id, week)
) STRICT;
CREATE TABLE bug_report (
    person_id    INTEGER NOT NULL REFERENCES person (id),
    id           TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    created_utc  TEXT NOT NULL,
    issue_number INTEGER,
    issue_url    TEXT,
    error        TEXT,
    done_at      TEXT,
    PRIMARY KEY (person_id, id)
) STRICT;
CREATE INDEX health_record_type_start ON health_record (circle_id, type, start_utc);
CREATE INDEX meal_eaten ON meal (circle_id, eaten_utc);
CREATE INDEX weight_measured ON weight (circle_id, measured_utc);
CREATE UNIQUE INDEX one_phone ON phone (person_id) WHERE read_only = 0 AND revoked_at IS NULL;
PRAGMA user_version = 16;
