# Pairing

A new phone joins its owner's circle with an 8-digit code from the person setting it up.

## Sub-features

- `pair-code`: a right code opens Home.
- `pair-wrong`: a wrong one says so, and the phone stays unpaired.

## How to get to it (user POV)

- Open Coach on a phone that isn't paired.

## Driving it with app.py

Preconditions: baseline.

- **A new install.** `$V unpair`. It prints this run's server and a code. `$V look` shows "Connect this phone".
- **The server, first.** `$V fill Server <the printed server>`.
- **A wrong code.** `$V fill "Pairing code" 00000000`, `$V tap Pair`. A line starting "Couldn't pair" appears.
- **The right one.** `$V fill "Pairing code" <the printed code>`, `$V tap Pair`. Home opens; `$V doctor` says which server it is paired with.

## Gotchas

- **The Server field starts with the real public server's address,** from `android/local.properties`. Fill it in before the code, and stop if `fill` fails.
- The made-up owner has already agreed to the privacy questions, so those screens don't show.
- A code works once, for 10 minutes. `unpair` makes a new one.
