# The Android app's messages come through Firebase

Decided 2026-12-08 as the opposite (#1, #8), changed 2027-01-01 (#319). Not built yet.

Messages to the Android app go through Firebase, Google's push service: alerts about the people someone cares for, and an owner's own prompts. The message is empty, and the app fetches the words from the coach's server (ADR 0008). Medicine reminders still run on the phone itself, so they also come without a connection.

Until then the app keeps a connection open to the coach's server, from a foreground service. That was chosen because Firebase tells Google which phones have the app and when each message comes. The price was a permanent notification, more battery, and the risk that some makes of phone stop the app. Caregivers would have had to accept all of that too, on phones nobody here can test.

Turned down: Firebase for alerts about other people only, with the connection kept for an owner's own prompts.

## Consequences

- Google learns when an owner gets a prompt, not what it says. The privacy notice has to say so before this is released.
- The foreground service can't simply go. It also notices the first unlock of the day, and shows that the phone is in touch; "not up yet" depends on both. It stays until those have another way.
- A phone without Google's services gets no messages in the app.
- The iPhone app uses Apple's service directly, not through Firebase, so Google learns nothing about it.
