# Home

What the owner sees on opening the app. Full Home shows today's numbers and a button for everything. Simple Home shows a greeting, today so far and two rows, with the rest under More.

## Sub-features

- `home-full`: every button of the features that are on is there and readable.
- `home-simple`: the greeting, today so far, "Who can see my data" and "More".
- `home-more`: everything Simple Home leaves out.
- `home-offline`: the same without the server: the budget, today's meals and to-dos, and no error.

## How to get to it (user POV)

- Open Coach.
- Switch between them on Full Home with "Simple or Full Home", or in More with "Home".

## Driving it with app.py

Preconditions: baseline.

- **Full Home.** `$V sweep home`. `ok` at both sizes. In the pictures no word is broken, and buttons that don't fit are on a new line.
- **Simple Home.** `$V mode simple`, then `$V shot simple-home --expect "More,Who can see my data"`.
- **More.** `$V tap More`, then `$V shot simple-more --expect "My lab reports,My blood pressure,Something isn't working"`.
- **Back to Full.** `$V mode full`. `$V look` lists "Today".
- **Without the server.** `$V home`, then the emulator's flight mode, then `$V home`: the same calories as before, no "…" and nothing about a connection. "Log a meal", a row under "Eaten before": back on Home its calories count, and "Today's meals" has it. After flight mode it is there once.

## Gotchas

- `mode` changes the database directly. When the change is about switching Home, use the "Simple or Full Home" page instead.
- The broken "My lab reports" (December 2026) needed every feature on: with one off, the row still fitted.
- The line "Set up this phone" doesn't show: `start` allows everything. `$V settings off` brings it, see [the guided setup](setup.md).
- Home counts steps, sleep and glucose from the emulator's own Health Connect, which is empty: "0 steps" and no glucose are right, though the server has 120 and 110. It shows the server's only for a type it may not read. The rules are tested in `PhoneReadingsTest`.
