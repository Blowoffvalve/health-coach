# The app updates itself, outside Google Play

Decided 2026-12-21 (#53, #101), changed 2026-12-30 (#132). #111 may reverse it.

Updates must reach owners' phones without anyone's help. The app is a signed APK that fetches and installs new versions from the coach's own server. Google Play limits alarm-style reminders to alarm and calling apps, and requires a review for Health Connect.

The first install comes from the repo's GitHub Releases (added 2026-12-29, #103), or from a link the admin sends (changed 2026-12-30, #132). Both give the very file the server gives as an update, so there is one build for everyone. It names no server, and it connects over HTTPS only.

The link is for an owner who is helped on a call: a page on the server gives the app and then opens it with the server's address filled in, so that only the pairing code has to be typed. Until then the server's own copy could be downloaded only by a phone that was paired, or moving. Now anyone who holds a link can, for 48 hours and as often as they like, because chat apps open links for a preview and a download can stop half way. The app is public anyway, so that gives nothing away. The link gives nothing else, and never the pairing code: whoever got it first could pair their own phone. The pairing screen always shows the address, because any web page can open the app with one. Someone who installs from GitHub types it.

The app is built and signed on the admin's computer.

Turned down: a separate build for the coach server, with its address filled in, because two builds of a version could differ and only one would be tried; and building in GitHub Actions, which would need the signing key there.

## Consequences

- Google Play Protect may ask about a new build, and the update waits until someone answers. That is why #111 looks at Play's internal testing track again.
- The signing key was Android's debug key until 2026-12-31. Google Play refuses that, so the old key vouches for a new one (#111). A phone that has taken the new key can't go back.
- Every installed copy depends on one signing key. Losing it means installing and pairing every phone again.
