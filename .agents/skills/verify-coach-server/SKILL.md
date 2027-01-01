---
name: verify-coach-server
description: Drive the coach server end to end and prove behavior. Launches the real HTTP server on a free local port against a throwaway database, pairs a test phone, exercises the API routes the Android app uses, and captures JSON evidence under reports/verify/. Use before merging a server change (merging deploys it), to verify a bug fix, or to reproduce what the phone sees.
---

# Verify the coach server

The coach server (`server/`, Python 3 stdlib + SQLite) is the brain of the health-coach app: the Android app (`android/`) is a client of its HTTP API. This skill drives the real server over HTTP the way the app does, on your own machine, with no real data and no external calls.

**What this is not.** It never touches the public server, the real database, or real health data, and it never sets `OPENROUTER_API_KEY` or `GITHUB_TOKEN` — without them the server makes no external calls (meal estimates answer 503, bug reports are stored not filed), which is exactly what a local run should do.

## Launch

```sh
.agents/skills/verify-coach-server/run.sh start [rundir]
```

- Creates `rundir` (a fresh temp dir) if not given, picks a free port, starts `python3 -m coach serve` on `127.0.0.1` with `COACH_DB=<rundir>/coach.db`, and returns only once the log shows `coach listening on 127.0.0.1:<port>` — ready means the database is initialized and the port is served, not just that a process exists.
- Writes into the run dir: `url`, `port`, `server.pid`, `server.log`, `db path` is `coach.db` beside them.
- Two instances can run side by side: separate run dirs, separate ports, separate databases. Drive only instances this script started.

Then pair a test phone and set up the shell the rest of the commands assume:

```sh
RUN=<rundir>
URL=$(cat "$RUN/url")
.agents/skills/verify-coach-server/run.sh pair "$RUN"
TOKEN=$(cat "$RUN/token")
```

`run.sh pair` creates a pairing code against the same database (the running server picks it up from there), posts it to `POST /pair` like the app's pairing screen does, and stores the token in `$RUN/token` (mode 600). It then agrees to every question of `GET /consent`, because until the owner has, almost every route answers 428.

## Doctor

```sh
.agents/skills/verify-coach-server/run.sh doctor "$RUN"
```

One read-only check: process up, the port owned by our own pid, unauthenticated `GET /status` answering 401 (auth enforced), and with a token, `GET /status` answering the revision (`unknown` for a local checkout without `server/REVISION`) and the sample types. Run this first whenever anything about the instance looks off.

## Drive

Plain `curl` with `Authorization: Bearer $TOKEN`; every route except `POST /pair` needs the token (a wrong or missing one answers 401). Always pass an explicit `zone` (the recipes use `America/Chicago`, offset -21600) so results don't depend on the machine's clock.

```sh
curl -s "$URL/today?zone=America/Chicago" -H "Authorization: Bearer $TOKEN"
```

The recipes for what to drive are the feature map: `features/README.md` plus one file per user-facing feature. Start there; a proof that drives one entry point is incomplete when the map lists others. The authoritative route reference is `server/README.md` (the API section) — the map's commands defer to it.

## Evidence

Proof artifacts go in `reports/verify/<name>/` (under `reports/`, which is gitignored) — never in the run dir, which cleanup deletes.

- Capture the action and the resulting state, not just the final answer: save each request body, its response, and then a second, read-only view that shows the change landed (e.g. after `PUT /profile`, also `GET /profile`; after `POST /samples`, also `GET /today` and `GET /samples?type=...`).
- Verify side effects in the database alongside the responses: `sqlite3 "$RUN/coach.db" 'SELECT ...'` and save the output. Do this before `stop` removes the database.
- Each artifact set names the feature and entry point it proves (`<feature>-<step>.json` or `.txt`).
- A journey's precondition that the fresh instance can't meet is a failure to report, with the reason, in that feature's `Gotchas` — never weaken the journey to make it pass.

## Cleanup

```sh
.agents/skills/verify-coach-server/run.sh stop "$RUN"
```

Kills exactly the pid the run started (never by process name), removes the run dir, and leaves `reports/verify/` evidence in place. Confirm after cleanup that the evidence directory still exists — a cleanup that eats the proof has failed.

## Helpers

`run.sh` (shown above) is the only helper; it must be executable (`chmod +x` if it isn't). Subcommands: `start [rundir]`, `pair <rundir>`, `doctor <rundir>`, `stop <rundir>`.
