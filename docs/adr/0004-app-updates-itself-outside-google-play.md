# The app updates itself, outside Google Play

Decided 2026-12-21 (#53, #101). #111 may reverse it.

Updates must reach owners' phones without anyone's help. The app is a signed APK that fetches and installs new versions from the coach's own server. Google Play limits alarm-style reminders to alarm and calling apps, and requires a review for Health Connect.

## Consequences

- Google Play Protect may ask about a new build, and the update waits until someone answers. That is why #111 looks at Play's internal testing track again.
- Every installed copy depends on one signing key. Losing it means installing and pairing every phone again.
