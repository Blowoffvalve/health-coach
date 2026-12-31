# Guided setup

The list of settings a phone needs, one step per screen. It opens after pairing, and Home leads to it until every step is done.

## Sub-features

- `setup-list`: every step, "Done" or why it matters, and how many are left.
- `setup-step`: what to do, "Open the setting" and "Do this later". It goes on by itself once the setting is on.
- `setup-end`: names what is left, or says that the phone is set up.

## How to get to it (user POV)

- Pair a phone ([Pairing](pairing.md)), or tap "Set up this phone" on Home.

## Driving it with app.py

Preconditions: baseline.

- **Open three steps.** `$V settings off`. Home shows "Set up this phone" with "3 steps left".
- **The list.** `$V tap "Set up this phone"`, then `$V shot setup --expect "Health readings,Running in the background,Notifications,Updates,Next step"`.
- **A step.** `$V tap "Next step"` opens "Let the app run in the background". `$V tap "Do this later"` goes on to the next.
- **Notifications refused.** On "Let the app show reminders", `$V tap "Open the setting"`, `$V tap "Don’t allow"` (Android's own apostrophe). The page now says to turn on the switch at the top, also after leaving the step and coming back, and "Open the setting" opens the screen with that switch.
- **The end.** Leave all three for later: "3 steps still to do". `$V tap "Go to Home"`.
- **Done again.** `$V settings on`: the line is gone from Home.

## Gotchas

- `shot` looks at both emulators; `settings` and `tap` drive one. For the large-text one, do the same with `VERIFY_DEVICE=large` first.
- An emulator isn't a Samsung and has no watch, so those four steps never show. Say so.
