# Coach server verification map

This directory is the maintained source for verifying the user-facing behavior of the coach server's API — the routes the Android app calls. Read this index before driving the server, then use the matching feature file as the recipe. The route reference behind everything here is `server/README.md`, the API section; when a recipe and it disagree, the README wins and the recipe must be fixed.

## Baseline preconditions

- Launch with `.agents/skills/verify-coach-server/run.sh start` and pair with `run.sh pair`; every recipe assumes `$RUN`, `$URL`, `$TOKEN` set as in the skill's Launch section.
- A fresh database in which the owner has agreed to everything (`run.sh pair` does that): no profile, no samples, no meals, no weights, settings all null, and one reminder ("Choose your features") that the scheduler sends soon after. A 428 means the owner hasn't agreed.
- No `OPENROUTER_API_KEY` and no `GITHUB_TOKEN` in the environment — the server stays fully local (meals answer 503, bug reports are stored, not filed).
- Run `run.sh doctor "$RUN"` and require: process up, port owned, 401 without a token.
- Never drive an instance that was not started by this verification run, never point `COACH_DB` at a real database, never run these recipes against the public server.

## Driving conventions

- Start every recipe from the baseline state unless its preconditions say otherwise.
- Treat every command as literal. Keep quoted names and flags unchanged, except timestamps, which are computed with `date -u` as shown.
- Pass `zone=America/Chicago` (offset -21600) everywhere a zone applies; never rely on the machine's zone.
- A second, read-only view always follows a mutation (the mutation's own response is not proof of stored state).
- Save request, response and the second view under `reports/verify/<feature>/`; copy any `sqlite3` query output there too, before cleanup removes the database.
- Meal estimation and the morning summary need the OpenRouter model: without `OPENROUTER_API_KEY`, `POST /meals` and estimate re-runs answer 503. That is the expected local result for a keyless server, not a failure — and never set a real key to make it pass.
- `POST /bugs` files a public GitHub issue when `GITHUB_TOKEN` is set: in verification it must be run only without the token, so the report is stored and `issue` comes back null.

## Proof and skip reporting

- Capture the action and the resulting state, not only the final response.
- Mutation proof includes the response body and a read-only second view (a `GET`, or a `sqlite3` row).
- Record the feature ID and entry point with every artifact set.
- Report an unreachable path with the attempted command and the unmet precondition.
- Do not report a skipped entry point as verified through a different path.

## Features

- [Pair and onboard](./pair-today.md) covers pairing, the profile, and today's budget from the profile.
- [Settings](./settings.md) covers meal windows, walk times and sleep settings: round-trip and validation.
- [Samples and today](./samples-today.md) covers uploading Health Connect records and today's view of them.
- [Weights and budget](./weights-budget.md) covers logging weights and the budget's burn updating.
- [Notifications](./notifications.md) covers the event stream, test notifications, delivery and the daily list.
