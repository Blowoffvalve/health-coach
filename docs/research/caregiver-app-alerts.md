# How an alert can reach a caregiver's locked phone

Research for #313, part of the map #311. Checked 2026-12-31 against Apple's and Google's documentation and the code at `66f6c33`. Nothing was built and no push message was sent.

## Short answer

- **iPhone: Apple's push service (APNs) is the only documented way found that fits.** The server needs a signing key from Apple, each phone's device token, and HTTP/2, which Python's standard library can't speak. The `h2` package with the standard `ssl` module is the smallest dependable way.
- **The message can't be empty, but it can say nothing.** APNs refuses an empty payload. A fixed message that names words already in the app is enough. A small extension in the app can then fetch the real words straight from the coach's server.
- **Sound:** "Time Sensitive" breaks through Focus with an ordinary app capability, but not through the silent switch. Only "Critical" does both, and Apple must approve that for the app.
- **Android: the app's own connection can serve someone who is only a caregiver,** and sends Google nothing. It needs server work (the stream exists only for owners), the battery exemption and a permanent notification. Firebase is the route Google recommends and saves battery, but adds a Google service, a second key and Google's library in the app.
- **No push service tells the server that an alert was seen.** Apple and Google only say when an address is dead. To know more, the app has to report back.

## Comparison

| | iPhone: APNs | Android: own connection | Android: Firebase (FCM) |
|---|---|---|---|
| New outside service | Yes: Apple, for apps | None | Yes: Google Firebase |
| What passes through it | Device token, app id, a fixed message, time and urgency | Nothing | Installation id, app id, an empty or fixed message, time and urgency |
| Server sends with | HTTP/2, token signed with ES256 | The existing stream, extended | HTTP/1.1 is enough; token signed with RS256, exchanged for an access token |
| New secret on the server | Apple's `.p8` key | None | Google service account key |
| New package on the server | `h2` (brings `hpack`, `hyperframe`) | None | None |
| Phone asleep | Priority 10 is sent immediately, best effort | Works if exempt from battery optimisation | High priority wakes the phone |
| Phone off | Keeps one message per app, up to 30 days | Server replays what is unexpired | Keeps messages up to 28 days |
| On the phone | Nothing visible | Permanent low-priority notification, more battery | Nothing visible; needs Google Play services |
| Server learns the address is dead | 410 on a later send | Not for sure: it sees that there is no connection, but the phone may just be off | 404 `UNREGISTERED` on a later send |
| Server learns it was shown | Only if the app's extension reports it | Yes, the app already confirms | Only if the app reports it |

## iPhone

### What the server sends

- A POST to `api.push.apple.com`, path `/3/device/<token>`, with a bearer token, `apns-topic` (the app's bundle id), `apns-push-type: alert`, `apns-priority: 10`, and a JSON body of at most 4 KB ([Sending notification requests][apns-send]).
- The bearer token is a JWT signed with ES256. It holds Apple's 10-character key id and team id and the time. It must be renewed at least every 60 minutes, and no more than once every 20 ([Token-based connection][apns-token]). The server already signs ES256 JWTs for web push (`server/coach/push.py:59-66`), so this part needs no new package. The claims and the key differ.
- The key is a `.p8` file the admin creates in the developer account. Apple now has keys limited to one environment and to chosen apps ([same page][apns-token]), which limits the damage if it leaks.
- The app gets its device token from Apple at each start and sends it to the coach's server. Apple says not to cache it, because it changes, for example after restoring a backup ([Registering your app][apns-register]).
- `push_subscription` can't hold this as it is: its key is a web address, and it belongs to a browser session (`server/coach/schema.py:654-659`).

### HTTP/2

- **Apple requires it for apps:** "Use HTTP/2 and TLS 1.2 or later" ([Sending notification requests][apns-send]).
- **Web push is different:** there Apple accepts HTTP/1.1 and HTTP/2 ([Sending web push][apple-webpush]), which is why `push.py` works today.
- **Checked with a TLS handshake only, on 2026-12-31:** offered only `http/1.1`, `api.push.apple.com` chose no protocol; offered `h2`, it chose `h2`. `web.push.apple.com` and `fcm.googleapis.com` accepted either. A full HTTP/1.1 request wasn't tried.
- **Python:** `urllib.request` uses HTTP/1.1 ([Python docs][py-urllib]), and so does `http.client` ([Python docs][py-http]).

Ways to speak it:

| Way | Adds | For and against |
|---|---|---|
| `h2` over the standard `ssl` and `socket` | 3 packages: [`h2`][pypi-h2] 4.4.1, `hpack`, `hyperframe` | `h2` handles the protocol; we write the socket loop. Smallest dependable choice |
| [`httpx`][pypi-httpx] with `http2` | Those 3, plus `httpcore`, `h11`, `anyio`, `certifi`, `idna` | Least code, most packages |
| The `curl` program | A system package built with HTTP/2 | No Python package. The bearer token must go in through stdin, never the command line. Whether the server's image has `curl` wasn't checked |
| Our own HTTP/2 | Nothing | We would maintain header compression and flow control. Not worth it for a few alerts a day |

Apple asks senders to reuse a connection for as long as possible ([best practices][apns-send]). Whether it objects to one short connection per alert at this volume isn't documented.

### Can the message stay empty?

**No.** APNs answers an empty payload with 400 `PayloadEmpty` ([Responses][apns-responses]). A background message with only `content-available` shows nothing, and Apple doesn't guarantee its delivery ([Background updates][apns-background]), so it doesn't suit alerts.

**It can carry nothing about anyone.** `loc-key` names a sentence stored in the app ([Payload keys][apns-payload]):

```json
{"aps": {"alert": {"loc-key": "ALERT"}, "sound": "default", "mutable-content": 1, "interruption-level": "time-sensitive"}}
```

**The app can supply better words.** With `mutable-content: 1`, iOS hands the message to a *notification service extension* before showing it. The extension has up to 30 seconds to change the text. If it fails or runs out of time, the original text is shown ([didReceive][nse-receive], [Modifying content][nse]). So it can ask the coach's server what the alert is about, and without a connection the caregiver still sees "There's an alert for you". Three limits:

- It only runs if the app may show alerts ([Modifying content][nse]).
- After a restart, before the first unlock, it can't read a sign-in token kept in the recommended keychain class ([Keychain][keychain]), so the fixed words are shown.
- The fetched words would be on the lock screen, where others can read them.

If the urgency differs between kinds of alert, Apple can tell those kinds apart. The same level for all avoids that. Whether the extension may raise the level itself isn't documented.

### What Apple sees

From the request: the token, the app, the payload, the time, the expiry, the urgency, and the server's address. Apple tells developers to put no sensitive data in a payload, or to encrypt it ([Payload][apns-payload]). Apple can link a token to a person: "The Apple ID associated with a registered APNs token and associated records may be obtained with an order under 18 U.S.C. §2703(d) or a search warrant" ([Legal process guidelines][apple-legal], section AA). So even an empty alert shows that this Apple account uses the coach app, and when alerts come.

### How reliable

- Apple calls it "a best-effort service". It may delay, reorder, throttle or not deliver ([Sending notification requests][apns-send]).
- For a phone that is offline it keeps **one** message per app, usually the latest ([Metrics][apns-metrics]). With identical words that loses little, as long as the app fetches all open alerts when opened.
- `apns-expiration` sets how long it is kept. Web push uses 12 hours today (`push.py:16`).

### Sound, Focus and silent mode

| Level | Breaks through Focus and summaries | Sounds in silent mode | Needs |
|---|---|---|---|
| Active (default) | No | No | The caregiver's permission |
| Time Sensitive | Yes, unless they turned it off | No | The Time Sensitive capability |
| Critical | Yes | Yes | An entitlement Apple approves, and the caregiver's separate permission |

Sources: [Managing notifications][hig], [Time Sensitive][time-sensitive], [Critical][critical], [Critical Alerts entitlement][critical-entitlement].

- Time Sensitive is listed as an ordinary capability ([Supported capabilities][capabilities]). Apple wants it only for something happening now or within an hour ([Managing notifications][hig]). Most alerts fit that; "The phone is offline", sent after 24 hours, is arguable.
- Apple says Critical notifications are "extremely rare" and typically come from public agencies or "apps that help people manage their health or home" ([same page][hig]). Of today's alerts, only the very high blood pressure is clearly of that kind. The criteria sit behind a sign-in, so the chances are unknown.
- Calls (VoIP push) are no way around this: they must show a real call through CallKit ([PushKit][pushkit]).

## Android

### The app's own connection, for someone who is only a caregiver

**What works already**

- `ConnectionService` holds `GET /events` open, reconnects, replays what was missed and confirms what it showed (`ConnectionService.kt:135-206`). It starts again after a reboot (`:253-259`).
- Its foreground service type is `specialUse` (`AndroidManifest.xml:119-126`). Android's six-hour limit covers `dataSync` and `mediaProcessing`, not this one ([Timeouts][fgs-timeout]).
- Doze cuts off the network, but an app exempt from battery optimisation keeps it ([Doze][doze]). The app already asks for that (`PhoneReport.kt:117-123`).
- Someone who owns a circle and is also a caregiver already gets alerts this way (`alerts.py:358-362`, `server.py:646-650`).

**What is missing**

- `GET /events` is tied to the person's own circle (`server.py:455-466`), and the app listens only when paired and agreed (`Settings.kt:51-54`). A caregiver needs a stream of their own.
- Each open stream keeps a server thread that wakes every second (`server.py:1305-1310`, `:2704`). That is fine for a few families; its limit wasn't measured.
- Setup must ask a caregiver for notifications and the battery exemption. The 15-minute sync that restarts a killed service belongs to owners today, so caregivers need something similar.
- Alerts share the channel "Coach prompts", of default importance (`ConnectionService.kt:289-291`): a sound, but no banner. A banner needs a channel of high importance ([Channels][channels]). Getting through Do Not Disturb needs the user to grant policy access, or to allow the channel themselves ([setBypassDnd][bypass-dnd]).

**Drawbacks**

- A permanent notification, and a **Stop** button in Android's list of active apps that ends the whole app without telling it ([Stopping][fgs-stop]).
- Google recommends FCM over an own connection, because all apps share one ([Doze][doze]). It accepts the battery exemption for "apps that keep their users and their families safe" ([same page][doze]), but Google Play restricts asking for it, and reviews `specialUse` ([Service types][fgs-types]). That matters if caregivers get the app through Play (#111).
- Some phone makers stop background apps more aggressively. Google's pages don't cover it, so only tests on caregivers' own phones would show it.

### Firebase

- The server POSTs to `fcm.googleapis.com/v1/projects/<project>/messages:send` with a Google access token ([HTTP v1][fcm-send]). It gets that token by signing a JWT with RS256 and sending it to `oauth2.googleapis.com`, about once an hour ([Service accounts][google-oauth]). `cryptography` can sign it.
- High-priority messages wake a sleeping phone. They are downgraded if they often show nothing ([Priority][fcm-priority]).
- **The message can stay empty.** Google itself suggests empty data messages, with the app fetching the content from its own server ([Encryption][fcm-encryption]). FCM isn't end-to-end encrypted ([same page][fcm-encryption]).
- Google gets the Firebase installation id, the app's version and device details in a "user agent", and the message with its time. Analytics is optional ([Data disclosure][fcm-data]). Google keeps the installation id until we delete it, and then up to 180 days ([Privacy][fcm-privacy]).
- The phone needs Google Play services ([Android client][fcm-client]).
- **It is changing now.** Registration tokens are deprecated in favour of installation ids ([Migration][fcm-fids]). Android's documentation calls v1 messages deprecated in favour of v2 ([Doze][doze]), while Firebase still labels v2 a preview ([v2][fcm-v2]) and says it will support v1 payloads for years after v2 is final ([Troubleshooting][fcm-troubleshooting]).

## How the server learns that a phone no longer gets alerts

| Case | iPhone | Android, own connection | Android, Firebase |
|---|---|---|---|
| App removed | 410 `Unregistered` or `ExpiredToken` on a later send ([Responses][apns-responses]) | The connection stays away, as for a phone that is off | 404 `UNREGISTERED` on a later send ([Errors][fcm-errors]) |
| Notifications turned off | Not in the response: Apple drops the message and shows it only in rounded totals ([Metrics][apns-metrics]) | The app notices and doesn't confirm (`ConnectionService.kt:193-195`) | Not in the response; the app has to report it |
| Phone off or offline | Accepted and stored; nothing said | The connection is gone | Accepted; after a month offline, accepted and thrown away ([Lifespan][fcm-life]) |

- "Accepted" isn't "delivered", for Apple or Google. Today the server marks a web push as delivered as soon as the service takes it (`server.py:280-281`).
- On iPhone three signals together come close: 410; the app reporting its notification settings each time it opens; and the extension telling the coach's server that it ran. No report doesn't prove failure: the phone may be off.
- 410 comes only after a send, so a caregiver without alerts for months would be found out at the next real one. A regular test message would find it earlier, but would be visible: messages that show nothing aren't guaranteed.

## For "How do alerts reach caregivers in the apps?" (#319)

The decisions are the owner's. Each new outside service needs their explicit approval. The approval of 2026-12-22 covers "Google's and Apple's **web push** services" (`docs/agents/external-services.md`), not APNs for apps or Firebase.

**1. iPhone: approve APNs for the app?** There is no documented alternative for alerts to a locked iPhone, except keeping today's Home Screen web page.

| Option | What Apple receives |
|---|---|
| A. Fixed words | Device token, app id, team and key id, a payload that is the same for every alert, time, expiry, urgency, the server's address |
| B. Fixed words, and the app fetches the real ones | The same. The real words go from the coach's server to the phone |
| C. The real words in the message | All of A, plus who and what it is about. Against ADR 0008 |
| D. The real words, encrypted for the phone | All of A, plus unreadable text. Needs a key for each phone; B achieves the same without one |

**2. Android: which way?**

| Option | What Google receives |
|---|---|
| A. The app's own connection (ADR 0007) | Nothing |
| B. Firebase, empty message | Installation id, app version, device details, project and app id, time, urgency, the server's address |
| C. Own connection, Firebase only if it fails on someone's phone | Nothing for most; B for those, though the app would contain Google's library for everyone |

**3. Which alerts may make a sound when the phone is silenced?** On iPhone: Time Sensitive for all, for some, or none; and whether to ask Apple for Critical, perhaps only for a very high blood pressure. Different levels let Apple tell kinds of alert apart.

**4. What may the lock screen say?** The fixed words, or who and what. ADR 0008 is about outside services, not about who picks up the phone.

**5. A test alert** is possible in every option. One for owners exists (`server.py:652-655`).

**6. Who hears that a caregiver can't be reached?** The server can know some of it (above). Nobody is told today.

**7. App and browser both.** Today someone with both gets the alert twice: web push and the app's message are separate notifications (`alerts.py:358-362`, `store.py:411-416`).

**To change if APNs is chosen:** ADR 0008 says web push is sent "with no content at all"; for apps that becomes "a fixed message that says nothing about anyone". `external-services.md` needs a row, and `server/README.md` says `cryptography` is the only package, for one purpose.

## Not confirmed

- Apple's criteria for Critical Alerts, and how long approval takes: the form needs a sign-in.
- Whether `api.push.apple.com` refuses a full HTTP/1.1 request. Only the handshake was checked; Apple's text is clear.
- Whether Apple minds a short connection per alert, and how long it keeps logs of messages.
- Whether the iPhone extension may raise the urgency by itself, and whether it runs after the caregiver has swiped the app away.
- How well the Android connection survives on phones of different makers, and its battery use. It wasn't measured here.
- How many open streams the server can hold.
- Whether Google Play would accept `specialUse` and the battery exemption for a caregiver.
- The Firebase, Google sign-in and Play pages were read through a tool that summarises them, so check their exact wording before relying on a detail.

[apns-send]: https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns
[apns-token]: https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns
[apns-register]: https://developer.apple.com/documentation/usernotifications/registering-your-app-with-apns
[apns-payload]: https://developer.apple.com/documentation/usernotifications/generating-a-remote-notification
[apns-responses]: https://developer.apple.com/documentation/usernotifications/handling-notification-responses-from-apns
[apns-background]: https://developer.apple.com/documentation/usernotifications/pushing-background-updates-to-your-app
[apns-metrics]: https://developer.apple.com/documentation/usernotifications/viewing-the-status-of-push-notifications-using-metrics-and-apns
[apple-webpush]: https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers
[nse]: https://developer.apple.com/documentation/usernotifications/modifying-content-in-newly-delivered-notifications
[nse-receive]: https://developer.apple.com/documentation/usernotifications/unnotificationserviceextension/didreceive(_:withcontenthandler:)
[keychain]: https://developer.apple.com/documentation/security/ksecattraccessibleafterfirstunlock
[hig]: https://developer.apple.com/design/human-interface-guidelines/managing-notifications
[time-sensitive]: https://developer.apple.com/documentation/usernotifications/unnotificationinterruptionlevel/timesensitive
[critical]: https://developer.apple.com/documentation/usernotifications/unnotificationinterruptionlevel/critical
[critical-entitlement]: https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.usernotifications.critical-alerts
[capabilities]: https://developer.apple.com/help/account/reference/supported-capabilities-ios/
[pushkit]: https://developer.apple.com/documentation/pushkit/responding-to-voip-notifications-from-pushkit
[apple-legal]: https://www.apple.com/legal/privacy/law-enforcement-guidelines-us.pdf
[py-urllib]: https://docs.python.org/3.13/library/urllib.request.html
[py-http]: https://docs.python.org/3.13/library/http.client.html
[pypi-h2]: https://pypi.org/project/h2/
[pypi-httpx]: https://pypi.org/project/httpx/
[doze]: https://developer.android.com/training/monitoring-device-state/doze-standby
[fgs-timeout]: https://developer.android.com/develop/background-work/services/fgs/timeout
[fgs-types]: https://developer.android.com/develop/background-work/services/fgs/service-types
[fgs-stop]: https://developer.android.com/develop/background-work/services/fgs/handle-user-stopping
[channels]: https://developer.android.com/develop/ui/views/notifications/channels
[bypass-dnd]: https://developer.android.com/reference/android/app/NotificationChannel#setBypassDnd(boolean)
[fcm-send]: https://firebase.google.com/docs/cloud-messaging/send/v1-api
[fcm-v2]: https://firebase.google.com/docs/cloud-messaging/send/v2-api
[fcm-priority]: https://firebase.google.com/docs/cloud-messaging/android/message-priority
[fcm-encryption]: https://firebase.google.com/docs/cloud-messaging/encryption
[fcm-data]: https://firebase.google.com/docs/android/play-data-disclosure
[fcm-privacy]: https://firebase.google.com/support/privacy
[fcm-client]: https://firebase.google.com/docs/cloud-messaging/android/client
[fcm-fids]: https://firebase.google.com/docs/cloud-messaging/migrate/tokens-to-fids
[fcm-troubleshooting]: https://firebase.google.com/docs/cloud-messaging/troubleshooting
[fcm-errors]: https://firebase.google.com/docs/cloud-messaging/error-codes
[fcm-life]: https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan
[google-oauth]: https://developers.google.com/identity/protocols/oauth2/service-account
