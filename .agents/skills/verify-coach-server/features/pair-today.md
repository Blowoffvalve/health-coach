# Pair and onboard

Pairing connects a phone to the server with a one-time code; onboarding stores the user's profile, which is what today's calorie budget is computed from until Fitbit burn arrives.

## Sub-features

- `pair-exchange`: a pairing code becomes an app token.
- `pair-auth`: routes without a token answer 401.
- `profile-put`: onboarding stores sex, birth year, height and weight.
- `today-budget`: `/today` computes the budget from the profile (Mifflin-St Jeor × activity factor, minus the deficit, floored).

## How to get to it (user POV)

- The app's pairing screen: type the server address and the code the owner read off `server/cloud.sh pair`.
- The app's onboarding screens: sex, birth year, height, weight.
- The app's Home screen: today's eaten, target and remaining.

## Driving it with curl

Preconditions:

- Fresh run (`run.sh start`, `run.sh pair`), `$RUN`, `$URL`, `$TOKEN` set.
- `reports/verify/pair-today/` created for artifacts.

- **Exchange the code.** Already done by `run.sh pair`; the proof is the stored token. Run `test -s "$RUN/token" && echo token-ok | tee reports/verify/pair-today/pair.txt` (the command's own output shows the pairing response in `$RUN/pair.json` — copy it: `cp "$RUN/pair.json" reports/verify/pair-today/pair.json`). The token is 1+ characters and the response has no `error`.
- **Auth is enforced.** Ask for today without the token. Run `curl -s -o reports/verify/pair-today/unauth.json -w '%{http_code}\n' "$URL/today"`. The status line printed is `401`.
- **Store the profile.** Fill in onboarding. Run:

  ```sh
  curl -s -X PUT "$URL/profile" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"sex": "male", "birth_year": 1985, "height_cm": 178, "weight_kg": 90}' \
    | tee reports/verify/pair-today/profile-put.json
  ```

  The answer echoes the stored profile.
- **Confirm it stored.** Second view. Run `curl -s "$URL/profile" -H "Authorization: Bearer $TOKEN" | tee reports/verify/pair-today/profile-get.json`. `age` is this year minus 1985, `weight_kg` 90.
- **Today's budget.** Home's numbers. Run `curl -s "$URL/today?zone=America/Chicago" -H "Authorization: Bearer $TOKEN" | tee reports/verify/pair-today/today.json`. `steps` is 0, `glucose` null, `budget.basis` `"profile"`, `budget.burn` ≈ Mifflin-St Jeor for the profile × 1.2, `budget.target` = burn − 500 but at least 1500 (floor), `budget.eaten` 0.
- **Weight is a side effect.** Run `sqlite3 "$RUN/coach.db" 'SELECT weight_kg FROM weight ORDER BY measured_utc DESC LIMIT 1' | tee reports/verify/pair-today/db-weight.txt` (before cleanup; the onboarding weight is stored as a weight).

## Gotchas

- A pairing code works once, for 10 minutes; 5 wrong `/pair` attempts in 10 minutes answer 429 even for a right code. Never re-pair mid-run unless the recipe says to.
- `/today` without `zone` uses the latest upload's zone (UTC before any): pass it explicitly.
- `budget.basis` is `"profile"` until a device's total calories for today arrive, and then `"fitbit"`, whatever the device. No recipe here uploads any.
- Near midnight in the chosen zone, "today" flips and eaten/target recompute against the new day; run the budget check away from that boundary or expect the shift.
