# Coach server

Python 3.13 stdlib + SQLite. Runs as a Docker service on a NAS and listens only on the NAS's Tailscale address.

## Deploy on the NAS

Everything runs from the Mac with `server/nas.sh`; it logs in over SSH as `NAS` and uses `sudo`, so expect a password prompt or two. First copy `nas.env.example` to `nas.env` (untracked) and fill in your NAS login and addresses:

```sh
cp server/nas.env.example server/nas.env   # NAS=<user>@<your-nas>, TS_IP=<tailscale-ip>, LAN_IP=<lan-ip>
```

Variables exported in the shell override the file.

```sh
server/nas.sh deploy   # run tests, copy to /srv/appdata/coach, write .env with the Tailscale IP once, docker compose up -d --build
server/nas.sh check    # 401 over Tailscale, "refused" on the LAN address, docker enabled at boot, restart policy unless-stopped
server/nas.sh pair     # one-time code for the phone (works once, for 10 minutes)
server/nas.sh notify-test  # a test notification to the phone, to check delivery end to end
server/nas.sh set-key  # store the OpenRouter API key in the NAS's .env (typed hidden), then restart
server/nas.sh logs
```

Re-run `deploy` after changing the server; the database (`/srv/appdata/coach/data/coach.db`) and `.env` are left alone.

Meal photos are estimated by a vision model through OpenRouter, so the server needs an OpenRouter API key. It lives only in the NAS's `.env` (mode 600); `deploy` prints `.env` with it masked. Without a key the server still runs, and `POST /meals` answers 503. Requests set `provider.zdr = true` and `provider.data_collection = "deny"`, so OpenRouter routes them only to zero-data-retention endpoints. If the chosen model has none, the call fails rather than falling back. The model defaults to `anthropic/claude-haiku-5.5`. A model must have zero-data-retention endpoints (list: `https://openrouter.ai/api/v1/endpoints/zdr`), or every estimate fails with "No endpoints found matching your data policy". To change it, add `OPENROUTER_MODEL=<vendor/model>` to `.env` and re-run `deploy`.

## Calendars

The server reads the user's calendars itself, from each one's private iCal (ICS) link, which the user pastes into the app: at onboarding (after sleep times; "I don't use a calendar" skips it) or later from Calendars on the home screen. In Google Calendar the link is the calendar's settings → "Secret address in iCal format"; in Outlook on the web, Settings → Calendar → Shared calendars → "Publish a calendar", with "Can view when I'm busy", then the ICS link. The links are secrets: the server keeps them in its database and reads feeds from them, but never logs them or answers them back, not even to the app. If the work tenant blocks publishing, the fallback is a read-only Graph / Google Calendar API client behind the same `poll_calendars` interface (not built).

When a calendar is added, and then every 15 minutes, the server fetches each feed and keeps only when the user is busy, from a day ago to 8 days ahead; no titles, attendees or locations. Each good poll replaces that calendar's stored blocks. A failed poll (network, HTTP error, or an answer that isn't a calendar, such as a sign-in page) keeps the last good blocks and is shown in `/status`, where a calendar is `stale` if its latest poll failed or its last good one is over an hour old. Recurring events are expanded (daily, weekly, monthly and yearly rules with `INTERVAL`, `COUNT`, `UNTIL`, `BYDAY` with ordinals, `BYMONTHDAY`, `BYMONTH`, `BYSETPOS`, `WKST`), with skipped (`EXDATE`), moved and cancelled instances. Times are read in their own zone: an IANA `TZID` (Google), or the feed's own `VTIMEZONE` for Outlook's Windows names ("Central Standard Time"). Floating times are in the phone's zone. Events shown as free (`TRANSP:TRANSPARENT`, Outlook's `FREE`) and cancelled events aren't busy; tentative ones are. All-day events aren't busy either, even when marked busy: they say what the day is (a trip, a day off), not when the user is in a meeting, and would otherwise silence every walk for a whole trip. A recurring event's DTSTART is always its first instance (and counts toward `COUNT`), and a date-only `EXDATE` skips that day.

If Docker starts before Tailscale after a reboot, the log shows "not up yet, retrying in 5 s" until the address appears.

## Pair the phone

1. Turn on Tailscale on the phone.
2. `server/nas.sh pair`.
3. In the Coach app, enter the server as `http://<tailscale-ip>:8765` (the NAS's Tailscale IP) and type the code. To prefill it and allow plain HTTP to that address, set `coach.server=http://<tailscale-ip>:8765` in the untracked `android/local.properties` before building.

Pairing again issues a new token; old tokens keep working until the database is reset.

## API

All routes except `/pair` need `Authorization: Bearer <app token>`; without a valid one the server answers 401.

| Route | Body / query | Answer |
|---|---|---|
| `POST /pair` | `{"code": "12345678"}` | `{"token": "..."}`, or 403 if the code is wrong, used or expired |
| `POST /samples` | `{"zone": "America/Chicago", "samples": [...], "deleted": ["<record id>"]}` (sample fields below) | `{"stored": n, "deleted": n}` |
| `GET /today?zone=America/Chicago` | phone's current IANA zone; without it, the zone from the latest upload (UTC before any) | `{"date", "zone", "steps", "glucose": {"mg_dl", "time", "source"} or null, "budget": {"eaten", "target", "remaining", "basis", "burn"}}` (budget below) |
| `GET /estimates` | | how long recent meal estimates took: `{"count", "failed", "median_ms", "p90_ms", "max_ms", "over_15s", "recent": [{"time", "ms", "ok", "error"}]}`. Every model call is timed and stored, failures too. Percentiles (nearest rank) and `over_15s` cover the successful calls among the latest 100; `recent` lists the latest 20 |
| `PUT /profile` | `{"sex": "male" or "female", "age", "height_cm", "weight_kg"}` | the stored profile; 400 if a field is missing or out of range |
| `GET /profile` | | `{"sex", "age", "height_cm", "weight_kg"}`, all null before onboarding |
| `PUT /settings/budget` | any of `{"deficit", "floor", "activity_factor"}` | the stored settings; fields left out keep their value. 400 (nothing changes) unless deficit is a whole 0–1,000, floor a whole 1,000–3,000 and the factor 1.0–2.0 |
| `GET /settings/budget` | | `{"deficit", "floor", "activity_factor"}`, by default `500`, `1500`, `1.2` |
| `PUT /settings/meal-windows` | `{"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}, ...], "zone": "America/Chicago"}`, times local to the phone; `zone` optional, and becomes the phone's zone (so prompts follow local time before the first sync) | the settings, as `GET` answers them; the windows replace any before, and `[]` turns meal prompts off, learned ones too. 400 (nothing changes) unless every window has a name of 1–30 characters and HH:MM times with start before end (no window crosses midnight), names differ (ignoring case), none overlap, and there are at most 8 |
| `GET /settings/meal-windows` | | `{"windows", "current", "history_days"}`: `windows` the user's own, in time order (null before the user has set them; onboarding asks); `current` the ones prompts use now, each with `"learned": true` or `false` (see Learned meal times below; null when `windows` is); `history_days` the days with meals logged in the last 4 weeks |
| `PUT /settings/sleep` | `{"bedtime": "23:00", "wake": "07:00", "zone": "America/Chicago"}`, local to the phone; bedtime may be later than wake (across midnight); `zone` optional, as for meal windows | the stored times. 400 (nothing changes) unless both are HH:MM and differ |
| `GET /settings/sleep` | | `{"bedtime", "wake"}`, or both null before the user has set them (onboarding asks) |
| `POST /meals` | `{"id": "<uuid>" (optional), "photo": "<base64>", "mime": "image/jpeg", "caption": "2 wraps of semo" or null, "zone": "America/Chicago", "time": "<ISO with offset>" (optional, default now)}`. The estimate comes from the photo (and caption); or, with no photo, from the caption alone (a few words when the plate is gone); or, with `"same_as": "<meal id>"` instead, from that earlier meal: its items, total and caption are copied, with no model call ("same again") | `{"meal": {"id", "time", "caption", "items": [{"name", "kcal"}], "total_kcal"}, "budget": {...}}`, and a newly estimated meal carries `estimate_ms`, the model's time; 400 if there is neither a photo nor a caption, the photo is not base64 or not JPEG/PNG/WebP, `same_as` isn't a string, or the id isn't 1–64 letters, digits or dashes; 404 if `same_as` names no live meal; 409 if the meal with that id was deleted; 502 if the model fails; 503 if the server has no OpenRouter key. On any error nothing is stored. With an `id` the upload is idempotent (see below) |
| `GET /meals/recent` | | `{"meals": [meal, ...]}`: the latest 6 distinct meals of the last 30 days, newest first, what "same again" offers. Meals with the same dishes (item names, ignoring case and order) count as one, shown as the newest |
| `GET /meals?zone=America/Chicago&date=2026-12-08` | zone as for `/today`; `date` optional, default today | that day's meals, oldest first, with that day's budget: `{"date", "meals": [meal, ...], "budget": {...}}`; 400 if `date` isn't YYYY-MM-DD or is later than today |
| `PUT /meals/<id>` | any of `{"items": [{"name", "kcal"}], "total_kcal", "time": "<ISO with offset>", "zone"}` | `{"meal", "budget"}`; fields left out stay as they are. New `items` recount the total unless `total_kcal` is given too, and a `total_kcal` on its own keeps the items. `time` must fall between the start of yesterday (in `zone`) and now (2 minutes' grace for a phone clock running fast). 400 on a bad field (nothing changes), 404 if there is no such meal |
| `DELETE /meals/<id>?zone=America/Chicago` | | `{"deleted": "<id>", "budget": {...}}`; 404 if there is no such meal |
| `POST /weights` | `{"id": "<uuid>" (optional), "weight_kg": 88.4, "zone": "America/Chicago", "time": "<ISO with offset>" (optional, default now)}` | `{"weight": {"id", "weight_kg", "time"}, "budget": {...}}`, `time` local to where it was measured. The newest weight by measured time becomes the profile's `weight_kg` (the budget's fallback burn), unless the profile was saved later; before onboarding there is no profile to update. 400 (nothing stored) unless the weight is 35–300 kg, the time is ISO with an offset and not in the future (2 minutes' grace), and the id is 1–64 letters, digits or dashes. With an `id`, a retry answers the stored entry and adds nothing |
| `GET /weights?days=30` | `days` optional, 1–366, default 30 | `{"weights": [weight, ...]}`, measured in the last `days`, oldest first |
| `POST /phone/unlocks` | `{"time": "<ISO with offset>"}` | `{"unlocked": "<UTC time>"}`: the phone's screen was unlocked then (the app reports it, at most every 5 min). A sign of being up for the weigh-in, when the Fitbit charged overnight and the phone stayed put. Runs the engine. 400 unless the time is ISO with an offset, within the last two days and not in the future. Unlocks older than two days are deleted |
| `GET /settings/calendars` | | `{"calendars": [{"calendar", "last_poll", "last_ok", "error", "stale"}]}`, oldest added first: each calendar's name and how polling it is going (see Calendars), never its link; `{"calendars": null}` before onboarding has asked |
| `POST /settings/calendars` | `{"name": "Work", "url": "https://.../calendar.ics"}`; `webcal://` links are read over https | `{"calendar": {...}}`, as listed above. The feed is read at once; a name already there (ignoring case) gets the new link. 400 (nothing changes) unless the name is 1–30 characters and the link https or webcal, or if the link can't be read as a calendar (`error` says why, e.g. `couldn't read that link as a calendar: HTTP 404`) |
| `DELETE /settings/calendars/<name>` | | `{"calendars": [...]}`, without it: its link and busy times are forgotten. 404 if there is no such calendar |
| `DELETE /settings/calendars` | | `{"calendars": []}`: every calendar removed. Also how onboarding records "no calendars" |
| `GET /calendar?zone=America/Chicago&date=2026-12-08` | zone as for `/today`; `date` optional, default today | `{"date", "busy": [{"start", "end"}]}`: the busy blocks from every calendar that overlap the day, merged, oldest first, local to `zone`; `busy` is null until a calendar has been read. 400 if `date` isn't YYYY-MM-DD |
| `GET /rises?zone=America/Chicago` | zone as for `/today` | `{"rises": [{"start", "baseline_mg_dl", "peak_mg_dl"}]}`: the rises in glucose still waiting for an answer (see Missed meal below), newest first, `start` local to `zone` |
| `POST /rises/declined` | `{"start": "<ISO with offset>"}` | `{"declined": "<UTC time>"}`: "I didn't eat" for the rise that started then. It, and a rise seen starting within 45 min of it (the same rise, with more readings), are no longer listed or asked about. Saying it twice is fine. 400 unless `start` is ISO with an offset and not in the future |
| `GET /reminders?zone=America/Chicago` | zone as for `/today` | `{"reminders": [{"id", "title", "body", "due"}]}`: what the user has to do, due now and not yet done, oldest first, `due` local to `zone`. The app shows them on Home (see Reminders below) |
| `POST /reminders/<id>/done` | | `{"done": "<id>"}`: it leaves Home for good. Saying it twice is fine; 404 if there is no such reminder |
| `GET /events` | header `Last-Event-ID: <id>` (optional) | the notification stream (server-sent events, below) |
| `POST /notifications/test` | `{}` | a test notification (`kind` `"test"`), sent down the stream; outside the daily cap |
| `POST /notifications/delivered` | `{"id": n}` | `{"delivered": n}`: the phone has shown every message up to `n`; 400 unless `n` is a whole number |
| `GET /notifications?zone=America/Chicago&date=2026-12-08` | zone as for `/today`; `date` optional, default today | that day's notifications, oldest first: `{"date", "notifications": [{"id", "kind", "title", "body", "screen", "time", "delivered"}]}`; 400 if `date` isn't YYYY-MM-DD. The day is the phone's day when each was sent |
| `GET /status` | | `{"last_upload", "types": [{"type", "source", "newest", "count"}], "calendars": [{"calendar", "last_poll", "last_ok", "error", "stale"}]}`: newest sample (its end, for sessions) per type and source app, and each calendar as `/settings/calendars` lists it |
| `GET /samples?type=sleep&since=2026-12-01T00:00:00Z` | one type; `since` optional | `{"samples": [{"id", "type", "source", "start", "end", "start_offset", "end_offset", "value", "detail"}]}`, oldest first |

Every sample has `id` (Health Connect record id), `type`, `source` (the app that wrote it), `start`, `end`, `start_offset` and `end_offset`, plus its type's own field:

| `type` | `end` | Field | Stored `value` | `detail` |
|---|---|---|---|---|
| `steps` | required | `count` | count | |
| `heart_rate` | required | `series`: `[{"time", "bpm"}]`, at least one | mean bpm | the series |
| `resting_heart_rate` | null | `bpm` | bpm | |
| `hrv` | null | `rmssd_ms` | RMSSD ms | |
| `sleep` | required | `stages`: `[{"start", "end", "stage"}]` (may be empty) | session minutes | the stages |
| `exercise` | required | `exercise_type` (Health Connect code) | minutes | the type code |
| `calories_burned` | required | `kcal` (total, not active) | kcal | |
| `blood_glucose` | null | `mg_dl` | mg/dL | |

Samples are keyed by Health Connect record id (or source + type + start when there is none), so re-uploads, and records Fitbit rewrites later under the same id, replace instead of adding. Times are ISO 8601 with an offset; `start_offset`/`end_offset` are the record's own UTC offset in seconds, so a sample's local time survives travel. A batch with any bad sample is refused whole (400). `tests/fixtures/upload.json` is the exact body the app sends, with one record of each type: the app's `UploadPayloadTest` and the server's `UploadContractTests` both check against it.

Today's steps are the busiest single source's total for the day, because Fitbit and the phone's own step counter both write steps to Health Connect and adding them would double-count. Today's glucose is the newest reading whenever it was taken: Lingo's arrive ~3 h late and are clipped at 200 mg/dL, so the app labels it with its age and shows 200 as "200 or higher".

**Budget.** The target is the day's burn − the deficit, never below the floor (settings above, stored in the database; 500 and 1,500 by default). `basis` says where `burn` came from:

- `"fitbit"`: Health Connect's total calories for the day, from the fresh source with the most (so two apps don't double-count), counting only the part of each record inside the day. That covers the day up to the source's newest record (or now, for a record still running); the rest of the day, to midnight, is added at the profile's rate (or, with no profile, at the source's own rate since its first record that day). Fitbit's total calories grow all day, so "burned so far − 500" alone would sit at the floor every morning. This way the target starts at the profile estimate and becomes Fitbit's real number as the day goes on.
- `"profile"`: Mifflin-St Jeor from the profile × the activity factor (1.2, sedentary, by default), when no source has burn for the day whose newest record ended within 3 h of now (or before the day's end, for a finished day). Fitbit's calories normally arrive within ~20 min.
- `null`, with `target` and `remaining` null: no profile and no fresh Fitbit burn.

Eaten is the sum of meals whose time falls on today in the request's zone, and remaining is target − eaten, which can go negative. A meal's `time` is local, with the offset it was eaten at. The photo itself is not stored, only the estimate (the app keeps a small thumbnail on the phone, so "same again" can show the plate). A meal moved to yesterday (`PUT /meals/<id>` with an earlier `time`) leaves today's budget and counts on the day it was eaten.

**Offline meals.** The app queues a meal photo on the phone before sending it, under an id it chose, and sends it again until the server answers. So `POST /meals` with an `id` already stored answers that meal as it is now (corrections included) without calling the model again. If that meal was deleted since, the answer is 409 and nothing comes back. Deleted meals keep their row (`deleted_at`) for that reason; lists and budgets skip them.

**Notifications.** The app holds `GET /events` open from a foreground service; no Firebase or other third party is involved. Each message is one event: `id:` the notification's id, `data:` JSON `{"kind", "title", "body", "screen", "time"}`. `screen` is what a tap opens in the app: `home`, `camera`, `meals`, `weight` or `missed_meal`. On connecting, the server first replays what the phone hasn't had: with `Last-Event-ID` (the last id the phone showed), everything after it, which also marks everything up to it `delivered`; without the header, everything not yet marked. The app also confirms each message as it shows it (`POST /notifications/delivered`), so `delivered` is current while the stream stays up. Then it sends a `: ready` comment, then new messages as they are sent, and a `: keepalive` comment after 30 s of quiet, so the phone can tell a dead connection and reconnect. A message the phone hasn't had by the end of its lifetime is dropped, not delivered late: meal prompt 1 h, weigh-in 3 h, walk 30 min, missed meal 6 h, wind-down 1 h, reminder 24 h, summary 24 h, test 1 h.

The coach engine (`coach/engine.py`) is a pure decision function: given the state (the phone's local time, what has been sent today) its rules propose notifications, and it returns the ones to send now. A scheduler runs it every minute, and every `POST /samples` runs it too (a failing rule is logged and doesn't fail the upload). It sends at most 10 a day (the phone's day, from the zone of its latest upload; test messages don't count). When more are proposed than fit, the higher priority wins: meal prompt > weigh-in > walk > missed meal > wind-down > reminder > summary. Each proposal has a key, so a rule can propose the same prompt every minute and it still goes out once. The rules so far:

- **Meal prompt** ("Have you eaten?", opens the camera). For each of the user's meal windows (`/settings/meal-windows`, in the phone's zone), once a day, from halfway through the window until it ends (or, if the calendars leave less than 15 min free at halfway, from the first later moment in the window that leaves 15 min, such as the end of a meeting; failing that, with meetings from halfway to the end, from the last moment before halfway that leaves 15 min; with no such moment at all, or no calendar data, at halfway as before), unless a meal eaten inside the window today is logged (a meal logged late but timed inside the window counts; deleted ones don't). A meal is matched on the clock where it was eaten, so lunch in New York still counts as lunch after the phone moves to Chicago. So a 12:00–14:00 lunch window prompts at 13:00 if nothing is logged yet, and logging lunch at 12:30 means no prompt.

  **Learned meal times.** Once meals are logged on at least 14 days within the last 4 weeks, prompts follow when the user actually eats. Each meal's time is read on the clock where it was eaten (its own offset), so a week in another zone doesn't shift lunch, and the windows apply in the phone's current zone. Meal times more than 90 min apart are different meals; one eaten on at least a third of the days with meals logged is a habit. Its window starts at its 10th-percentile time and asks (halfway) 15 min after the time by which it was eaten on three days in four, rounded to 5 min, never past 23:59; a window ends where the next learned one starts. It keeps the name of the user's window it overlaps most (so a switch-over mid-day doesn't ask twice); one overlapping none is named for its time of day ("breakfast", "lunch", "snack", "dinner", "late meal"). A meal the user rarely logs isn't a habit and keeps the user's own window, unless a learned one overlaps it: prompts are for the meals that go unlogged. The user's own windows still apply whenever the last 4 weeks have fewer than 14 days of meals, and `[]` (no prompts) stays no prompts. Deleted meals don't count. `GET /settings/meal-windows` shows which windows are learned; the app shows them in settings, above the user's own.
- **Weigh-in** ("Morning weigh-in", opens weight entry). Once a day, as soon as the user is awake after a night, and within 4 h of waking; not if a weight measured today (phone's day) is already logged. Waking is the end of a sleep session at least 3 h long that ended today (a shorter one is a nap), or, because sessions land 35 min to 2 h late (or never, with the Fitbit on its charger overnight), the usual wake time (`/settings/sleep`) once at least 100 steps since it, or an unlock of the phone (`POST /phone/unlocks`) since it, show the user up. An unlock before the usual wake time (checking the phone in the night) doesn't count. It is never proposed while asleep (it would be dropped for the day), so after a session it waits out the same 80 min as everything else, nor inside the usual sleep window: up at 3 am between pieces of the night isn't the morning, and a user up before the usual wake time is asked at it. The latest of these wakings counts. A session landing after the steps already sent it doesn't send another: one per day.

- **Walk** ("Time for a short walk?", opens home). After a logged meal, from 15 min after it was eaten until an hour after, as soon as the calendars leave at least 15 min free from now: never in a meeting. It says how long the user is free ("You're free until 13:00"). A user who has said they don't use a calendar (onboarding's "I don't use a calendar", or removing the last one) gets it at 15 min, as there are no meetings to avoid; before the user has answered, or while no calendar has been read, there is none. One per meal; a meal eaten within an hour after a walk (a dessert logged on its own) shares it.

- **Missed meal** ("Did you eat around 12:00?", opens the missed-meal screen). Lingo's glucose reaches the server ~3 h late, every 5 min, clipped to 55–200 mg/dL, so a meal nobody logged shows up hours later as a rise. A rise is a reading at least 30 mg/dL above the lowest reading in the hour before it; it started at the last reading within 5 mg/dL of that low (so sensor noise earlier in the hour doesn't move it back), which is the time the prompt names, in the phone's zone. A low under 70 is a compression low (read low, or clipped at 55): the rise out of it is measured from the highest reading in the hour before the low, so getting back to the usual level isn't a meal; a slow drift (dawn) never rises 30 within the hour; a gap in the readings has nothing to rise from; a 200 still counts. Only the source with the most readings is used. Readings that climb on from a rise belong to it until a new low after its peak. A rise is asked about if it started within the last 12 h, not inside a sleep session, with no meal logged from 90 min before its start to 30 min after (a meal shows on the sensor 10–15 min late and a rise starts 15–30 min in; deleted meals don't count), and the user hasn't said "I didn't eat" for it (`POST /rises/declined`). One prompt per rise: a rise seen again starting within 45 min of one already asked about (more readings, or rewritten ones) is the same rise, and when a batch of glucose shows several, only the newest is asked about; the screen lists them all (`GET /rises`). Not proposed while asleep: it waits for waking, so an evening snack is asked about in the morning. The app answers with a recent meal again (`same_as`, at the rise start), a photo, a few words, or "no".

- **Reminder** (its own title, opens home). What the user has to do later lives in the app, so they never have to remember it. The server schedules each reminder from the data (`_schedule_reminders`, every tick); from its due time the app lists it on Home with a Done button (`GET /reminders`), and the engine notifies it once. Due while asleep, it is held until waking, like a summary. So far one: "Check missed-meal detection", 3 days after the first missed-meal prompt: export a Lingo CSV and ask Claude to review the prompts against it.

**Quiet while asleep.** Nothing goes out while the user is asleep, which is either rule:

- inside a sleep session (any source; in practice Fitbit). Fitbit sends a night in pieces, each arriving 10–35 min after it ends and the last up to 1–2 h after the first (measured in ticket 01, #2), so the user counts as awake only once no new piece has arrived for ~45 min: 80 min after a session ends (counted from the end, because a record's arrival time moves when Fitbit rewrites it hours later). After that, asleep until they are up, for at most 2 h after the end, so a still morning at the desk isn't taken for sleep;
- inside the usual sleep window (`/settings/sleep`, in the phone's zone) with no recent steps, because sessions only arrive after waking.

"Up" means at least 100 steps (more than a trip to the bathroom) from the busiest step source; "recent" is the last 45 min, because Fitbit steps take up to ~21 min to reach Health Connect and the phone uploads every ~15 min. While asleep, a summary (or reminder) is held and goes out at the first tick after waking (under the cap and priority like anything else; a held summary that misses the cap stays held, up to its 24 h lifetime). Every other kind is time-bound and is dropped: its key counts as used, so it isn't sent late when the user wakes. Both are kept in the `quiet` table. Test messages are outside this, as they are outside the cap.

Every message passes the tone check (`coach/tone.py`) before it can take a place under the cap. Judging words with a kinder equivalent are rewritten ("over budget" becomes "past today's budget", "cheat meal" becomes "meal", "junk food" becomes "snacks"). Restriction ("stop eating", "don't eat", "skip dinner"), "ate too much" and shame ("guilty", "failed", "bad choice") fail the check. Model-written text that fails falls back to its template, and a message with no passing text is not sent. Only the kind is logged, never the text.

Older databases are upgraded in place on start: missing tables (such as `budget_setting`, `notification`, `meal_window`, `sleep_setting`, `quiet`, `weight`, `phone_unlock`, `calendar_feed`, `calendar_block`, `calendar_poll`, `rise_declined` and `reminder`) are created, and the `detail` column for samples and `deleted_at` for meals are added.

## Tests

```sh
cd server && python3 -m unittest discover -s tests -t .
```

Tests run the real HTTP server on a free local port against a temporary database with a fake clock (`tests/harness.py`).
