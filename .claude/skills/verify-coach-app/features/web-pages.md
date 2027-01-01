# Web pages in the app

Pages the server draws and the app shows inside itself: medicines, reminders, blood pressure, lab reports, features, sharing and preferences. Caregivers see similar ones in a browser.

## Sub-features

- `pages-open`: each opens from Home, signed in, and "‹ Back" returns.
- `pages-size`: they follow the phone's text size.

## How to get to it (user POV)

- Full Home: "My medicines", "My reminders", "My blood pressure", "My lab reports", "Features", "Who can see my data", "Simple or Full Home", "Text or voice, and quiet hours".
- Simple Home: "More", then the same names ("Home" for the last but one).

## Driving it with app.py

Preconditions: baseline.

- **Open them.** `$V sweep medicines reminders blood-pressure lab-reports features`. `ok` at both sizes, then look at the pictures.
- **Deeper pages.** `$V home`, `$V tap "My blood pressure"`, `$V tap "Type in a reading"`, then `$V shot bp-type`.
- **Saying a reading.** From "My blood pressure", `$V tap "Say a reading"`, `$V shot say`, `$V tap "I've said it"`, then `$V shot heard --expect "135/82"`. The words come from the file `said` in the run's folder (`run` in `reports/verify/app/.run.json`), "One thirty-five over eighty-two." without it: write "one thirty" there to see what isn't clear. The emulator hears only silence, so the real recording needs a phone.
- **The medicine alarm's screen.** On "My reminders", "When the phone makes a sound", pick "Straight away" and "5 minutes" and save. On "My medicines", "Type one in", add one due in a minute or two. About 5 minutes after it is due, open the notification, then `$V shot medicine-alarm --expect "Taken"`. Times are in the emulator's time zone.
- **Back.** `$V back` until `$V look` shows Home.

## Gotchas

- These come from `server/`, so a change to them needs `stop` and `start`, not `install`.
- The words on a page can be read a moment after it is drawn; `app.py` waits for them, and calls a page it can't read `WRONG`.
- Lists are empty in the baseline. Add an entry through the page before judging a list's layout.
- "Add from a photo" and "Add a lab report" need a picture, which the emulator doesn't have.
