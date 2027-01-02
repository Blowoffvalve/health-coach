# The factory

The factory is a script on the admin's Mac that builds this project's GitHub issues with Claude and puts them live. You write an issue and label it `ready-for-agent`. The factory writes the code, has it reviewed and tested, looks at the app's screens, merges, waits until the server runs it, and publishes the app. It asks you when the issue leaves a decision open, before a merge that needs your yes, and when something has to be tried on a real phone.

It has two parts:

- **Claude sessions** do what takes judgement: build, review, look at screens, and read your answers. No session may push, merge, publish or reach the server.
- **The script,** `factory.py`, does the rest by fixed rules. It picks the issue, starts the sessions, pushes, reads CI, asks you, merges and publishes.

The decisions behind it: [why it may merge, and what it may not](../docs/adr/0012-the-factory-merges.md), and [why it is four threads](../docs/adr/0020-the-factory-is-four-threads.md).

## From issue to live

```mermaid
flowchart TD
    issue([Issue labelled ready-for-agent]) --> implement[implement: build it, open the PR]
    implement -->|a decision is open| you([You answer])
    you --> implement
    implement --> review[review: read the code, wait for CI]
    review -->|a screen changes| validate[app-validate: look at the screens]
    review -->|no screen changes| ship[ship: merge, deploy, publish the app]
    validate --> ship
    ship -->|needs your yes| yes([You say yes])
    yes --> ship
    ship --> live([Live])
    live -->|if a real phone is needed| check([You check it on your phone])
```

Review, app-validate and ship send a PR back to implement if they find something wrong. After 3 rounds of repairs it asks you how to go on.

## What needs your yes

The factory merges by itself only if none of these is true. The script decides from the changed files, and the reviewer can add reasons but not remove any.

| The PR changes | Because |
|---|---|
| what the app or its web pages show | tests can't see a screen that looks wrong; the pictures are on the PR |
| the database's structure or its upgrade | a mistake could lose health data |
| sign-in, consent or who can see what | a mistake could show someone's health data to others |
| what is sent to an outside service | only approved data may leave the server |
| how the server is deployed, or the app's build, dependencies or permissions | a mistake reaches the server or every phone |
| a wireframe | you approve those |
| the factory, CI, Claude's instructions (`docs/agents/` too), the skills or the hooks | these are the checks that it relies on itself |
| what the AI is asked, if the evals haven't passed on it, or which failed evals stop a change | the evals cost money, so the factory never runs them: ask Claude to |

The exact list is `PROTECTED`, `GUARDS` and `decide` in `factory.py`.

## Running it

```sh
factory/factory.py status   # whose turn each PR is, what waits for you, how much of the plan is used; changes nothing
factory/factory.py history  # one line per issue: how it ended, rounds, time, usage
factory/factory.py telemetry # writes the telemetry page anew, and says where it is
factory/factory.py set-ntfy # where to send messages for your phone
factory/factory.py on       # starts the four threads; each looks for work every minute while the Mac is awake
factory/factory.py off      # stop, also in the middle of an issue; `on` goes on with it
```

Run it from a checkout of its own, which it keeps at the newest `main`: `git worktree add --detach ../health-coach-factory origin/main`. Any folder name will do, but `on` refuses to run in the main checkout. macOS only. It needs `claude`, `gh` and `task`, all signed in and set up. After an update that changes the threads themselves, run `on` once.

Beside the main checkout it makes one folder for each issue it builds, `health-coach-issue-<n>`, and one each for review, app-validate and ship: `health-coach-review`, `-screens` and `-ship`. It throws away whatever else is in those last three, so don't work there.

## Four threads

They run at the same time, and each works on one issue at a time.

| Thread | Takes | Does | Hands on as |
|---|---|---|---|
| **implement** | `needs-work`, then a new issue | builds it, or repairs what came back, and opens or updates the PR | `needs-review` |
| **review** | `needs-review` | has a new session read the code, and waits for every CI job | `needs-screens`, `review-ok` or `needs-work` |
| **app-validate** | `needs-screens` | has the app's screens looked at on emulators | `screens-ok` or `needs-work` |
| **ship** | `review-ok`, `screens-ok` | asks you where that is needed, merges, waits for the deploy, publishes the app | the issue is closed, or `needs-work` |

**`ready-to-merge` is for you: every check the PR needs has passed.** Review sets it beside `review-ok` if no screen changes, app-validate beside `screens-ok` if one does. The threads themselves go by those two. If the factory needs your yes, it asks you then; otherwise it merges the PR itself.

### The states of a PR

Each state is a label on the PR, except `building` and `closed`, which are about the issue.

```mermaid
stateDiagram-v2
    state "building (issue: in-progress)" as building
    state "needs-you" as needs_you
    state "needs-review" as needs_review
    state "needs-screens" as needs_screens
    state "needs-work" as needs_work
    state "review-ok + ready-to-merge" as review_ok
    state "screens-ok + ready-to-merge" as screens_ok
    state "closed (issue)" as closed

    [*] --> building: ready-for-agent
    building --> needs_review: pushed
    building --> needs_you: a question, or stuck
    needs_you --> building: you answer
    needs_work --> building: implement takes it

    needs_review --> review_ok: passed, no screen changes
    needs_review --> needs_screens: passed, a screen changes
    needs_review --> screens_ok: passed, and an earlier look still counts
    needs_review --> needs_work: a problem, failed CI, a conflict, or you want a change

    needs_screens --> screens_ok: the screens are fine
    needs_screens --> needs_work: a problem, a conflict, or you want a change

    screens_ok --> needs_screens: main changed the same part of the app
    screens_ok --> needs_work: you want a change, failed CI, a conflict, or the issue's labels were changed
    review_ok --> needs_work: you want a change, failed CI, a conflict, or the issue's labels were changed

    review_ok --> closed: merged and live
    screens_ok --> closed: merged and live
    closed --> [*]
```

- **Your yes is not a state.** While ship waits for it, the PR stays at `review-ok` or `screens-ok`.
- **`needs-you` is on the PR only if there is one.** A question from before the first push is only on the issue, which gets `ready-for-human` either way.
- **An issue closes when it is live,** also with something left to check on a phone, so that the open issues are what is still to be done. The check stays open in the questions file, and the closed issue keeps the label `built` until you answer it. If the check fails, `built` stays, and what is wrong becomes a bug issue of its own.
- **If the issue loses `ready-for-agent` or `in-progress`,** ship doesn't merge. The PR goes back to `needs-work`, and implement then asks you how to go on, so it ends up at `needs-you`.
- **Closing the issue** ends it from any state before the merge.

**They talk on GitHub, and nowhere else.** The label on the PR says whose turn it is, and comments there say what was found. Each thread has notes of its own on the Mac, which the others never read. `needs-you` means that implement waits for your answer. Anybody can comment on a public repository, so the factory reads only comments from your account, knows its own by a hidden last line, and runs only the code of its own PRs and of yours that have one of these labels.

### PRs that the factory didn't build

**Put one of the labels on a PR of yours, and the factory takes it from there,** up to the merge, the deploy and the app. `needs-review` is the usual one. The PR has to come from your account, from a branch of this repository, and go into `main`. A draft is left alone, and so is a PR without one of these labels.

- **A label says that the steps before it are done.** With `review-ok` or `ready-to-merge` no reviewer reads the code. CI, a look at changed screens, and your yes where one is needed are never skipped.
- **With `needs-work`,** write on the PR what has to be done. The builder commits to the PR's own branch, from a checkout of its own, `health-coach-pr-<n>`. Pull before you go on there yourself. The newest `main` is merged into it too.
- **If you push after the review,** it is reviewed again before the merge.
- **There is no issue of its own,** so questions are on the PR and in `.scratch/issue-<PR's number>-questions.md`, `urgent` goes on the PR, and closing the PR drops it. Its title and text stay as you wrote them. An issue is closed only if the text says so ("Closes #12"), by GitHub.
- **While the factory waits for an answer,** any comment from your account on the PR is read as that answer, also one that a Claude session writes. Only the evals' report isn't.

1. **Implement** picks an issue that the owner wrote, that nobody is assigned to, whose blockers are closed or `built` (or one is [ready to merge](#issues-that-wait-for-each-other)), and that has no branch or worktree from someone else. The lowest number goes first. It builds in `../health-coach-issue-<n>` (named after the main checkout's folder), on the branch `issue-<n>-factory`. Work that came back goes before a new issue, but anything `urgent` goes before both. What it is building is finished first, unless that waits for the plan's week: then it is set aside. You can set `urgent` at any time. After 3 rounds it asks you; sorting out a conflict with `main` uses up none. Any number of issues can wait for you: it goes on with the next.
2. **Code is public before it is reviewed**, because the reviewer gets it from the PR. Each push is checked first for this Mac's private values.
3. **Review** sends the reviewer's problems and a failed CI back together. A PR that passed, and then only had conflicts with `main` to sort out, isn't read as a whole again: the reviewer reads how they were resolved and how the PR goes with what came in. Any other commit since, or any other problem, means a full review. The reasons to ask you from the review before stay.
4. **App-validate** takes the newest `main` in first, because a look at older code may be thrown away when it's merged. A conflict goes back to implement without a look. Then it runs the app on two emulators with made-up data, by the `app-verifier` agent's instructions. It counts only once that pass is recorded (`.claude/hooks/app-check.py`). If nothing could be looked at because the Mac slept meanwhile, with its lid closed for example, it looks again by itself, and asks you after the third time. **A problem on a screen is shown, not described:** a screenshot of its own, with a box around the spot and a caption of a few words. If the session leaves that out, it is asked for it once. A problem without a picture, for example because the app didn't build or start, is one line that says so. The builder gets the same pictures, and which screen, which text size and what exactly is wrong, from the comment's hidden last line. All pictures go on the PR, from the branch `screenshots`, which nothing merges or deploys. Its build doesn't know the server's address, so that no picture shows it.
5. **Ship** merges what changes no screen and nothing sensitive by itself, between 9:00 and 21:00, so that you're awake if something breaks. If that would put an open PR of yours in conflict, yours goes first, for at most a day. An `urgent` issue, and a PR you said yes to, are merged at any hour. It takes the newest `main` in first and waits for CI on the two together. If `main` meanwhile changed a file that the PR changes too, or a piece that many screens share (the theme, the app's resources, manifest or build file, and `web.py` for a PR with web pages), the screens are looked at again. Other changes to the app don't cancel a look.

**Your yes on the PR,** in whatever words, merges it, if it is your last comment there and you wrote it after the last check that the PR needs passed: once it has `ready-to-merge`. That goes for every PR, whether a screen changes or not. It still counts if only the newest `main` went in since, without a conflict; after any other change you are asked again. Anything else you write there goes along with the next problem that is found, but doesn't send work back by itself: for that, answer in the questions file, which also goes before what you say on the PR.

## Issues that wait for each other

An issue whose one open blocker is `ready-to-merge` doesn't wait until that is live: it is built on the blocker's branch. Its PR goes into that branch, so it shows, and is reviewed and looked at for, only its own changes.

- **Everything below it has to be `ready-to-merge`** when it starts, and at most 3 unmerged PRs stand on each other. With two open blockers it waits, as before. Issues that stand on nothing go first.
- **They are merged from the bottom up.** You're asked about each PR as soon as it is ready. A yes to one that stands on another counts once that is merged, and until then you can still change your mind.
- **If you have something changed lower down,** the ones above take that in when it's their turn, or when it is merged. A conflict goes to the builder, and the screens are looked at again if they share what changed.
- **If one below is dropped,** you're asked what becomes of its changes in the one above. That one then goes into `main`, and is reviewed as a whole.

## New builds of the app

Each new build goes to Google Play's internal testing, where you are the only tester. Play installs it by itself, which can take a day: to try it at once, tap **Update** in the Play Store. You get a message with at most 3 things to check and two buttons, "All work" and "Something's wrong".

**Whether it arrived** the factory reads itself, so it never asks you. The app already reports its version to the coach server, which keeps that in its database. Ship reads it from there (`GET /setup`, with the Mac's read-only token) once an hour until each build has arrived, and never contacts your phone. If the server can't be reached it tries again every round, and the log says so after 5 minutes: a deploy restarts the server, which is no fault. The log and the build's entry in `builds.json` then say so, once. If your phone still reports an older version 24 hours after publishing, you get one message. `status` shows the version your phone runs, and when it said so. Without a report, or when the server can't be reached, everything else goes on.

**Other owners get nothing yet.** They will get builds on closed testing, which isn't set up (`server/README.md`, App updates). Once it is, `"others_on_play": true` in the factory's settings turns this on: once a week, from Sunday 10:00, they get the newest build that

- has been on internal testing for 2 days,
- has nothing in it that you said is wrong, unless the fix is in it too,
- has no unanswered check about medicine reminders or alarms. Other checks don't hold it back.

If none qualifies, you're told why, and it goes as soon as one does. The build of an `urgent` issue goes to everyone once you answer that it works.

## When it needs you

You get a message, and the questions are in `.scratch/issue-<n>-questions.md` in the main checkout: the same file, in the same layout, as when you work on an issue by hand. Each round has every decision the issue needs, each with a recommendation, in at most 70 words. Write under **Answer:**, in your own words, and save; agreeing takes the recommendation. Once the whole round is answered it goes on, and adds "What I took from round N" to the file. It only ever adds to the end of a file, or fills in an answer you gave on your phone or on GitHub. It leaves the file alone for 2 minutes after you save, in case you're still typing.

- **How your words are read:** no set phrase is needed. A few plain ones ("yes", "ok", "not yet") are taken as they are; a short Claude session without tools reads the rest, once per answer, and the log says how it was read. Only a clear approval that asks for nothing else merges. If it can't be read, nothing happens and the next round tries again.
- **A PR to merge:** saying it can go in merges it. A change, a condition or a question goes to the builder; asking it to wait leaves it.
  - **A yes counts only for the version of the PR you were asked about.** It stays good if only the newest `main` goes in, without a conflict, and what `main` changed doesn't cancel the look at the screens (see Ship, above). After any other change the question is closed, with a line in the file that says so, and you are asked in a new round, with a message, once the new version is ready.
  - **While another thread has the PR,** for example to look at its screens, a yes doesn't count yet, and the file says why, also if you wrote it on the issue. If nothing changes, it is merged after that. A change you ask for then still goes to the builder.
  - "Approved" in a comment on the PR is enough too, on any PR with `ready-to-merge`. So is merging or closing it on GitHub.
- **A question:** the answers are copied to the issue, which is public. You can also answer with a comment on the issue or on its PR, with no label: see below. Setting `ready-for-agent` again still works, and it then goes on with whatever the issue says.
- **A question about something wrong on the app's screens** begins with the marked pictures, before any text, on the issue and in the file. That goes for the builder's own questions about it too: the pictures are above the first one.
- **A comment on the issue** counts as your answer if you wrote it after the factory's latest question there. That goes for a PR to merge too. **While the PR has `needs-you`, a comment on the PR counts the same way,** also one that a Claude session writes from your account. "Approved" then answers the question, and the work goes on. It merges nothing: you are asked for that yes once the PR is `ready-to-merge`. Several comments in a row are one answer, and it waits until the last is 2 minutes old. What you write in the questions file goes first. If a round has several questions and your comment doesn't clearly answer them all, it asks once for the rest. A yes to merge counts only for what the PR held when you wrote it. If you wrote on both the issue and the PR, the later one counts. Only comments from your account count, and the factory knows its own by a hidden last line.
- **A check on your phone:** that it works, or what is wrong. That becomes a bug issue for you to label. An answer that ends with a question mark is neither: the build isn't marked as wrong, and a new round quotes your question and asks again.
- **It stopped itself,** after a failed deploy for example: `status` says why, and `on` starts it again. It also stops when it was interrupted 3 times at one issue, by an error of its own for example. That is for Claude to fix, so it asks you nothing about the issue. Being turned off, stopping itself, and whatever happened before an update of the factory don't count.

To keep it off an issue it is building, take `ready-for-agent` away: it won't merge.

Closing an issue on GitHub drops it, also when it is being built or waits for you: its questions are closed too, and nothing is merged. Its branch, and its PR if it has one, stay.

**Messages** go through ntfy, once `factory/factory.py set-ntfy` has saved a topic. They hold only what is on GitHub already, and which version of the app your phone runs and how its last update went. A tap on one that asks you something opens its issue, where the questions are too. Whoever knows the topic's name could read them and press the buttons, so it is long and random, and a button never merges anything. They are quiet from 21:00 to 9:00. What went live is in one message a day.

## Settings

`~/.config/coach/factory.json`, for what should differ from:

```json
{"rounds": 3, "plan_share": 0.8, "ahead_of_week": 0.1,
 "merge_from": 9, "merge_to": 21, "weekly_day": 6, "weekly_hour": 10, "stack": 3}
```

- **`ahead_of_week`:** it also waits while the share of the plan's week that is used is this much ahead of the share that has passed, so that enough is left for you. An urgent issue doesn't wait for that.
- **`weekly_day`:** 0 is Monday.
- **`stack`:** how many unmerged PRs may stand on each other, as below. 1 turns that off.
- **`plan_share`:** once this much of the plan's 5-hour or weekly limit is used, by any of your sessions, the factory stops and waits until that limit starts again.

The plan's share is the only limit on usage. There is none in dollars, because nothing is billed by session. A single session is ended by time: 2 hours for building, 1 hour for looking at screens (1½ if the change is to how every screen looks) and 40 minutes for reviewing. Once it has answered, it gets a minute to end by itself, and then its answer is used.

**It uses the Claude subscription and nothing else.** It refuses an API key or another provider, and stops if it can't see how much of the plan is used. The figures arrive while a session runs, so to be certain of never paying more, also turn extra usage off in Claude's settings.

## Following it

Everything is in `~/.local/state/coach-factory/`, and stays on the Mac:

- **`log`** has a line for every step, with the thread it is from, such as `[review]`, and every 5 minutes while a session is busy: how long, how much of the plan is used, and the last thing it did. When a session ends, its line also says how large its context was at the start and at the end, in tokens, and how much of what fits that is. What the reviewer found is there in full. What it needs from you isn't: the log only says how many questions there are and names the file to answer them in. `tail -f` follows it.
- **`history.jsonl`** has every session, every time work was sent back, and how each issue ended. `history` sums it up.
- **`telemetry.html`** is written again whenever an issue goes live or stops for you. It has totals, costs by model, and for each issue what building, fixing and reviewing cost, what it waited for, and its sessions with their time, context, tokens and model. It also has how large the context gets in each kind of session, and what each reviewer costs and finds. When an issue goes live, the log gets a line with the same figures.

A cost is Claude Code's estimate, tokens times the list price, and isn't billed. A session that goes on from an earlier one reports a total that includes the earlier one, so only the run's own figures are used. A session that was stopped didn't say what it took: the page says "unknown".

What Claude did, command by command, is in the sessions' own transcripts, in `~/.claude/projects/`, one folder per worktree.

## The code

| File | What is in it |
|---|---|
| `factory.py` | the commands, the four threads, what needs your yes, and the limits on the plan |
| `questions.py` | the questions files in `.scratch/` |
| `notes.py` | comments on GitHub, with the hidden last line |
| `screens.py` | what the session that looks at screens is asked, and its report on the PR |
| `builds.py` | which build may go to every phone |
| `installed.py` | which version your phone runs, from the server's database |
| `phone.py` | messages through ntfy, and the answers from their buttons |
| `telemetry.py` | the page with what each issue took |
| `test_factory.py` | the tests: `python3 factory/test_factory.py` |
