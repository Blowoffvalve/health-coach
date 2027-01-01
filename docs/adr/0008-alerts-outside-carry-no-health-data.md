# Alerts to caregivers carry no health data

Decided 2026-12-21 and 2026-12-22 (#51, #57, #59), extended to the apps 2027-01-01 (#319).

Anything that reaches a caregiver through someone else's service says only that there is something to see. Readings, conditions and medicine names stay on the coach's pages. Web push and Firebase messages are sent with no content at all. Apple's service for apps refuses an empty message, so it gets one fixed sentence, the same for every alert. The app then fetches the real words from the coach's own server. Apple and Google still learn which phone has the app, when an alert comes, and, from Apple's urgency level, whether it may come through Focus. WhatsApp messages (#59, not built) will hold the alert and a link: its rules restrict health information and AI chatbots, and a banned number would cut off every caregiver at once. A request for a sign-in link tells the admin that someone is asking, with no name and no link, because anyone who knows an ntfy topic can read it.

## Consequences

- The browser can't tell one kind of alert from another, so all of them get the same words.
- In the apps a notification says who and what, also the medicine's name or the reading. The rule is about other companies, not about who picks up the phone: a phone set to hide notifications while locked shows only "There's an alert for you", and so does one that can't reach the coach's server.
- Neither service says whether an alert was shown. The apps report it to the coach's server.

Turned down: the real words encrypted for each phone, which needs a key per phone and gains nothing over fetching them.
