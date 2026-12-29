# The factory

Takes issues labelled `ready-for-agent` from the label to the running server, one at a time. Why it may merge, and what it may not: [ADR 0017](../docs/adr/0017-the-factory-merges.md).

```sh
factory/factory.py status   # what is next, what waits for you, what today cost; changes nothing
factory/factory.py on       # a round every 5 minutes while the Mac is awake
factory/factory.py off      # stop, also in the middle of an issue; `on` goes on with it
```

Run it from a checkout of its own, which it keeps at the newest `main`: `git worktree add --detach ../health-factory origin/main`. macOS only. It needs `claude`, `gh` and `task`, all signed in and set up.

## What it does with an issue

1. **Picks** the lowest-numbered one that the owner wrote, that nobody is assigned to, whose blockers are closed or `built`, and that has no branch or worktree from someone else.
2. **Builds** it in `../health-issue-<n>`, on the branch `issue-<n>-factory`.
3. **Reviews** it in a new session. Problems go back to the builder: 3 rounds in all, counting failed CI and conflicts with `main`.
4. **Pushes** it, opens the PR and waits for CI on that exact commit.
5. **Merges** it, waits until the server runs it, and publishes the app if `android/` changed.
6. **Closes** the issue, or labels it `built` if a check on a real device is left.

## When it needs you

You get a notification on the Mac, and the issue gets `ready-for-human` and a comment that says why.

- **A PR to merge:** merge it, and the factory does the rest.
- **A question:** answer it in the issue and set `ready-for-agent` again. It goes on from what is there.
- **It stopped itself,** after a failed deploy for example: `status` says why, and `on` starts it again.

To keep it off an issue it is building, take `ready-for-agent` away: it won't merge.

## Settings

`~/.config/coach/factory.json`, for what should differ from:

```json
{"daily_usd": 60, "build_usd": 20, "review_usd": 5, "rounds": 3, "plan_share": 0.8}
```

- **`plan_share`:** once this much of the plan's 5-hour or weekly limit is used, by any of your sessions, the factory stops and waits until that limit starts again.
- **The dollars** are Claude Code's estimate of what a session takes, not a bill. `build_usd` and `review_usd` are the most for one session; no issue is started once less than `build_usd` is left for the day.

**It uses the Claude subscription and nothing else.** It refuses an API key or another provider, and stops if it can't see how much of the plan is used. The figures arrive while a session runs, so to be certain of never paying more, also turn extra usage off in Claude's settings.

Its log and state are in `~/.local/state/coach-factory/`. Tests: `python3 factory/test_factory.py`.
