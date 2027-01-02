# The factory merges what it built, except where a mistake can't be undone

Decided 2026-12-28. Changed 2026-12-29: the owner merges what changes the app's screens. Changed 2026-12-30 by [ADR 0020](0020-the-factory-is-four-threads.md): four threads at once, and code is pushed before its review. Changed 2026-12-30: a look at the screens outlives changes to other parts of the app. Changed 2026-12-31: it also merges PRs that it didn't build. Extended 2027-01-02 (#400) to the iPhone app, which isn't built yet.

`ready-for-agent` used to mean only that an issue was specified well enough: a person still started the work, had it reviewed and merged it. Now a script on the admin's Mac (`factory/`) does that, one issue at a time: a Claude session builds, a second one reviews, CI runs, and the script merges, waits for the deploy and publishes the app. The reviewer doesn't see the builder's reasoning.

A person still merges a change to what the app shows, the database's structure, sign-in, consent, who can see what, what goes to an outside service, a screen without an approved wireframe, the app's permissions or dependencies, or the scripts and checks the factory relies on. Tests that pass aren't enough proof there: a mistake could lose people's health data or show it to someone else. The script decides this from the changed files, and the reviewer can add reasons but not remove them.

For the app's screens the reason is another one: the tests and the reviewer read code, and neither sees that a button is squeezed to one letter a line. So a validator, a second process beside the builder, has the screens looked at on emulators and puts the pictures on the pull request, and the owner decides from those.

A look counts for the PR as it was seen. If `main` changes the app before the merge, the screens are looked at again only if both changed the same file, or `main` changed a piece that many screens share, such as the theme. Before, any change to the app cancelled every open PR's look, at about 18 minutes each, one at a time.

The factory also takes a PR that the owner, or a session of theirs, made by hand, once it has one of the labels that a thread goes by. The same rules decide what needs the owner's yes. Only PRs from the owner's account and from this repository count, because their code runs on the Mac. A label set by hand is the owner's word that the earlier steps are done, so `ready-to-merge` skips the reviewer, but never CI, the look at the screens or the owner's yes.

**The iPhone app goes through the same factory** (#400), by the same rules for what needs the owner's yes: every changed screen, its permissions, build and dependencies, and sign-in. The factory learns this before the first iPhone screen is built.

- **Screens** are looked at on two simulated iPhones: a current one with normal text on the newest iOS, and the smallest that runs the app, with text about 1.6 times as large, on the oldest iOS it supports. A fault that shows only in another mix can be missed. All four mixes would double the time for each screen.
- **What only a real iPhone shows** (alerts on a locked phone and through Focus, VoiceOver, installing and updating) is merged first and checked afterwards, as on Android. Caregivers get no version while a check about alerts or signing in is open.
- **The owner's own iPhone** gets every new version through TestFlight, also after the first release.
- **Caregivers** get updates through the App Store without the owner's yes, from the first update on: each Sunday the factory sends Apple the newest version that the owner has had for 2 days and didn't call wrong, and it goes out once Apple approves it. The owner sends the first release. A change to the store page, or to what Apple is told about data, needs the owner's yes. Turned down: a yes to each release, for all or only the first three updates.

If Apple refuses the App Store and the app is handed out Ad Hoc, the last two points are decided again.

## Consequences

- The owner merges every change to the app's code or its web pages, also one that turns out to look the same. That is slower than before, and nothing goes to a phone unseen.
- Two changes in different files that only look wrong together can reach the owner's phone unseen. The owner accepted that for the time it saves.
- The pictures are public, on the branch `screenshots`: made-up data only, from a build that doesn't know the server's address.

- Other changes go live without a person having read them. The checks are CI, the reviewer, and the deploy's own way back to the version before.
- The sessions can't push. Only the script does, after the review, because the repository is public. It passes on only what the owner wrote in an issue, since anybody can comment there.
- It works only while the Mac is awake: publishing needs the app's signing key, which stays there.
- It runs on the admin's Claude subscription only, never an API key, a paid service or extra usage. Near the plan's limit it waits, so it is slower in a busy week.
- A failed deploy stops the factory until a person turns it on again.

Turned down: stopping at a pull request, which leaves the owner running the loop, and running it in GitHub Actions, which would need the signing key and access to the server there.
