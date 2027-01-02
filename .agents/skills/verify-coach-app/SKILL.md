---
name: verify-coach-app
description: Run the coach Android app on emulators against a throwaway local server with made-up data and every feature on, drive it by its visible labels, and screenshot screens at normal and large text with layout checks. Use before merging or publishing any change under android/, any change to web pages the app shows, or anything that adds or renames a button; to reproduce a screen bug; or when asked whether a screen was checked.
---

# Verify the coach app

Unit tests don't look at the screen: "My lab reports" once shipped at one letter per line with every test green. This runs the real app (`android/coach`) and shows it to you.

The driver is `app.py` beside this file, run from the root of the checkout you want to check (a worktree is fine). Standard-library Python; `app.py --help` lists the commands.

```sh
V=.claude/skills/verify-coach-app/app.py
```

It never touches a phone that is plugged in, the public server or real health data. Never put a real pairing code, token or reading into it.

## Launch

```sh
$V start      # about 45 s
```

Builds the app (with `-PdemoHealth`, which no phone's build has), starts `python3 -m coach serve` on a free port with an empty database, boots two emulators (normal and 1.5x text), seeds a made-up owner with every feature on, puts two made-up weeks in each emulator's Health Connect, pairs both and opens Full Home. It returns once `doctor` passes. If the start fails, it stops what it started.

- Needs `android/local.properties` (`task setup` copies it into a worktree) and one emulator made in Android Studio. The emulators run read-only, so nothing is kept.
- One run per checkout; other checkouts can have their own at the same time. Each run needs memory for two emulators, so stop it when done.
- The server gets no API keys: photos aren't read by AI and bug reports aren't filed. A stand-in writes down what is said (`serve.py`).

After changing the app: `$V install`. After changing `server/`: `$V stop`, then `$V start`.

## Doctor

```sh
$V doctor
```

Read-only: server, port, emulators, app version, whether the build has every source change, and that the app is paired with this run's server. Run it first when anything looks off.

## Drive

**A changed screen:** sweep it, with Home. About 15 s a screen; no names sweeps all 20 (about 5 minutes: run it in the background).

```sh
$V sweep home weight
```

**Anything else** goes by the label on the screen, on the normal-text emulator:

```sh
$V tap "Log weight"            # scrolls to it, taps, prints what is on screen then
$V fill "Weight, lb" 187       # replaces what the field holds
$V look                        # the text on screen now
$V back                        # Android's back; `home` reopens the app
$V mode simple                 # Simple Home; `mode full` goes back
$V shot NAME --expect "A,B"    # the open screen at both sizes, and that these labels are there
```

To drive the large-text emulator, put `VERIFY_DEVICE=large` before a command. `$V dark on` gives both the phone's dark theme. The app follows it; the medicine alarm is then a darker blue.

`$V narrow on` turns the large-text emulator into the smallest phone the screens have to fit, 360 wide at 200% text, until `$V narrow off`. No word may break there. `sweep` then looks at it in place of 1.5x text; before a `shot`, open the screen on both emulators.

**A widget** is drawn by the phone's home screen, not by the app, so it has its own command:

```sh
$V widget meal --expect "Log a meal"   # puts it there if it isn't yet, and pictures it at both sizes
$V widget meal --small                 # the same at its narrowest, where it has another layout
$V widget medicine                     # what it shows depends on the medicines
```

The pictures are `widget-meal-<normal|large>-1.png`, and so on. Coach needn't be in front, but is needed for `shot`: `$V home` goes back to it.

What to drive, and what proves it: [features/README.md](features/README.md).

**Added a button or screen?** Add its label to `FULL_HOME` or `SCREENS` in `app.py` in the same change. A button squeezed to nothing isn't on the screen at all, and only that list notices.

## Evidence

`reports/verify/app/` in the checkout, which git ignores: `<screen>-<normal|large>-<page>.png`, top to bottom, and `-text.txt` with the words on it.

`WRONG` and exit code 1 mean squeezed text, a missing label, a crash, or another app in front. **`ok` isn't a pass until you have opened the pictures, both sizes, every page of each changed screen.** The checks miss words broken in two, text cut off, poor contrast and overlaps.

- Something wrong: show it rather than describe it. `$V mark weight-large-1.png --at 5,40,60,48` makes a copy with a box around that spot (left, top, right, bottom, in % of the picture) and prints its name. It works after `stop` too. Open it to see that the box is right.
- Fixing a bug: show it first. `$V install <APK of the old build>`, `sweep`, keep the pictures under another name, then `$V install`.
- Something saved: show it a second way, by reopening the screen or asking the server (`run` and `port` are in `reports/verify/app/.run.json`, the token in `<run>/token`).
- In the PR, say which screens were looked at, at which sizes, and what wasn't. Pictures hold made-up data only, but ask before uploading them.

## Before a PR

`gh pr create`, `gh pr merge`, `task merge` and `task release` are stopped (`.claude/hooks/app-check.py`) when the PR changes what the app shows and there is no pass for exactly that code. The pass comes from the `app-verifier` agent, not from whoever made the change: commit, then start it with the checkout's path and the screens that changed.

## Cleanup

```sh
$V stop
```

Stops the server and emulators that `start` started, by process id, and deletes the database. Check that `reports/verify/app/` still has the pictures.

## What an emulator can't show

The alarm's sound, silent mode and the locked screen, a Samsung's own screens, watches and sensors, the camera, and updates of the app. Say so rather than calling them checked.
