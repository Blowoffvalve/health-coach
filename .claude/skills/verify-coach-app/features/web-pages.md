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
- **Back.** `$V back` until `$V look` shows Home.

## Gotchas

- These come from `server/`, so a change to them needs `stop` and `start`, not `install`.
- Lists are empty in the baseline. Add an entry through the page before judging a list's layout.
- "Add from a photo" and "Add a lab report" need a picture, which the emulator doesn't have.
