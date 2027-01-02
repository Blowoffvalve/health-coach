# Pairing

A new phone joins its owner's circle with an 8-digit code from the person setting it up.

## Sub-features

- `pair-code`: a right code opens the guided setup, and Home after it.
- `pair-wrong`: a wrong one says so, and the phone stays unpaired.

## How to get to it (user POV)

- Open Coach on a phone that isn't paired.

## Driving it with app.py

Preconditions: baseline.

- **A new install.** `$V unpair`. It prints this run's server and a code. `$V look` shows "Type the code you were given".
- **The server, first.** `$V fill "Server address" <the printed server>`.
- **A wrong code.** `$V fill "8-digit code" 00000000`, `$V tap Next`. A line starting "Couldn't pair" appears.
- **The right one.** `$V fill "8-digit code" <the printed code>`, `$V tap Next`. The [guided setup](setup.md) opens. Go through it to "Go to Home"; `$V doctor` says which server it is paired with.

## Gotchas

- **The server's address starts empty** on a new install, and Next can't be tapped without it. Never type the real public server's.
- **Without `https://` in front** it is added. `http://` works for `localhost` only, and in debug builds only: any other is refused with a line saying so.
- The made-up owner has already agreed to the privacy questions, so those screens don't show.
- A code works once, for 10 minutes. `unpair` makes a new one.
