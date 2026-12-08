# Coach server

Python 3.13 stdlib + SQLite. Runs as a Docker service on a NAS and listens only on the NAS's Tailscale address.

## Deploy on the NAS

```sh
# once: copy this folder to the NAS, then in it
echo "COACH_HOST=$(tailscale ip -4)" > .env
docker compose up -d --build        # restart: unless-stopped brings it back after a reboot
docker compose logs coach           # expect "coach listening on 100.x.y.z:8765"
```

If Docker starts before Tailscale after a reboot, the log shows "not up yet, retrying in 5 s" until the address appears.

Check it isn't reachable from the LAN: `curl http://<nas-lan-ip>:8765/today` should fail to connect.

## Pair the phone

1. Turn on Tailscale on the phone.
2. On the NAS: `docker compose exec coach python -m coach pair-code`. The code works once, for 10 minutes.
3. In the Coach app, keep the server as `http://100.x.y.z:8765` (the NAS's Tailscale IP) and type the code.

Pairing again issues a new token; old tokens keep working until the database is reset.

## API

All routes except `/pair` need `Authorization: Bearer <app token>`; without a valid one the server answers 401.

| Route | Body / query | Answer |
|---|---|---|
| `POST /pair` | `{"code": "12345678"}` | `{"token": "..."}`, or 403 if the code is wrong, used or expired |
| `POST /samples` | `{"zone": "America/Chicago", "samples": [{"id", "type": "steps", "source", "start", "end", "start_offset", "end_offset", "count"}], "deleted": ["<record id>"]}` | `{"stored": n, "deleted": n}` |
| `GET /today?zone=America/Chicago` | phone's current IANA zone; without it, the zone from the latest upload (UTC before any) | `{"date", "zone", "steps"}` |

Samples are keyed by Health Connect record id (or source + type + start when there is none), so re-uploads replace instead of adding. Times are ISO 8601 with an offset; `start_offset`/`end_offset` are the record's own UTC offset in seconds. A batch with any bad sample is refused whole (400). `tests/fixtures/steps_upload.json` is the exact body the app sends: the app's `UploadPayloadTest` and the server's `UploadContractTests` both check against it.

Today's steps are the busiest single source's total for the day, because Fitbit and the phone's own step counter both write steps to Health Connect and adding them would double-count.

## Tests

```sh
cd server && python3 -m unittest discover -s tests -t .
```

Tests run the real HTTP server on a free local port against a temporary database with a fake clock (`tests/harness.py`).
