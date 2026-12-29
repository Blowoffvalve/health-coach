# The app keeps its own connection to the server, without Firebase

Decided 2026-12-08 (#1, #8).

The owner's prompts reach the phone over a connection the app keeps open to the coach's server, from a foreground service. Firebase would pass every message through Google, and ntfy would be a second app to install. The price is a permanent low-priority notification and some battery.
