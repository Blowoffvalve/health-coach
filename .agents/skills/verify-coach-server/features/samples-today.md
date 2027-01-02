# Samples and today

The app uploads Health Connect records in batches (`POST /samples`); Home shows today's steps and newest glucose (`GET /today`), and the raw records stay queryable (`GET /samples`). Re-uploads replace, they don't add.

## Sub-features

- `samples-upload`: a batch of steps and glucose records is stored; `/today` reflects them.
- `samples-replace`: re-uploading the same record id replaces instead of double-counting.
- `samples-batch-atomic`: one bad record refuses the whole batch, stored nothing.
- `meals-no-key`: a meal estimate without an OpenRouter key answers 503 (the keyless server's real behavior).

## How to get to it (user POV)

- The app syncs in the background; the user just sees Home's steps count and glucose line move.
- Logging a meal sends a photo; the estimate comes back on the meal screen.

## Driving it with curl

Preconditions:

- Fresh run with `$RUN`, `$URL`, `$TOKEN`; `reports/verify/samples-today/` created.
- Compute timestamps once, into a body file, so the batch is self-consistent:

  ```sh
  NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ); EARLIER=$(date -u -v-30M +%Y-%m-%dT%H:%M:%SZ)
  cat > "$RUN/upload.json" <<EOF
  {"zone": "America/Chicago", "samples": [
    {"id": "verify-steps-1", "type": "steps", "source": "com.google.android.apps.fitness",
     "start": "$EARLIER", "end": "$NOW", "start_offset": -21600, "end_offset": -21600, "count": 120},
    {"id": "verify-cgm-1", "type": "blood_glucose", "source": "com.abbott.lingo.wellness",
     "start": "$EARLIER", "end": null, "start_offset": -21600, "end_offset": null, "mg_dl": 110}
  ]}
  EOF
  ```

- **Upload the batch.** Run `curl -s -X POST "$URL/samples" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d @"$RUN/upload.json" | tee reports/verify/samples-today/upload.json`. The answer has `"stored": 2, "deleted": 0`.
- **Home reflects it.** Run `curl -s "$URL/today?zone=America/Chicago" -H "Authorization: Bearer $TOKEN" | tee reports/verify/samples-today/today.json`. `steps` is 120, `glucose` is `{"mg_dl": 110, "time": "$EARLIER", "source": "com.abbott.lingo.wellness"}`, and `budget` is unchanged: steps and glucose say nothing about calories burned.
- **Raw records.** Run `curl -s "$URL/samples?type=steps" -H "Authorization: Bearer $TOKEN" | tee reports/verify/samples-today/samples-steps.json`. It lists the steps record; `type=blood_glucose` lists the other.
- **Re-upload replaces.** Send the same body again (new `$NOW` not needed; the same file is fine). The answer is again `"stored": 2, "deleted": 0`, and `/today` still shows 120 steps — not 240. Save the response and the second `/today` as `reupload.json` and `today-after-reupload.json`.
- **One bad record refuses the batch.** Run:

  ```sh
  curl -s -o reports/verify/samples-today/bad.json -w '%{http_code}\n' -X POST "$URL/samples" \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"zone": "America/Chicago", "samples": [{"id": "verify-bad-1", "type": "steps", "source": "com.google.android.apps.fitness", "start": "'"$NOW"'", "end": null, "start_offset": -21600, "end_offset": null, "count": 50}]}'
  ```

  Steps records need `end`; the answer is 400, and `GET /samples?type=steps` shows no record `verify-bad-1` (save that check too).
- **Meals without a key.** Run `curl -s -o reports/verify/samples-today/meal-503.json -w '%{http_code}\n' -X POST "$URL/meals" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"caption": "egusi soup", "zone": "America/Chicago"}'`. The status is 503 — the server has no OpenRouter key — and nothing is stored (`sqlite3 "$RUN/coach.db" 'SELECT COUNT(*) FROM meal'` is 0; save as `meal-count.txt`).

## Gotchas

- Steps for the day come from the busiest single source only (Fitbit vs the phone's own counter — no double counting); one source in verification makes that moot, but it means adding a second source's records won't raise the number.
- The glucose shown is the newest reading whenever it was taken, not only today's.
- `/samples` takes one `type` per call; a missing or bad type is an error, not an empty list.
- Never set a real `OPENROUTER_API_KEY` to make the meal step succeed; if meal estimation must be driven, that is a separate, approved-boundary decision (see the repo guardrails), not part of this map.
