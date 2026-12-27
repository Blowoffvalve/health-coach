-- The database as the single-user server made it, just before circles (#68). Only for testing the upgrade.
-- `read_only` 1: the code pairs a read-only token (below).
CREATE TABLE IF NOT EXISTS pairing_code (
    code_hash  TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    read_only  INTEGER NOT NULL DEFAULT 0
);
-- Tokens never expire. `read_only` 1: GET requests only, and not the notification stream (it marks messages delivered,
-- taking them from the phone): for looking at the data from the Mac without being able to change it.
CREATE TABLE IF NOT EXISTS app_token (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    read_only  INTEGER NOT NULL DEFAULT 0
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
    received_at  TEXT NOT NULL,
    detail       TEXT
);
CREATE INDEX IF NOT EXISTS sample_type_start ON sample (type, start_utc);
CREATE INDEX IF NOT EXISTS sample_record_id ON sample (record_id);
-- Latest value the phone reported, e.g. phone_zone: the zone "today" follows when a request doesn't name one.
CREATE TABLE IF NOT EXISTS phone_state (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- The user's body measurements, one row: the budget's burn estimate when Fitbit burn is missing or stale, and the rate
-- for the rest of the day when it is not. A logged weight measured after `updated_at`, and newer than any other,
-- replaces `weight_kg` and moves `updated_at` to when it was measured; one measured before the last change doesn't.
CREATE TABLE IF NOT EXISTS profile (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    sex        TEXT NOT NULL,
    age        INTEGER NOT NULL,
    height_cm  REAL NOT NULL,
    weight_kg  REAL NOT NULL,
    updated_at TEXT NOT NULL
);
-- The budget's settings, one row; no row means BUDGET_DEFAULTS. updated_at: when the user last changed them.
CREATE TABLE IF NOT EXISTS budget_setting (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    deficit         INTEGER NOT NULL,
    floor           INTEGER NOT NULL,
    activity_factor REAL NOT NULL,
    updated_at      TEXT NOT NULL
);
-- The user's usual meal windows, one row each, times as local HH:MM. A phone_state row 'meal_windows_set' marks that
-- the user has chosen them, so no rows after that means "no prompts", not "not asked yet".
CREATE TABLE IF NOT EXISTS meal_window (
    name  TEXT PRIMARY KEY,
    start TEXT NOT NULL,
    end   TEXT NOT NULL
);
-- The user's set sleep times, one row, as local HH:MM: bedtime and wake time. The window may cross midnight. No row means
-- not asked yet. `wind_down_check`: the device or routine check the wind-down reminder names, if the user set one.
CREATE TABLE IF NOT EXISTS sleep_setting (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    bedtime TEXT NOT NULL,
    wake    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    wind_down_check TEXT
);
-- One row per logged meal. `eaten_utc` is when it was eaten; `eaten_offset` the phone's UTC offset then, in
-- seconds, so the meal keeps its local time. `items` is a JSON list of {"name", "kcal"}. A deleted meal keeps its
-- row with `deleted_at` set, so an upload retried after the delete can't bring it back. `notes` is a JSON list of what
-- the user said the estimate got wrong, oldest first; null if nothing. `not_eaten` is a JSON list, as `items`, of what
-- the user took off the estimate because they didn't eat it; null if nothing.
CREATE TABLE IF NOT EXISTS meal (
    id           TEXT PRIMARY KEY,
    eaten_utc    TEXT NOT NULL,
    eaten_offset INTEGER NOT NULL,
    caption      TEXT,
    items        TEXT NOT NULL,
    total_kcal   INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    deleted_at   TEXT,
    notes        TEXT,
    not_eaten    TEXT
);
CREATE INDEX IF NOT EXISTS meal_eaten ON meal (eaten_utc);
-- One row per call to the meal-estimate model, failed ones too: how long the user waits on the model.
CREATE TABLE IF NOT EXISTS estimate_call (
    at_utc TEXT NOT NULL,
    ms     INTEGER NOT NULL,
    ok     INTEGER NOT NULL,
    error  TEXT
);
CREATE INDEX IF NOT EXISTS estimate_call_at ON estimate_call (at_utc);
-- One row per notification sent to the phone, in the order sent: `id` is the stream's event id. `key` is the engine's
-- name for it (null for test messages), unique so a prompt goes out once. `local_date` is the phone's day when it was
-- sent, for the daily cap. Past `expires_utc` it is no longer delivered. `delivered_utc`: when the phone confirmed it.
CREATE TABLE IF NOT EXISTS notification (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL,
    key           TEXT UNIQUE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    screen        TEXT NOT NULL,
    created_utc   TEXT NOT NULL,
    local_date    TEXT NOT NULL,
    expires_utc   TEXT NOT NULL,
    delivered_utc TEXT
);
-- One row per weight the user typed in. `measured_utc` is when they weighed; `measured_offset` the phone's UTC offset
-- then, in seconds. `id` is the phone's, so a retried upload doesn't add the weight twice.
CREATE TABLE IF NOT EXISTS weight (
    id              TEXT PRIMARY KEY,
    measured_utc    TEXT NOT NULL,
    measured_offset INTEGER NOT NULL,
    weight_kg       REAL NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS weight_measured ON weight (measured_utc);
-- When the phone's screen was unlocked: a sign the user is up when nothing else says so (the Fitbit charging overnight,
-- the phone on the nightstand). Kept for UNLOCKS_KEPT.
CREATE TABLE IF NOT EXISTS phone_unlock (
    at_utc TEXT PRIMARY KEY
);
-- When the user wants a walk reminder, one row per time of day, as local HH:MM. A phone_state row 'walk_times_set' marks
-- that the user has chosen, so no rows after that means "no reminder", not "not asked yet".
CREATE TABLE IF NOT EXISTS walk_time (
    time TEXT PRIMARY KEY
);
-- Rises in glucose the user answered "I didn't eat" for, by when the rise started: the coach asks about them no more.
CREATE TABLE IF NOT EXISTS rise_declined (
    start_utc   TEXT PRIMARY KEY,
    answered_at TEXT NOT NULL
);
-- What the user has to do later, so they never have to remember it: due from `due_utc`, listed on Home and notified
-- once, until `done_utc`. The server schedules each from the data (`_schedule_reminders`); `id` names the reminder.
CREATE TABLE IF NOT EXISTS reminder (
    id       TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    body     TEXT NOT NULL,
    due_utc  TEXT NOT NULL,
    done_utc TEXT
);
-- The budget's burn correction, one row per weekly report that set it (`week`: the report's day, from which it
-- applies): kcal/day added to the burn estimate so the target follows the real weight trend (`coach/weekly.py`).
-- `detail`: the numbers it came from, JSON. A day's budget uses the latest correction on or before that day.
CREATE TABLE IF NOT EXISTS recalibration (
    week       TEXT PRIMARY KEY,
    correction INTEGER NOT NULL,
    at_utc     TEXT NOT NULL,
    detail     TEXT NOT NULL
);
-- Bug reports from the app, filed as GitHub issues (`coach/github.py`). Kept here first, so a report GitHub refuses
-- is filed later (`file_bugs`); `issue_number`/`issue_url` once filed, `error` why the latest try failed.
CREATE TABLE IF NOT EXISTS bug_report (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    created_utc  TEXT NOT NULL,
    issue_number INTEGER,
    issue_url    TEXT,
    error        TEXT
);
-- Proposals the engine kept back while the user slept: `held` 1 for a summary waiting for wake (deleted once sent),
-- 0 for a prompt dropped for good. Its key then counts as used, so the prompt can't go out late.
CREATE TABLE IF NOT EXISTS quiet (
    key    TEXT PRIMARY KEY,
    kind   TEXT NOT NULL,
    title  TEXT NOT NULL,
    body   TEXT NOT NULL,
    screen TEXT NOT NULL,
    at_utc TEXT NOT NULL,
    held   INTEGER NOT NULL
);
