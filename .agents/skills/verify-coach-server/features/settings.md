# Settings

Meal windows drive meal prompts, walk times drive walk reminders, and sleep settings drive the wind-down and the wake rules. All three round-trip through PUT then GET, with strict validation.

## Sub-features

- `windows-put`: meal windows round-trip; the current view adds ask times and learned flags.
- `windows-validate`: overlapping, out-of-order, duplicate-named or midnight-crossing windows are refused whole.
- `walk-put`: walk times round-trip, sorted and deduplicated.
- `sleep-put`: bedtime/wake round-trip, including bedtime after wake (across midnight).

## How to get to it (user POV)

- The app's settings screens: meal windows with a name and start/end times, walking times, bedtime and wake.

## Driving it with curl

Preconditions:

- Fresh run with `$RUN`, `$URL`, `$TOKEN` set (pair-today may have run; settings are independent).
- `reports/verify/settings/` created.

- **Store meal windows.** Run:

  ```sh
  curl -s -X PUT "$URL/settings/meal-windows" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}, {"name": "dinner", "start": "18:30", "end": "20:30"}], "zone": "America/Chicago"}' \
    | tee reports/verify/settings/windows-put.json
  ```

- **Confirm stored, and see the ask times.** Run `curl -s "$URL/settings/meal-windows?zone=America/Chicago" -H "Authorization: Bearer $TOKEN" | tee reports/verify/settings/windows-get.json`. The two windows come back in time order; `current` lists each with `"ask": "13:00"` for lunch and `"19:30"` for dinner (halfway), `"learned": false` (no meal history), and `history_days` 0.
- **Refuse a bad set.** Run the same PUT but with dinner `"start": "13:30"` (overlaps lunch's end). The answer is 400 with an error, and the stored settings are unchanged (check with the GET again; save both as `windows-bad.json` and `windows-after-bad.json`).
- **Walk times.** Run:

  ```sh
  curl -s -X PUT "$URL/settings/walk-times" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"times": ["18:00", "12:30", "12:30"], "zone": "America/Chicago"}' | tee reports/verify/settings/walk-put.json
  curl -s "$URL/settings/walk-times" -H "Authorization: Bearer $TOKEN" | tee reports/verify/settings/walk-get.json
  ```

  The GET answers `{"times": ["12:30", "18:00"]}` — in order, the duplicate counted once.
- **Sleep settings across midnight.** Run:

  ```sh
  curl -s -X PUT "$URL/settings/sleep" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"bedtime": "23:30", "wake": "07:00", "wind_down_check": "Phone on charge in the kitchen", "zone": "America/Chicago"}' \
    | tee reports/verify/settings/sleep-put.json
  curl -s "$URL/settings/sleep" -H "Authorization: Bearer $TOKEN" | tee reports/verify/settings/sleep-get.json
  ```

  The GET echoes `bedtime`, `wake` and `wind_down_check` (not `zone`) and adds `has_watch`; bedtime later than wake is accepted.

## Gotchas

- `PUT` replaces the whole list every time: "add one window" means re-sending all of them.
- A window may not cross midnight (start before end, same day) and there are at most 8; names must differ ignoring case.
- `zone` in a settings PUT becomes the phone's zone — it also moves every other time-of-day behavior. Passing it is not optional for reproducibility.
- `[]` for windows or walk times is a valid, meaningful answer (prompts/reminders off), not a reset.
