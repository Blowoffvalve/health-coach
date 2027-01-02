# Notifications

The app holds `GET /events` open; the server streams notifications down it (server-sent events), replays what the phone missed on reconnect, and the phone confirms delivery. Test notifications are the driveable, side-effect-free stand-in for the coach's prompts.

## Sub-features

- `stream-connect`: the stream opens, replays what the phone missed, and marks `: ready`.
- `stream-deliver`: `POST /notifications/test` sends an event down the open stream.
- `stream-replay`: reconnecting with `Last-Event-ID` replays everything after it.
- `stream-delivered`: `POST /notifications/delivered` records the shown id; `GET /notifications` lists the day's messages.
- `stream-unauth`: `GET /events` without a token is refused.

## How to get to it (user POV)

- The user just sees phone notifications ("Have you eaten?", "Time for a walk"); everything here is the machinery behind them, driven through the test notification.

## Driving it with curl

Preconditions:

- Run with `$RUN`, `$URL`, `$TOKEN`; `reports/verify/notifications/` created.
- `curl` available with `-N` (no buffering). The stream is read in the background into a log.

- **Open the stream.** Run:

  ```sh
  curl -sN "$URL/events" -H "Authorization: Bearer $TOKEN" > "$RUN/stream.log" &
	echo $! > "$RUN/stream.pid"
  ```

  Wait a moment, then `head -5 "$RUN/stream.log" | tee reports/verify/notifications/stream-head.txt`: it has `: ready`. The reminder "Choose your features" may come before or after it: the scheduler sends that within a minute or so of the owner agreeing, or at the first samples upload.
- **Send a test notification.** Run `curl -s -X POST "$URL/notifications/test" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{}' | tee reports/verify/notifications/test.json`. The answer carries the notification's `id`.
- **It arrived.** Run `grep -B1 '"kind": "test"' "$RUN/stream.log" | tee reports/verify/notifications/stream-event.txt`. There is one such event: `id: <n>` and `data:` JSON with `"kind": "test"`, a `title` and `body`, `screen`, `time` and `expires` (an hour out).
- **Confirm delivery.** Run `curl -s -X POST "$URL/notifications/delivered" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d "{\"id\": $(python3 -c 'import json;print(json.load(open("reports/verify/notifications/test.json"))["id"])')}" | tee reports/verify/notifications/delivered.json`. The same id comes back.
- **List the day.** Run `curl -s "$URL/notifications?zone=America/Chicago" -H "Authorization: Bearer $TOKEN" | tee reports/verify/notifications/list.json`. The test message is listed with the time it was shown in `delivered`, which was null before.
- **Replay after Last-Event-ID.** Disconnect (`kill $(cat "$RUN/stream.pid")`), send a second test notification, and reconnect with the id of the first:

  ```sh
  curl -sN "$URL/events" -H "Authorization: Bearer $TOKEN" -H "Last-Event-ID: $(python3 -c 'import json;print(json.load(open("reports/verify/notifications/test.json"))["id"])')" > "$RUN/replay.log" &
  ```

  The replay log contains the second test but not the first. Save `grep -c '"kind": "test"' "$RUN/replay.log"` as `replay-count.txt`.
- **No token, no stream.** Run `curl -s -o /dev/null -w '%{http_code}\n' "$URL/events" | tee reports/verify/notifications/unauth.txt`. 401.

## Gotchas

- Kill the stream curl by the pid in `$RUN/stream.pid` at the end of the recipe (`run.sh stop` cleans the server, not background curls you started).
- Delivery marking also happens on reconnect with `Last-Event-ID` (everything up to it is marked delivered) — don't double-assert `delivered` after a replay.
- The daily cap of 10 doesn't count test messages; no other kind can be sent from outside in a fresh run, and that is a precondition gap to report, not a reason to fake a prompt.
- `GET /events` with a read-only token answers 403 by design — a verification run always uses the app token.
