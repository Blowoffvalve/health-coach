CREATE TABLE person (
    id           INTEGER PRIMARY KEY,
    time_zone    TEXT NOT NULL DEFAULT 'UTC',
    account_name TEXT NOT NULL DEFAULT 'Owner',
    is_admin     INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    totp_secret  TEXT,
    home         TEXT NOT NULL DEFAULT 'simple' CHECK (home IN ('simple', 'full')),
    quiet_start  TEXT,
    quiet_end    TEXT,
    digest_cadence TEXT NOT NULL DEFAULT 'daily' CHECK (digest_cadence IN ('daily', 'few_days', 'weekly')),
    delivery     TEXT CHECK (delivery IN ('text', 'text_and_voice')),
    time_zone_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (time_zone_confirmed IN (0, 1)),
    time_zone_declined  TEXT,
    show_time    INTEGER NOT NULL DEFAULT 1 CHECK (show_time IN (0, 1))
) STRICT;
CREATE TABLE circle (
    id                INTEGER PRIMARY KEY,
    owner_id          INTEGER NOT NULL UNIQUE REFERENCES person (id),
    created_at        TEXT NOT NULL,
    last_upload_at    TEXT,
    first_unlock_at   TEXT,
    morning_unlock_at TEXT,
    not_up_after      INTEGER NOT NULL DEFAULT 2 CHECK (not_up_after BETWEEN 0 AND 12),
    meal_times_chosen INTEGER NOT NULL DEFAULT 0 CHECK (meal_times_chosen IN (0, 1)),
    walk_times_chosen INTEGER NOT NULL DEFAULT 0 CHECK (walk_times_chosen IN (0, 1)),
    owner_name        TEXT NOT NULL DEFAULT 'Owner',
    phone_back_at     TEXT
) STRICT;
CREATE TABLE membership (
    circle_id              INTEGER NOT NULL REFERENCES circle (id),
    person_id              INTEGER NOT NULL REFERENCES person (id),
    is_primary             INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    caregiver_circle_alias TEXT NOT NULL,
    owner_alias            TEXT,
    allowed_at             TEXT,
    joined_at              TEXT,
    ended_at               TEXT,
    ended_by               INTEGER REFERENCES person (id),
    wake_me                INTEGER NOT NULL DEFAULT 0 CHECK (wake_me IN (0, 1)),
    not_up                 INTEGER NOT NULL DEFAULT 1 CHECK (not_up IN (0, 1)),
    high_pressure          INTEGER NOT NULL DEFAULT 1 CHECK (high_pressure IN (0, 1)),
    high_pressure_wakes    INTEGER NOT NULL DEFAULT 1 CHECK (high_pressure_wakes IN (0, 1)),
    phone_offline          INTEGER NOT NULL DEFAULT 1 CHECK (phone_offline IN (0, 1)),
    phone_back             INTEGER NOT NULL DEFAULT 1 CHECK (phone_back IN (0, 1)),
    alerts_asked           INTEGER NOT NULL DEFAULT 0 CHECK (alerts_asked IN (0, 1)),
    digest_at              TEXT,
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
CREATE TABLE app_link (
    token_hash TEXT PRIMARY KEY NOT NULL,
    expires_at TEXT NOT NULL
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
    revoked_at TEXT,
    doses_synced_at TEXT
) STRICT;
CREATE TABLE phone_report (
    circle_id           INTEGER PRIMARY KEY REFERENCES circle (id),
    reported_at         TEXT NOT NULL,
    number              INTEGER NOT NULL DEFAULT 0 CHECK (number >= 0),
    health_access       TEXT,
    reads_in_background INTEGER CHECK (reads_in_background IN (0, 1)),
    battery_exempt      INTEGER NOT NULL CHECK (battery_exempt IN (0, 1)),
    can_notify          INTEGER NOT NULL CHECK (can_notify IN (0, 1)),
    can_install         INTEGER NOT NULL CHECK (can_install IN (0, 1)),
    app_version         INTEGER NOT NULL,
    update_version      INTEGER,
    update_outcome      TEXT CHECK (update_outcome IN ('installed', 'installing', 'waits_for_exit', 'not_allowed', 'needs_ok', 'play_protect',
                                                       'cancelled', 'not_downloaded', 'damaged', 'failed')),
    update_at           TEXT,
    maker               TEXT NOT NULL,
    model               TEXT NOT NULL,
    android             TEXT NOT NULL,
    setup_steps         TEXT,
    CHECK ((health_access IS NULL) = (reads_in_background IS NULL)),
    CHECK ((update_version IS NULL) = (update_outcome IS NULL) AND (update_version IS NULL) = (update_at IS NULL))
) STRICT;
CREATE TABLE notifications_off_dismissed (
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    person_id INTEGER NOT NULL REFERENCES person (id),
    PRIMARY KEY (circle_id, person_id)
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
    device_type  TEXT NOT NULL DEFAULT 'unknown' CHECK (device_type IN ('watch', 'band', 'phone', 'scale', 'unknown')),
    PRIMARY KEY (circle_id, key)
) STRICT;
CREATE TABLE typed_blood_pressure (
    circle_id       INTEGER NOT NULL REFERENCES circle (id),
    id              INTEGER NOT NULL,
    measured_utc    TEXT NOT NULL,
    measured_offset INTEGER NOT NULL,
    systolic        INTEGER NOT NULL,
    diastolic       INTEGER NOT NULL CHECK (diastolic < systolic),
    typed_by        INTEGER NOT NULL REFERENCES person (id),
    typed_at        TEXT NOT NULL,
    is_spoken       INTEGER NOT NULL DEFAULT 0 CHECK (is_spoken IN (0, 1)),
    PRIMARY KEY (circle_id, id),
    UNIQUE (circle_id, measured_utc, systolic, diastolic)
) STRICT;
CREATE TABLE blood_pressure_target (
    circle_id INTEGER PRIMARY KEY REFERENCES circle (id),
    systolic  INTEGER NOT NULL,
    diastolic INTEGER NOT NULL
) STRICT;
CREATE TABLE measure_reminder (
    circle_id   INTEGER PRIMARY KEY REFERENCES circle (id),
    is_on       INTEGER NOT NULL CHECK (is_on IN (0, 1)),
    time        TEXT NOT NULL,
    second_time TEXT CHECK (second_time > time),
    weekdays    TEXT NOT NULL CHECK (weekdays <> ''),
    since_utc   TEXT NOT NULL
) STRICT;
CREATE TABLE measure_skipped (
    circle_id  INTEGER PRIMARY KEY REFERENCES circle (id),
    local_date TEXT NOT NULL,
    skipped_at TEXT NOT NULL,
    until_evening INTEGER NOT NULL DEFAULT 0 CHECK (until_evening IN (0, 1))
) STRICT;
CREATE TABLE device_reminder (
    circle_id  INTEGER PRIMARY KEY REFERENCES circle (id),
    days       INTEGER NOT NULL CHECK (days BETWEEN 0 AND 3),
    local_date TEXT NOT NULL,
    shown_from TEXT NOT NULL,
    put_off_at TEXT
) STRICT;
CREATE TABLE watch_set_up (
    circle_id INTEGER PRIMARY KEY REFERENCES circle (id),
    done_on   TEXT NOT NULL,
    done_by   INTEGER NOT NULL REFERENCES person (id),
    done_at   TEXT NOT NULL
) STRICT;
CREATE TABLE first_up (
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    local_date TEXT NOT NULL,
    up_utc     TEXT NOT NULL,
    up_offset  INTEGER NOT NULL,
    PRIMARY KEY (circle_id, local_date)
) STRICT;
CREATE TABLE explained_day (
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    about      TEXT NOT NULL CHECK (about IN ('steps', 'resting_heart_rate', 'sleep', 'weight')),
    local_date TEXT NOT NULL,
    PRIMARY KEY (circle_id, about, local_date)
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
    changed_at   TEXT CHECK (changed_at IS NULL OR deleted_at IS NULL),
    estimate_id  TEXT CHECK (estimate_id IS NULL OR deleted_at IS NULL),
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
CREATE TABLE medicine (
    circle_id     INTEGER NOT NULL REFERENCES circle (id),
    id            INTEGER NOT NULL,
    name          TEXT NOT NULL,
    strength      TEXT NOT NULL,
    directions    TEXT NOT NULL,
    amount        REAL,
    unit          TEXT NOT NULL,
    weekdays      TEXT NOT NULL,
    added_by      INTEGER NOT NULL REFERENCES person (id),
    added_at      TEXT NOT NULL,
    confirmed_by  INTEGER REFERENCES person (id),
    confirmed_at  TEXT,
    planned_until TEXT,
    planned_local TEXT,
    dont_skip     INTEGER NOT NULL DEFAULT 0 CHECK (dont_skip IN (0, 1)),
    paused_at     TEXT,
    removed_at    TEXT,
    count_left    REAL,
    counted_at    TEXT,
    refill_days   INTEGER NOT NULL DEFAULT 7 CHECK (refill_days BETWEEN 1 AND 60),
    refill_told   INTEGER,
    quiet_sound   INTEGER CHECK (quiet_sound IN (0, 1)),
    PRIMARY KEY (circle_id, id),
    CHECK (confirmed_at IS NULL OR (name <> '' AND amount > 0 AND weekdays <> '' AND confirmed_by IS NOT NULL
                                    AND planned_until IS NOT NULL AND planned_local IS NOT NULL)),
    CHECK ((count_left IS NULL) = (counted_at IS NULL))
) STRICT;
CREATE TABLE dose_time (
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    medicine_id INTEGER NOT NULL,
    time        TEXT NOT NULL,
    starts_on   TEXT,
    ends_on     TEXT,
    PRIMARY KEY (circle_id, medicine_id, time),
    FOREIGN KEY (circle_id, medicine_id) REFERENCES medicine (circle_id, id)
) STRICT;
CREATE TABLE dose (
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    medicine_id INTEGER NOT NULL,
    due_local   TEXT NOT NULL,
    due_utc     TEXT NOT NULL,
    amount      REAL NOT NULL,
    reminders   INTEGER NOT NULL DEFAULT 0,
    reminded_at TEXT,
    answer      TEXT CHECK (answer IN ('taken', 'not_taken')),
    answered_at TEXT,
    answered_by INTEGER REFERENCES person (id),
    alert_id    INTEGER,
    step        INTEGER CHECK (step BETWEEN 1 AND 4),
    overdue_at  TEXT,
    missed_at   TEXT,
    PRIMARY KEY (circle_id, medicine_id, due_local),
    FOREIGN KEY (circle_id, medicine_id) REFERENCES medicine (circle_id, id),
    FOREIGN KEY (circle_id, alert_id) REFERENCES alert (circle_id, id),
    CHECK ((answer IS NULL) = (answered_at IS NULL) AND (answer IS NULL) = (answered_by IS NULL))
) STRICT;
CREATE TABLE medicine_reminders (
    circle_id   INTEGER PRIMARY KEY REFERENCES circle (id),
    highest     TEXT NOT NULL CHECK (highest IN ('lock_screen', 'sound', 'spoken_alarm')),
    sound_after INTEGER NOT NULL,
    speak_after INTEGER NOT NULL,
    wait_spoken INTEGER NOT NULL,
    wait_sound  INTEGER NOT NULL,
    wait_quiet  INTEGER NOT NULL,
    show_name   INTEGER NOT NULL CHECK (show_name IN (0, 1)),
    full_screen INTEGER NOT NULL DEFAULT 1 CHECK (full_screen IN (0, 1))
) STRICT;
CREATE TABLE spoken_sentence (
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    medicine_id INTEGER NOT NULL,
    part_of_day TEXT NOT NULL,
    sentence    TEXT NOT NULL,
    PRIMARY KEY (circle_id, medicine_id, part_of_day, sentence),
    FOREIGN KEY (circle_id, medicine_id) REFERENCES medicine (circle_id, id)
) STRICT;
CREATE TABLE alert (
    circle_id      INTEGER NOT NULL REFERENCES circle (id),
    id             INTEGER NOT NULL,
    opened_at      TEXT NOT NULL,
    everyone_at    TEXT,
    checking_by    INTEGER REFERENCES person (id),
    checking_since TEXT,
    ended_at       TEXT,
    kind           TEXT NOT NULL DEFAULT 'missed_dose' CHECK (kind IN ('missed_dose', 'not_up', 'high_pressure', 'phone_offline')),
    about_day      TEXT,
    about_at       TEXT,
    back_at        TEXT,
    PRIMARY KEY (circle_id, id),
    CHECK ((checking_by IS NULL) = (checking_since IS NULL))
) STRICT;
CREATE TABLE lab_report (
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    id         INTEGER NOT NULL,
    tested_on  TEXT NOT NULL,
    added_by   INTEGER NOT NULL REFERENCES person (id),
    added_at   TEXT NOT NULL,
    removed_at TEXT,
    removed_by INTEGER REFERENCES person (id),
    PRIMARY KEY (circle_id, id),
    CHECK ((removed_at IS NULL) = (removed_by IS NULL))
) STRICT;
CREATE TABLE lab_picture (
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    report_id INTEGER NOT NULL,
    page      INTEGER NOT NULL,
    mime      TEXT NOT NULL CHECK (mime IN ('image/jpeg', 'image/png', 'image/webp')),
    picture   BLOB NOT NULL,
    PRIMARY KEY (circle_id, report_id, page),
    FOREIGN KEY (circle_id, report_id) REFERENCES lab_report (circle_id, id)
) STRICT;
CREATE TABLE time_off (
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    off_at    TEXT NOT NULL,
    on_at     TEXT,
    add_days  INTEGER CHECK (add_days IN (0, 1)),
    PRIMARY KEY (circle_id, off_at),
    CHECK (on_at IS NOT NULL OR add_days IS NULL)
) STRICT;
CREATE TABLE deleted_circle (
    id         INTEGER PRIMARY KEY,
    deleted_at TEXT NOT NULL
) STRICT;
CREATE TABLE speech_cost (
    month TEXT PRIMARY KEY NOT NULL,
    usd   REAL NOT NULL
) STRICT;
CREATE TABLE admin_message (
    chore   TEXT PRIMARY KEY NOT NULL,
    sent_at TEXT NOT NULL
) STRICT;
CREATE TABLE push_subscription (
    endpoint     TEXT PRIMARY KEY NOT NULL,
    person_id    INTEGER NOT NULL REFERENCES person (id),
    session_hash TEXT NOT NULL,
    created_at   TEXT NOT NULL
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
CREATE INDEX dose_due ON dose (circle_id, due_utc);
CREATE UNIQUE INDEX one_open_alert ON alert (circle_id, kind) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX one_phone ON phone (person_id) WHERE read_only = 0 AND revoked_at IS NULL;
CREATE UNIQUE INDEX off_once ON time_off (circle_id) WHERE on_at IS NULL;
PRAGMA user_version = 62;
