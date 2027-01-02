# Home

What the owner sees on opening the app. Full Home shows today's numbers and a button for everything. Simple Home shows a greeting, today so far and two rows, with the rest under More.

## Sub-features

- `home-full`: every button of the features that are on is there and readable.
- `home-simple`: the greeting, today so far, "Who can see my data" and "More".
- `home-charts`: glucose, steps, heart rate, sleep and weight on Full Home, each opening large; on Simple Home the lines for steps and sleep open theirs.
- `home-more`: everything Simple Home leaves out.
- `home-widgets`: the next medicine and "Log a meal" on the phone's own home screen.
- `home-offline`: the same without the server: the budget, today's meals and to-dos, and no error.

## How to get to it (user POV)

- Open Coach.
- Switch between them on Full Home with "Simple or Full Home", or in More with "Home".

## Driving it with app.py

Preconditions: baseline.

- **Full Home.** `$V sweep home`. `ok` at both sizes. In the pictures no word is broken, and buttons that don't fit are on a new line.
- **Simple Home.** `$V mode simple`, then `$V shot simple-home --expect "More,Who can see my data"`.
- **Charts.** `$V sweep chart-glucose chart-steps chart-heart chart-sleep chart-weight`, and again after `$V dark on`. Then on glucose `$V tap "24 h"` and `$V tap "Earlier"`: the title and hours change, and "Later" works. On steps and heart rate `$V tap Week`: one day is grey, with a question mark. Yesterday's heart rate and steps are grey from 12 to 1 pm and from 10 pm until midnight. The line isn't drawn across it, and the marker on yesterday's steps starts at about 10 pm.
- **More.** `$V tap More`, then `$V shot simple-more --expect "My lab reports,My blood pressure,Something isn't working"`.
- **Back to Full.** `$V mode full`. `$V look` lists "Today".
- **Without the server.** `$V home`, then the emulator's flight mode, then `$V home`: the same calories as before, no "…" and nothing about a connection. "Log a meal", a row under "Eaten before": back on Home its calories count, and "Today's meals" has it. After flight mode it is there once.
- **A meal changed without the server.** In flight mode, "Today's meals", a meal: a new total and `$V tap Save` show at once in the list and in what's left. `$V tap "Estimate again"` after a note says "Thank you for the note.", and the meal keeps its calories and shows "You said". After flight mode the server has them.
- **The medicine widget.** Needs a medicine on the list ([web pages](web-pages.md)). `$V widget medicine`, and once the medicine is due `$V widget medicine --expect "Taken"`. Then `$V tap Taken`, `VERIFY_DEVICE=large $V home` so that the other emulator hears of it, and `$V widget medicine --expect "Undo"`: no "Taken" is left. Android reuses the views, so what one state shows can stay behind in the next.
- **The meal widget.** `$V widget meal --expect "Log a meal"`, then with `--small`, and both again after `$V dark on`. `$V tap "Log a meal"` on it opens the camera.

## Gotchas

- `mode` changes the database directly. When the change is about switching Home, use the "Simple or Full Home" page instead.
- The broken "My lab reports" (December 2026) needed every feature on: with one off, the row still fitted.
- The line "Set up this phone" doesn't show: `start` allows everything. `$V settings off` brings it, see [the guided setup](setup.md).
- Home reads steps, sleep and glucose from the emulator's own Health Connect, which `start` fills with two made-up weeks (`android/coach/src/demo/`): a glucose about 3 hours old is right, though the server has a newer one. It shows the server's only for a type it may not read. The rules are tested in `PhoneReadingsTest` and `ChartsTest`.
- Just after midnight there are no steps yet: "No reading" is right then.
