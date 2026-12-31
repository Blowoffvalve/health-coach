# Coach app verification map

What an owner can do in the app, how to get there, and what proves it works. Read this, then the file for what you changed.

## Baseline

- `app.py start` has passed its `doctor`. Every recipe starts on Full Home: `app.py home`.
- Made-up owner: male, 180 cm, 90 kg; breakfast and dinner times; sleep 23:00 to 07:00; two weeks of steps, sleep, heart rate and glucose in the emulator's Health Connect (`src/demo/`), and a glucose of 110, half an hour old, on the server only (Home shows the phone's own, see [home.md](home.md)). Every feature on. No medicines, meals, blood pressure, lab reports or caregivers, and no walking times.
- `V=.claude/skills/verify-coach-app/app.py`, from the checkout's root.

## Conventions

- Tap by the words on the screen, never by coordinates. Labels are exact, capitals included.
- `tap`, `fill`, `back` and `look` drive the normal-text emulator. `sweep` uses both; the two share one server, so what one saves the other shows after `home`.
- A step whose precondition isn't met is a failure to report, not one to skip. Name the command and what was missing.
- An entry point you didn't drive isn't verified by another one.

## Features

- [Home](home.md): Full and Simple Home, and More.
- [Settings screens](settings.md): weight, profile, budget, meal, sleep and walking times.
- [Web pages in the app](web-pages.md): medicines, reminders, blood pressure, lab reports, features, sharing.
- [Pairing](pairing.md): a new phone joins with a code.
- [Guided setup](setup.md): the steps that get a phone ready, after pairing and from Home.

Not mapped yet: logging a meal (needs a camera and the AI model), missed meals, moving to a new phone, saving a copy, turning coach off.
