# Working on the code

`task` lists the usual chains (test, install, merge, release). The underlying commands:

```sh
(cd server && python3 -m unittest discover -s tests -t .)   # coach server API tests
android/build.sh :coach:testDebugUnitTest                   # coach app tests
android/build.sh :coach:installDebug                        # rebuild the coach app and install it on the phone (adb)
```

- Build through `android/build.sh`, not `gradlew`: it time-limits Gradle and dumps a hung daemon (#30).
- In `android/`, `:coach` is the coach app; `:app` is only the ticket-01 measurement spike.
- Skills are in `.agents/skills/`, where Codex and other tools look. Claude Code only looks in `.claude/skills/`, so a new one needs a link there: `ln -s ../../.agents/skills/NAME .claude/skills/NAME`. Subagents and hooks stay in `.claude/`: each tool has its own place and format for those.
- The project's rules are in `AGENTS.md` in the main checkout, which every tool reads. Git ignores it, so it stays private and a new worktree has none. `CLAUDE.md` there is a link to it: edit `AGENTS.md`.
- Server deploy, API, prompt rules and database: `server/README.md`. It runs on a public server (`server/cloud.sh`); merging to `main` deploys it.
- Decisions and why: `docs/adr/`. Where an ADR and an issue differ, the ADR is right. The original single-user plan is issue #1.
- Before a PR that changes `server/coach/openrouter.py` (a prompt, the model or what is sent): commit, run `python3 evals/run.py`, open the PR, then `.claude/hooks/eval-check.py comment PR`. You may run it without asking (#81); it has its own key. How it works: `evals/README.md`.
