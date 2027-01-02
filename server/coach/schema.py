"""The database's tables. The agreed model for all of them is in issue #50.

Every table is STRICT (a value of the wrong type is refused), every yes/no column is checked to be 0 or 1, and every
link is a foreign key; `tests/test_circles.py` fails on a table that isn't. A table holding a circle's data has the
circle's id in its key, but for `notification`, `consent` and `settings_change`, whose ids are the server's own. Times are UTC text of one width (`utc_text`), so they sort and compare as strings."""
from datetime import datetime, timezone

# PRAGMA user_version. 0: new, or from the single-user server (before #68). 1 to 23: from servers no database is left of; `coach.upgrade`
# refuses them. 24: the turning-off server's, before medicine reminders were a ladder (#133). 25 and 26: the ladder server's, before a
# medicine's times could change (#150). 27 and 28: that server's, before first up and "not up yet" (#137). 29 and 30: that server's,
# before blood pressure (#155). 31 and 32: that server's, before reminders to measure it (#157). 33 and 34: that server's, before records said
# what measured them (#163). 35 and 36: that server's, before phones reported their settings (#130). 37 and 38: that server's, before the reminder
# that a watch or band stopped sending (#166). 39 and 40: that server's, before a day could have a
# reason (#138). 41 and 42: that server's, before a reading could be said aloud (#158). 43 and 44: that server's, before the guided setup (#132).
# 45 and 46: that server's, before measuring could be put off until the evening (#188). 47 and 48: that server's, before caregivers
# confirmed their time zone (#93). 49 and 50: that server's, before a phone's reports were numbered (#226). 51 and 52: that server's, before
# caregivers were told that a phone is offline (#179). 53 and 54: that server's, before they were told that notifications are off (#267).
# 55 and 56: that server's, before the server kept what it told the admin through ntfy (#219).
# 57 and 58: that server's, before a meal kept when it was last changed (#181).
# 59 and 60: that server's, before the medicine alarm's full screen was a choice (#111).
# 61 and 62: that server's, before caregivers could be told about glucose (#327).
# 63: upgraded to this schema, but the file still has the old rows in its free space (`coach.upgrade` rebuilds it). 64: this schema.
UPGRADED, VERSION = 63, 64

# What an owner is called until someone names them. Also the DEFAULT of the name columns below: whoever was there before
# #69 was an owner.
UNNAMED = "Owner"

# The two versions of Home, the app's first screen.
HOMES = SIMPLE, FULL = "simple", "full"

# What a `one_time_code` does.
PAIR, SIGN_IN = "pair", "sign_in"

# The to-do that asks the admin, once, to set up their authenticator.
SET_UP_ADMIN = "admin-sign-in"

# To-dos that upgrades gave the circles there were then, and that may still be open: is the birth year worked out from
# your age right, and there are medicine reminders, and blood pressure, now.
CONFIRM_BIRTH_YEAR, NEW_MEDICATION, NEW_BLOOD_PRESSURE = "confirm-birth-year", "new-medication", "new-blood-pressure"

# The modules a circle can switch off (issue #51 lists what each covers).
MODULES = ("glucose", "meals", "weigh_in", "walk", "sleep", "medication", "blood_pressure")

# What can have measured a health record, as Health Connect tells the phone.
UNKNOWN_DEVICE = "unknown"
DEVICE_TYPES = ("watch", "band", "phone", "scale", UNKNOWN_DEVICE)

# How messages reach someone.
TEXT, TEXT_AND_VOICE = "text", "text_and_voice"

# How often a caregiver gets a digest, and how many days each covers.
CADENCES = {"daily": 1, "few_days": 3, "weekly": 7}

TABLES = {
    # Anyone in the system: what they may see follows from `circle.owner_id`, `membership` and `is_admin`
    # (`Store.roles`), and one person can be all three. `account_name` is for the admin only, on their page and in what their app tells them: circles have their
    # own names for people. An owner's phone keeps `time_zone` up to date as they travel: it decides when their day
    # starts, when a request doesn't name a zone. A caregiver without such a phone says it is right (`time_zone_confirmed`), and `time_zone_declined`
    # is where a browser was when they kept theirs. `show_time`: the owners whose data they see may see their time, never the zone.
    # `totp_secret`: an admin's authenticator, null until they set one up. `home`:
    # which Home their app shows (`HOMES`). `quiet_start` to `quiet_end` (local HH:MM, both or neither): when alerts wait.
    # `digest_cadence`: how often they get a digest (`CADENCES`), the same for every circle they are in.
    # `delivery`: how messages reach them, null until they choose (`Store.preferences` has the default).
    "person": """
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
""",
    # One owner's data. `owner_name`: the owner's, for whoever hasn't given them a name of their own
    # (`membership.owner_alias`). `last_upload_at`: when the phone last sent health records. `first_unlock_at`: the
    # phone's first unlock after the set wake time, today's once there is one: a sign the owner is up when nothing else
    # says so (the Fitbit charging overnight, the phone on the nightstand). `morning_unlock_at`: likewise since the morning began,
    # which is earlier (`coach/first_up.py`). `not_up_after`: how many hours after their usual time caregivers are told that the owner
    # isn't up yet, 0 for never. The `chosen` columns tell "wants none" from "not asked yet".
    # `phone_back_at`: when the owner's phone was last back after being silent for long (`CircleCoach.is_in_touch`).
    "circle": """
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
""",
    # A caregiver's place in a circle; the owner has none. `allowed_at`: when the owner allowed them; until then they see
    # nothing. `ended_by`: who ended it, for the admin page only. An owner who did has to allow them back, so it
    # stays the owner until then, even if someone else ends it again while they wait.
    # `caregiver_circle_alias` is what this circle calls the caregiver, `owner_alias` what this caregiver calls
    # the owner ("Mum"). A row stays when it ends, so who comes back can be told from who is new.
    # `wake_me`: alerts about this owner go through the caregiver's quiet hours. `not_up`: they want the alert that
    # the owner isn't up yet. `high_pressure`: likewise about a very high blood pressure, and `high_pressure_wakes`: also in their quiet
    # hours. `phone_offline`: likewise that the owner's phone has been offline for long, and `phone_back` that it is back.
    # `glucose`: they want to be told of low and very high glucose, which nobody is until they say so.
    # `alerts_asked`: they have been asked which alerts they want. `digest_at`: when their last digest ended.
    "membership": """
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
    glucose                INTEGER NOT NULL DEFAULT 0 CHECK (glucose IN (0, 1)),
    alerts_asked           INTEGER NOT NULL DEFAULT 0 CHECK (alerts_asked IN (0, 1)),
    digest_at              TEXT,
    PRIMARY KEY (circle_id, person_id)
""",
    # The owner's link asking someone to join, by the hash of its secret; it works once, until `expires_at`. The name and
    # `is_primary` go to their membership. `used_by`: who joined with it, and `typed_name` the name they gave: what the owner
    # has to go by when a link reached the wrong person. Deleted once expired unused, or once the owner has answered.
    "invitation": """
    token_hash             TEXT PRIMARY KEY NOT NULL,
    circle_id              INTEGER NOT NULL REFERENCES circle (id),
    caregiver_circle_alias TEXT NOT NULL,
    is_primary             INTEGER NOT NULL CHECK (is_primary IN (0, 1)),
    expires_at             TEXT NOT NULL,
    used_by                INTEGER REFERENCES person (id),
    typed_name             TEXT
""",
    # Pairing codes and sign-in links, by the hash of the secret; `purpose` says which. Each works once, until
    # `expires_at`, when the row is deleted. A pairing code goes when used; a used link stays until then: `used_at` and `browser` tell the admin when and
    # in which browser it was opened. `read_only` 1: the code pairs a read-only token (below).
    "one_time_code": """
    code_hash  TEXT PRIMARY KEY NOT NULL,
    person_id  INTEGER NOT NULL REFERENCES person (id),
    purpose    TEXT NOT NULL CHECK (purpose IN ('pair', 'sign_in')),
    read_only  INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1)),
    expires_at TEXT NOT NULL,
    used_at    TEXT,
    browser    TEXT
""",
    # A link from the admin to the page with the app, by the hash of its secret. It gives the app and nothing else, so it is nobody's in
    # particular and works any number of times, until `expires_at`, when the row is deleted.
    "app_link": """
    token_hash TEXT PRIMARY KEY NOT NULL,
    expires_at TEXT NOT NULL
""",
    # A browser someone signed in on, by the hash of its cookie. Ends 30 days after `last_visit_at`, or when signed out,
    # and is deleted then. `admin_until`: how long it may use the admin page at most since the last authenticator code.
    "web_session": """
    token_hash    TEXT PRIMARY KEY NOT NULL,
    person_id     INTEGER NOT NULL REFERENCES person (id),
    browser       TEXT NOT NULL,
    last_visit_at TEXT NOT NULL,
    admin_until   TEXT
""",
    # Someone asked for a new sign-in link. `person_id` when the server knows who, else `typed_name`: what they typed,
    # unchecked. Deleted 30 days after.
    "sign_in_request": """
    id         INTEGER PRIMARY KEY,
    person_id  INTEGER REFERENCES person (id),
    typed_name TEXT,
    browser    TEXT NOT NULL,
    asked_at   TEXT NOT NULL,
    handled_at TEXT,
    CHECK (person_id IS NOT NULL OR typed_name IS NOT NULL)
""",
    # A person's phone, and the hash of the token it signs in with, which works until `revoked_at`. `doses_synced_at`: when it last sent
    # the answers it had and was given the medicines to remind of; null for an app from before the phone reminded by itself. One in use per person
    # (the index one_phone): pairing a new one revokes the old. `read_only` 1 isn't a phone but a token for looking at the
    # data from the Mac without being able to change it: GET requests only, not the notification stream (it marks messages
    # delivered, taking them from the phone), and only the admin's own circle.
    "phone": """
    id         INTEGER PRIMARY KEY,
    person_id  INTEGER NOT NULL REFERENCES person (id),
    token_hash TEXT NOT NULL UNIQUE,
    read_only  INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1)),
    paired_at  TEXT NOT NULL,
    revoked_at TEXT,
    doses_synced_at TEXT
""",
    # What the owner's phone last said about itself (`coach/phones.py`), for the admin page: settings and versions, never a reading. Caregivers
    # see only when `can_notify` is off (`coach/notifications_off.py`). It goes
    # when that phone is unpaired. `health_access`: a JSON object of the health records the app asks for, each true if it may read them; that
    # and `reads_in_background` are null when Health Connect didn't answer. `app_version`: the build's number, which only rises.
    # The `update_` columns are how the app's last update went, null before there was one. `setup_steps`: a JSON object of the steps of the
    # guided setup that the columns before it don't tell, each true once done; null from an app from before there was one (#132).
    # `number`: which of the phone's reports it is, as they can arrive out of order; 0 from an app that doesn't number them.
    "phone_report": """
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
""",
    # The caregivers who said OK to the card that notifications are off on the owner's phone (`coach/notifications_off.py`). All go once the
    # phone says that they are on, and a caregiver's own when their access ends.
    "notifications_off_dismissed": """
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    person_id INTEGER NOT NULL REFERENCES person (id),
    PRIMARY KEY (circle_id, person_id)
""",
    # What the owner answered to each kind of use (`coach/consent.py`), the latest row of each being the one that counts;
    # none: not asked yet, which is a no. Without a yes to the required one, nothing about them is stored. A row is never
    # changed but for `withdrawn_at`, when a yes was taken back. `who_was_present`: as typed; empty when the app didn't ask,
    # as when a choice is changed later. `text_version` is 'before-asking' for an owner who used the app before it asked (#71).
    "consent": """
    id              INTEGER PRIMARY KEY,
    circle_id       INTEGER NOT NULL REFERENCES circle (id),
    asked_about     TEXT NOT NULL,
    agreed          INTEGER NOT NULL CHECK (agreed IN (0, 1)),
    text_version    TEXT NOT NULL,
    answered_at     TEXT NOT NULL,
    who_was_present TEXT NOT NULL,
    withdrawn_at    TEXT,
    CHECK (withdrawn_at IS NULL OR agreed = 1)
""",
    # Which `MODULES` are on for a circle; one without a row is off, and nobody has decided on it yet. Off, its prompts,
    # settings and screens go; its data stays (`engine.NEEDS`). `suggested_by`: what suggested it when someone last
    # decided (ids from `coach/suggest.py`, comma-separated), so a suggestion turned down comes back only for something
    # new. Health data, as `circle_condition` is: never for an admin outside the circle.
    "circle_module": """
    circle_id    INTEGER NOT NULL REFERENCES circle (id),
    module       TEXT NOT NULL,
    is_on        INTEGER NOT NULL CHECK (is_on IN (0, 1)),
    suggested_by TEXT,
    PRIMARY KEY (circle_id, module)
""",
    # The owner's conditions, as ids from `coach/suggest.py`, and who entered each. Used only to suggest modules.
    "circle_condition": """
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    condition  TEXT NOT NULL,
    entered_by INTEGER NOT NULL REFERENCES person (id),
    entered_at TEXT NOT NULL,
    PRIMARY KEY (circle_id, condition)
""",
    # Who changed which setting, and when: one row per save that changed something (`CircleCoach.change_setting`). The values
    # are JSON, null for conditions and the body profile (it says only that they changed) and for what wasn't set before.
    "settings_change": """
    id        INTEGER PRIMARY KEY,
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    person_id INTEGER NOT NULL REFERENCES person (id),
    setting   TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    at_utc    TEXT NOT NULL
""",
    # One row per Health Connect record. `key` is the record's id, or source|type|start when it has none, so re-uploads
    # replace rather than add. Offsets are the record's own, in seconds. `device_type`: what measured it, one of DEVICE_TYPES; unknown for
    # records from before #163 and from an app that doesn't say. `received_at`: the latest time it was sent, but for glucose the first time with this value. Whether that is a watch or band: `coach/devices.py`.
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
    device_type  TEXT NOT NULL DEFAULT 'unknown' CHECK (device_type IN ('watch', 'band', 'phone', 'scale', 'unknown')),
    PRIMARY KEY (circle_id, key)
""",
    # Blood pressure someone typed in, in mmHg; what devices send is in `health_record`. `measured_offset`: the owner's UTC offset then, in
    # seconds. The same numbers at the same minute are the same reading.
    # `is_spoken`: the owner said it aloud (#158), instead of anyone typing it.
    "typed_blood_pressure": """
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
""",
    # The blood pressure target the owner or a primary caregiver confirmed; no row: nobody has.
    "blood_pressure_target": """
    circle_id INTEGER PRIMARY KEY REFERENCES circle (id),
    systolic  INTEGER NOT NULL,
    diastolic INTEGER NOT NULL
""",
    # When the owner is reminded to measure their blood pressure (`coach/measuring.py`); no row: nobody has turned it on. `time` and
    # `second_time` are local HH:MM, `weekdays` as in `medicine`. `since_utc`: when this was saved; a time before that isn't asked about.
    "measure_reminder": """
    circle_id   INTEGER PRIMARY KEY REFERENCES circle (id),
    is_on       INTEGER NOT NULL CHECK (is_on IN (0, 1)),
    time        TEXT NOT NULL,
    second_time TEXT CHECK (second_time > time),
    weekdays    TEXT NOT NULL CHECK (weekdays <> ''),
    since_utc   TEXT NOT NULL
""",
    # The latest day, on their own clock, on which the owner put measuring off. `until_evening`: they were told that it comes back that
    # evening; otherwise it was until another day.
    "measure_skipped": """
    circle_id  INTEGER PRIMARY KEY REFERENCES circle (id),
    local_date TEXT NOT NULL,
    skipped_at TEXT NOT NULL,
    until_evening INTEGER NOT NULL DEFAULT 0 CHECK (until_evening IN (0, 1))
""",
    # The reminder that the owner's watch or band stopped sending (`coach/silent_device.py`), once there has been one. `days`: on how many days
    # it has come in this silence, 0 once readings came again; `local_date`: the latest, on their own clock; `shown_from`: since when it was
    # there; `put_off_at`: when they last put it off that day.
    "device_reminder": """
    circle_id  INTEGER PRIMARY KEY REFERENCES circle (id),
    days       INTEGER NOT NULL CHECK (days BETWEEN 0 AND 3),
    local_date TEXT NOT NULL,
    shown_from TEXT NOT NULL,
    put_off_at TEXT
""",
    # When someone last said that the owner's watch was set up with a cuff, and the owner's day then. No row: nobody has.
    "watch_set_up": """
    circle_id INTEGER PRIMARY KEY REFERENCES circle (id),
    done_on   TEXT NOT NULL,
    done_by   INTEGER NOT NULL REFERENCES person (id),
    done_at   TEXT NOT NULL
""",
    # The day's first sign that the owner was up (`coach/first_up.py`), and the UTC offset there then, in seconds: at most one a day, by
    # the date where they were. Kept for as long as the circle, for what is usual and how that changes.
    "first_up": """
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    local_date TEXT NOT NULL,
    up_utc     TEXT NOT NULL,
    up_offset  INTEGER NOT NULL,
    PRIMARY KEY (circle_id, local_date)
""",
    # A day whose steps, resting heart rate, sleep or weight someone left out (`coach/nudges.py`): it causes no nudge, and what is
    # usual leaves it out. Who did so, and which days one tap added, is in `settings_change`: undoing that tap deletes them here. Kept as long as the circle: the readings of that day are too.
    "explained_day": """
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    about      TEXT NOT NULL CHECK (about IN ('steps', 'resting_heart_rate', 'sleep', 'weight')),
    local_date TEXT NOT NULL,
    PRIMARY KEY (circle_id, about, local_date)
""",
    # The owner's body, with their newest `weight`: the budget's burn estimate when measured burn is missing or stale, and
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
    # The set sleep times, as local HH:MM; the window may cross midnight. No row means not asked yet. `wind_down_check`: the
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
    # `changed_at`: when the owner made the last change to it, which can be days before it arrived; null if there was none. `estimate_id`: the
    # phone's id for the last new estimate, so that one asked for again after a lost answer isn't made twice.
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
    changed_at   TEXT CHECK (changed_at IS NULL OR deleted_at IS NULL),
    estimate_id  TEXT CHECK (estimate_id IS NULL OR deleted_at IS NULL),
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
    # `expires_utc` it is no longer delivered. `delivered_utc`: when the phone confirmed it. A caregiver's (kind 'access',
    # `coach/access.py`; 'refill', 'digest' and 'outcome', `coach/medication.py` and `coach/alerts.py`) wait on their web page
    # until they tap OK, which sets `delivered_utc`. So do 'glucose_low' and 'glucose_high', whose `body` is the reading as JSON and whose `key`
    # ends with the time of the one it began with (`coach/glucose_notices.py`). Kind 'alert' is a caregiver's too: 'held' during their quiet hours,
    # delivered once a push service has taken it.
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
    # Weights typed in; what devices send is in `health_record`, and the newest of both is the current weight. `measured_offset` is the phone's UTC offset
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
    # once, until `done_utc`. Also how they are told and asked about who joins and leaves (`coach/access.py`). The server
    # schedules the others from the data; `id` names it. The routes call these reminders.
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
    # The owner's medicines, as someone entered or photographed them. Nothing happens with one until a person has checked every
    # line of it (`confirmed_at`): then it doesn't change any more, and another dose or time is another medicine. `strength` and
    # `directions` (what the label says) are text as printed; `amount` is how many `unit`s a dose is, null while nobody has said.
    # `weekdays`: the days it is taken, 1 for Monday. `planned_until`: up to when its doses are in `dose`, and `planned_local`
    # the same on the owner's clock then, so a flight that jumps over a dose's time doesn't lose it. `dont_skip`: caregivers
    # are alerted after one missed dose. `count_left` is how many there were at `counted_at`, null until someone says; doses
    # planned since come off it (`Medicine.left`). `refill_days`: how many days before running out to say so, and
    # `refill_told` the latest such notice given since the count. `quiet_sound`: whether it may make a sound during the owner's quiet
    # hours, null until someone is asked, which is a no. A removed one stays, for its doses.
    "medicine": """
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
""",
    # When a medicine is taken, as local HH:MM. `starts_on`: the first day of a time that was changed to, if that is still to come or was;
    # `ends_on`: the last day of one that was changed from (`medicines.Schedule`).
    "dose_time": """
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    medicine_id INTEGER NOT NULL,
    time        TEXT NOT NULL,
    starts_on   TEXT,
    ends_on     TEXT,
    PRIMARY KEY (circle_id, medicine_id, time),
    FOREIGN KEY (circle_id, medicine_id) REFERENCES medicine (circle_id, id)
""",
    # One row per planned dose, from when it is due. `due_local` (YYYY-MM-DDTHH:MM on the owner's clock) is in the key, so a
    # time that comes round again after a flight isn't a second dose. `reminded_at`: since when someone is asked about it, null if
    # nobody is. `step`: how far its reminder had got when it was answered, or has got (`medicines.STEPS`), as the phone said.
    # `reminders`: how many the server itself sent, to an app that doesn't remind by itself. `answer`: null until someone says.
    # `overdue_at`: when the server found it had had its time, and `missed_at` when it decided that it was missed.
    # `alert_id`: the alert that told caregivers about it.
    "dose": """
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
""",
    # How medicine reminders reach the owner; no row means `medicines.Ladder`'s defaults, whose columns these are. `show_name`: whether
    # the home and lock screens name the medicine. `full_screen`: whether the spoken alarm lights up and fills a locked phone's screen.
    "medicine_reminders": """
    circle_id   INTEGER PRIMARY KEY REFERENCES circle (id),
    highest     TEXT NOT NULL CHECK (highest IN ('lock_screen', 'sound', 'spoken_alarm')),
    sound_after INTEGER NOT NULL,
    speak_after INTEGER NOT NULL,
    wait_spoken INTEGER NOT NULL,
    wait_sound  INTEGER NOT NULL,
    wait_quiet  INTEGER NOT NULL,
    show_name   INTEGER NOT NULL CHECK (show_name IN (0, 1)),
    full_screen INTEGER NOT NULL DEFAULT 1 CHECK (full_screen IN (0, 1))
""",
    # Sentences a model wrote for the spoken alarm of a medicine, for one part of the day (`medicines.part_of_day`), each checked.
    "spoken_sentence": """
    circle_id   INTEGER NOT NULL REFERENCES circle (id),
    medicine_id INTEGER NOT NULL,
    part_of_day TEXT NOT NULL,
    sentence    TEXT NOT NULL,
    PRIMARY KEY (circle_id, medicine_id, part_of_day, sentence),
    FOREIGN KEY (circle_id, medicine_id) REFERENCES medicine (circle_id, id)
""",
    # Something caregivers were told to check on (`coach/alerts.py`), open until `ended_at`; one of each `kind` at a time per
    # circle. `about_day`: the owner's day they aren't up on yet, the latest they were told of. `about_at`:
    # when the very high blood pressure was measured, the latest they were told of; null once that reading was removed. For an offline phone: when it was last in touch,
    # and `back_at` when it was back, which can be long after the alert ended, or when coach was turned off. `checking_by`: who said they would, since
    # `checking_since`. `everyone_at`: when it went past the primary caregivers.
    "alert": """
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
""",
    # A lab report, kept as pictures only (`coach/labs.py`): nothing reads what is on them. `tested_on`: the day of the test, as the person
    # who added it gave it. A removed one stays without its pictures, so its id can't come to mean another report.
    "lab_report": """
    circle_id  INTEGER NOT NULL REFERENCES circle (id),
    id         INTEGER NOT NULL,
    tested_on  TEXT NOT NULL,
    added_by   INTEGER NOT NULL REFERENCES person (id),
    added_at   TEXT NOT NULL,
    removed_at TEXT,
    removed_by INTEGER REFERENCES person (id),
    PRIMARY KEY (circle_id, id),
    CHECK ((removed_at IS NULL) = (removed_by IS NULL))
""",
    # One page of a lab report, numbered from 1.
    "lab_picture": """
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    report_id INTEGER NOT NULL,
    page      INTEGER NOT NULL,
    mime      TEXT NOT NULL CHECK (mime IN ('image/jpeg', 'image/png', 'image/webp')),
    picture   BLOB NOT NULL,
    PRIMARY KEY (circle_id, report_id, page),
    FOREIGN KEY (circle_id, report_id) REFERENCES lab_report (circle_id, id)
""",
    # Each time the owner had coach turned off (`coach/turning_off.py`); it is off now while `on_at` is null. `add_days`: whether they
    # want what their phone still has from those days, null until they say. Unless it is 1, nothing measured then is stored.
    "time_off": """
    circle_id INTEGER NOT NULL REFERENCES circle (id),
    off_at    TEXT NOT NULL,
    on_at     TEXT,
    add_days  INTEGER CHECK (add_days IN (0, 1)),
    PRIMARY KEY (circle_id, off_at),
    CHECK (on_at IS NOT NULL OR add_days IS NULL)
""",
    # That a circle was deleted, for the admin page: never whose.
    "deleted_circle": """
    id         INTEGER PRIMARY KEY,
    deleted_at TEXT NOT NULL
""",
    # What writing down what people said cost in a month ("2026-12", UTC), in US dollars. Counted here, as only OpenAI's own admin key could ask.
    "speech_cost": """
    month TEXT PRIMARY KEY NOT NULL,
    usd   REAL NOT NULL
""",
    # Which chores for running the server the admin was told of through ntfy, so each goes once (#219): `chore` is "running-costs-2026-12", or
    # "signing-key-" and the fingerprint of the app's key. The whole server's: the admin may have no circle, or not have agreed to anything.
    "admin_message": """
    chore   TEXT PRIMARY KEY NOT NULL,
    sent_at TEXT NOT NULL
""",
    # A browser that gets a person's alerts, by the address its push service gave it. Goes when that service says it is gone,
    # they sign out there (`session_hash`: the session it was turned on in), or they are signed out everywhere. It outlives
    # the session: someone who doesn't open the page for a month still gets alerts.
    "push_subscription": """
    endpoint     TEXT PRIMARY KEY NOT NULL,
    person_id    INTEGER NOT NULL REFERENCES person (id),
    session_hash TEXT NOT NULL,
    created_at   TEXT NOT NULL
""",
    # Bug reports from the app. The admin's own are filed as GitHub issues (`coach/github.py`), kept here first so one
    # GitHub refuses is filed later; `issue_number`/`issue_url` once filed, `error` why the latest try failed. Everyone
    # else's stay here, on the admin page until `done_at`: the tracker is public.
    "bug_report": """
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
""",
}

# (its table, the statement that makes it)
INDEXES = (
    ("health_record", "CREATE INDEX health_record_type_start ON health_record (circle_id, type, start_utc)"),
    ("meal", "CREATE INDEX meal_eaten ON meal (circle_id, eaten_utc)"),
    ("weight", "CREATE INDEX weight_measured ON weight (circle_id, measured_utc)"),
    ("dose", "CREATE INDEX dose_due ON dose (circle_id, due_utc)"),
    ("alert", "CREATE UNIQUE INDEX one_open_alert ON alert (circle_id, kind) WHERE ended_at IS NULL"),
    ("phone", "CREATE UNIQUE INDEX one_phone ON phone (person_id) WHERE read_only = 0 AND revoked_at IS NULL"),
    ("time_off", "CREATE UNIQUE INDEX off_once ON time_off (circle_id) WHERE on_at IS NULL"),
)

# The tables one circle's code may use (`coach.store.CircleData`), each with the column that says whose a row is: the
# circle, or for what belongs to a person rather than a circle, its owner.
SCOPE = {table: "circle_id" for table in TABLES if table not in
         ("person", "circle", "invitation", "one_time_code", "web_session", "sign_in_request", "phone", "push_subscription",
          "deleted_circle", "speech_cost", "app_link", "admin_message")}
SCOPE["bug_report"] = "person_id"


def create(db, tables=tuple(TABLES)) -> None:
    """Makes the tables. Statement by statement: `executescript` would end the transaction this runs in."""
    for name in tables:
        db.execute(f"CREATE TABLE {name} ({TABLES[name]}) STRICT")
    for table, index in INDEXES:
        if table in tables:
            db.execute(index)


def add_person(db, account_name: str, is_admin: bool = False, time_zone: str = "UTC") -> int:
    return db.execute("INSERT INTO person (account_name, is_admin, time_zone) VALUES (?, ?, ?)",
                      (account_name, int(is_admin), time_zone)).lastrowid


def add_circle(db, now: datetime, time_zone: str = "UTC", owner_name: str = UNNAMED,
               is_admin: bool = False, owner: int | None = None) -> tuple[int, int]:
    """A new circle, every module off until someone confirms the list; returns (circle id, owner's person id). `owner`: the person whose it is, by default
    a new one called `owner_name`. `is_admin`: that new person runs the server too, as the first circle's owner does."""
    if owner is None:
        owner = add_person(db, owner_name, is_admin, time_zone)
    circle = db.execute("INSERT INTO circle (owner_id, owner_name, created_at) VALUES (?, ?, ?)",
                        (owner, owner_name, utc_text(now))).lastrowid
    return circle, owner


def utc_text(t: datetime) -> str:
    """Fixed-width UTC text, so stored times sort and compare as strings."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
