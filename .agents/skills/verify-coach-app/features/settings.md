# Settings screens

Forms the owner fills in, drawn by the app itself: weight, birth year and height, budget, meal times, sleep times, walking times, late glucose. Each saves to the server, but late glucose, which stays on the phone.

## Sub-features

- `weight-log`: a typed weight is stored, and today's budget follows.
- `weight-offline`: without the server the weight is kept on the phone, and sent later.
- `settings-open`: each form opens with what is stored, readable at both sizes.
- `settings-save`: a changed value is there on reopening.
- `settings-leave`: leaving a form (not weight) with something changed asks "Save your changes?"; without a change nothing is asked.

## How to get to it (user POV)

- Full Home: "Log weight", "Birth year, height and weight", "Budget settings", "Meal times", "Sleep times", "Walking times", "Late glucose".
- Simple Home: "More", then the same names.

## Driving it with app.py

Preconditions: baseline.

- **All forms.** `$V sweep weight profile budget meal-times sleep-times walk-times late-glucose`. `ok` at both sizes, then look at the pictures.
- **Log a weight.** `$V home`, `$V tap "Log weight"`, `$V fill "Weight, lb" 187`, `$V tap Save`. The screen says "Saved: 187.0 lb."
- **It was stored.** `$V home`, `$V tap "Log weight"`. It says "Last: 187.0 lb".
- **Without the server.** In the emulator's flight mode, log a weight: "It's saved on this phone and will be sent later." Reopened, "Last" is that weight. After flight mode it is on the server once, with the time it was typed.

- **Leaving with a change.** `$V home`, `$V tap "Budget settings"`, `$V fill "Deficit, kcal (0–1,000)" 400`, `$V back`: "Save your changes?". `$V tap "Don't save"` goes Home, and reopened the form has the old value. With 4000 in place of 400, "Save" goes back to the form, which says what the deficit must be.

## Gotchas

- "Save" is greyed out until the form is valid, and a tap on it then does nothing. `look` doesn't show that; the picture does.
- Meal times has four "From" and four "To" fields, so `fill` takes the first.
- On Meal times at large text, each meal's name has a line of its own above its times. Beside them, "Breakfast" broke into "Breakfa" and "st", and `sweep` said `ok`: only the picture showed it.
