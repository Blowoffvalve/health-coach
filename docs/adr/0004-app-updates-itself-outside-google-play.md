# The app updates itself, outside Google Play

Decided 2026-12-21 (#53, #101). #111 may reverse it.

Updates must reach owners' phones without anyone's help. The app is a signed APK that fetches and installs new versions from the coach's own server. Google Play limits alarm-style reminders to alarm and calling apps, and requires a review for Health Connect.

The first install comes from the repo's GitHub Releases (added 2026-12-29, #103): the server's own copy can be downloaded only by a phone that is paired, or moving. It is the very file the server gives as an update. So there is one build for everyone. It names no server, which the person types when pairing, and it connects over HTTPS only. It is built and signed on the admin's computer.

Turned down: a separate build for the coach server, with its address filled in, because two builds of a version could differ and only one would be tried; and building in GitHub Actions, which would need the signing key there.

## Consequences

- Google Play Protect may ask about a new build, and the update waits until someone answers. That is why #111 looks at Play's internal testing track again.
- Every installed copy depends on one signing key. Losing it means installing and pairing every phone again.
