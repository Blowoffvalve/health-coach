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
server/nas.sh logs
```

Re-run `deploy` after changing the server; the database (`/srv/appdata/coach/data/coach.db`) and `.env` are left alone.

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
| `GET /today?zone=America/Chicago` | phone's current IANA zone; without it, the zone from the latest upload (UTC before any) | `{"date", "zone", "steps", "glucose": {"mg_dl", "time", "source"} or null}` |
| `GET /status` | | `{"last_upload", "types": [{"type", "source", "newest", "count"}]}`: newest sample (its end, for sessions) per type and source app |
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

A database from the steps-only server is upgraded in place on start (adds the `detail` column).

## Tests

```sh
cd server && python3 -m unittest discover -s tests -t .
```

Tests run the real HTTP server on a free local port against a temporary database with a fake clock (`tests/harness.py`).
