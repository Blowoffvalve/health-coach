# Weights and budget

The weekly weigh-in logs a weight; the newest one by measured time becomes the current weight, which the budget's profile-based burn uses. Weights are idempotent by id (a retried upload adds nothing).

## Sub-features

- `weight-post`: a weight is stored and echoed with the budget.
- `weight-list`: `GET /weights` returns it.
- `weight-idempotent`: the same id again answers the stored entry and adds nothing.
- `weight-validate`: out-of-range weights are refused.

## How to get to it (user POV)

- The app's weight entry screen, when the weekly weigh-in prompt arrives or from Home.

## Driving it with curl

Preconditions:

- Run with `$RUN`, `$URL`, `$TOKEN`; the pair-today feature's profile helps (a `basis` of `"profile"` before Fitbit burn exists) but is not required.
- `reports/verify/weights-budget/` created.

- **Log a weight.** Run:

  ```sh
  curl -s -X POST "$URL/weights" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"id": "verify-weight-1", "weight_kg": 88.4, "zone": "America/Chicago"}' \
    | tee reports/verify/weights-budget/post.json
  ```

  The answer carries the stored `weight` (`id` `verify-weight-1`) and today's `budget`.
- **List it.** Run `curl -s "$URL/weights?days=30" -H "Authorization: Bearer $TOKEN" | tee reports/verify/weights-budget/list.json`. The entry is there, and (with the pair-today profile) the budget's burn has moved: Mifflin-St Jeor now computed on 88.4, not 90.
- **Retry is idempotent.** Run the same POST again. The answer is the same entry (same id), and `GET /weights` still lists it once — save as `post-retry.json` and `list-after-retry.json`.
- **Refuse a bad weight.** Run `curl -s -o reports/verify/weights-budget/bad.json -w '%{http_code}\n' -X POST "$URL/weights" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"weight_kg": 5, "zone": "America/Chicago"}'`. The status is 400 (35–300 kg) and the list is unchanged.
- **Side effect.** Run `sqlite3 "$RUN/coach.db" 'SELECT id, weight_kg FROM weight' | tee reports/verify/weights-budget/db.txt` before cleanup — `verify-weight-1`, 88.4, once. The pair-today profile adds a row of its own, 90.

## Gotchas

- "Newest" is by measured time, not by when it was uploaded; a `time` field in the past is legal and becomes the current weight only if it's the newest.
- A retried upload is detected by `id`, not by value: the same weight without the id stores twice.
- The budget only recomputes from the weight when `basis` is `"profile"`; once a device's total calories for today exist, `basis` is `"fitbit"` and the burn is the measured one. No recipe here uploads any.
