# Coach server

Python 3.13 stdlib + SQLite, and `cryptography` for one thing (signing caregivers' alerts, `coach/push.py`), in Docker. It runs in two places from the same code: on a NAS, listening only on the NAS's Tailscale address, and on a public server in Germany behind HTTPS (see The public server). Both deploy `main` by themselves.

**From a change to a phone running it:** `task` (go-task) lists the usual steps, such as `task test`, `task install` and `task release PR=106` (wait for CI, merge, wait for the deploy, publish the app). It chains the commands below; see `Taskfile.yml`.

## Deploy on the NAS

Everything runs from the Mac with `server/nas.sh`; it logs in over SSH as `NAS` and uses `sudo`, so expect a password prompt or two. First copy `nas.env.example` to `nas.env` (untracked) and fill in your NAS login and addresses:

```sh
cp server/nas.env.example server/nas.env   # NAS=<user>@<your-nas>, TS_IP=<tailscale-ip>, LAN_IP=<lan-ip>
```

Variables exported in the shell override the file.

```sh
server/nas.sh deploy   # run tests, copy to /srv/appdata/coach, write .env with the Tailscale IP once, docker compose up -d --build
server/nas.sh check    # 401 over Tailscale, "refused" on the LAN address, docker enabled at boot, restart policy unless-stopped
server/nas.sh pair     # one-time code for the phone (works once, for 10 minutes)
server/nas.sh admin-link  # a sign-in link for the admin page (works once, for 48 hours)
server/nas.sh reset-authenticator  # lost authenticator: signs the admin out everywhere, prints a link to set up a new one
server/nas.sh set-sign-in-ntfy  # also use the deploys' ntfy topic when someone asks for a sign-in link
server/nas.sh publish-app  # test, build and sign the Android app, and publish it for phones to install (see App updates)
server/nas.sh notify-test  # a test notification to the phone, to check delivery end to end
server/nas.sh set-key  # store the OpenRouter API key in the NAS's .env (typed hidden), then restart
server/nas.sh set-github-token  # store the GitHub token bug reports are filed with (typed hidden), then restart
server/nas.sh copy-db ~/.config/coach/coach.db  # a copy of the running database on the Mac (health data: keep it out of git)
server/nas.sh logs
```

Re-run `deploy` after changing the server; `.env` and the database (`/srv/appdata/coach/data/coach.db`) stay; the server upgrades an older database when it starts (see Database).

**Deploys from GitHub.** Once `server/nas.sh install-deploy` has run (once, with sudo), the NAS deploys by itself: merging to `main` is the deploy. CI (`.github/workflows/ci.yml`) runs the server tests on every push and PR; it holds no secrets and can't reach the NAS. On the NAS, `coach-deploy.timer` runs `server/deploy/coach-deploy` every 5 minutes. When `main` has a new commit whose `server-tests` check from GitHub Actions passed, it downloads that commit and copies `server/` in, as `deploy` does. It writes `REVISION`, rebuilds, and waits up to 60 s for the server to answer 401. If it doesn't, the code that was running is put back, with the database as it was if the new code had upgraded it, and the commit is marked failed; it is tried again an hour later, three times at most. A failed CI run is never deployed. `GET /status` names the running `revision`: a commit, `local:<commit>[+dirty]` after a `deploy` from the Mac, or `unknown`. State and the last outcome are in `/srv/appdata/coach-deploy/` (`status`), logs in `journalctl -u coach-deploy`. Changes to `server/deploy/` reach the NAS only by running `install-deploy` again, so a merged PR can't change how deploys work. With ntfy set up (`server/nas.sh set-ntfy`: the topic URL and an optional access token, typed hidden, kept mode 600 in `/srv/appdata/coach-deploy/ntfy`, then a test message), every deploy sends a phone message: "Coach deployed <commit>" with the commit's first line, or, at high priority, "Coach deploy failed" when a commit didn't come up, or "Coach not deployed" when its CI failed. Waiting for CI sends nothing. A tap opens the commit on GitHub. Messages carry the commit and the outcome only, never health data, and a message that can't be sent never stops a deploy. Tests: `tests/test_deploy.py` runs the script against a fake GitHub, a fake docker and a fake ntfy.

Meal photos are estimated by a vision model through OpenRouter, so the server needs an OpenRouter API key. It lives only in the server's `.env` (mode 600); `deploy` prints `.env` with it masked. The morning summary is written by the same model from that morning's numbers (sleep, glucose metrics, calories, steps; no photos or meal names). Without a key the server still runs, `POST /meals` answers 503 and the summary uses its template. Requests set `provider.zdr = true` and `provider.data_collection = "deny"`, so OpenRouter routes them only to zero-data-retention endpoints. If the chosen model has none, the call fails rather than falling back. The model defaults to `anthropic/claude-haiku-5.5`. A model must have zero-data-retention endpoints (list: `https://openrouter.ai/api/v1/endpoints/zdr`), or every estimate fails with "No endpoints found matching your data policy". To change it, add `OPENROUTER_MODEL=<vendor/model>` to `.env` and re-run `deploy`.

If Docker starts before Tailscale after a reboot, the log shows "not up yet, retrying in 5 s" until the address appears.

## The public server

A small Hetzner Cloud server in Germany. [Caddy](https://caddyserver.com) answers on ports 80 and 443, gets and renews the certificate by itself, sends plain HTTP to HTTPS, and passes requests to the coach server, which listens on `127.0.0.1` only. Every request still needs an app token or a web session. `server/cloud.sh` runs every command `server/nas.sh` has, on this server.

**Setting it up,** once, after #52 is on `main` (`install-deploy` installs `main`'s scripts):

1. In the [Hetzner Cloud console](https://console.hetzner.com): a server in Falkenstein or Nuremberg, Ubuntu 24.04 or 26.04, the smallest shared x86 type, your SSH key, and **Backups on** (daily, the last 7 kept; the privacy notice says backup copies are gone after about 7 days).
2. At the domain's DNS: an A record (and an AAAA record for IPv6) from the name you'll use to the server's address. The certificate needs it, so wait until `dig +short <domain>` answers.
3. `cp server/cloud.env.example server/cloud.env` and set `DOMAIN` (untracked: keep the name out of the public repo).
4. `server/cloud.sh setup`: the `coach` account, Docker, a firewall for all but SSH and web traffic, SSH keys only, and system updates by themselves (restarting at 03:30 UTC when one needs it).
5. `server/cloud.sh deploy`, then `server/cloud.sh check`: 401 over HTTPS, 308 over plain HTTP, no answer on port 8765.
6. `set-key`, `set-github-token`, `install-deploy`, `set-ntfy` and `set-sign-in-ntfy`, each with `server/cloud.sh`. From then on a merge to `main` deploys here too.
7. `server/cloud.sh admin-link` for the admin page, and `server/cloud.sh pair` or the admin page for a phone.

**Its `.env`** is written by the first `deploy`: `COACH_HOST=127.0.0.1`, `COACH_URL=https://<domain>`, `COACH_PLACE=germany` (what the privacy notice says), `HOSTING_USD`, and `COMPOSE_FILE`, which adds `compose.public.yaml` (Caddy). The deploy timer checks `https://<domain>/today`, so a commit that breaks HTTPS is undone like one that breaks the server; Caddy's settings (`caddy/`) are built into its image for that.

**Who is asking.** The limits on guessing count the address Caddy puts in `X-Forwarded-For`, believed only from this machine, and count an IPv6 /64 as one caller. Caddy logs no requests, because a sign-in link's address is its secret.

**Importing the admin's circle from the NAS (#118).** `coach/import_circle.py` copies the one circle in a NAS database into the circle the admin already has here, under this server's ids. Both servers must run the same schema version.

- **Imported:** every table with the circle's data, its settings, and the owner's time zone, name, choice of Home, quiet hours and text or voice (the last two unless they are set here already). Deleted meals stay deleted, and message keys are kept, so no prompt goes out twice.
- **Not imported:** phones, tokens, browsers, links and the authenticator. A new table fails `tests/test_import_circle.py` until someone decides.
- **Consent:** the history is imported, but every yes ends, so the app asks again when the phone pairs. Until then the server sends nothing and answers 428.
- **Refused, with nothing changed:** another schema version; more than one circle, or any caregiver, on the NAS; coach turned off on either; or health data already in the admin's circle here. Feature choices, meal, walk and sleep times and the budget chosen here are replaced.
- It is one transaction, after a copy to `coach.db.at-import`, which the server deletes after 7 days. That name keeps `coach-deploy` from putting it back after a failed deploy. Output is counts and table names only.

Rehearse on copies first; the second script writes to neither file. From the repo root:

```sh
server/nas.sh copy-db ~/.config/coach/nas.db
server/cloud.sh copy-db ~/.config/coach/cloud.db
python3 server/tests/rehearse_import.py ~/.config/coach/{nas,cloud}.db
```

Then switch. Publish the app on the public server (`server/cloud.sh publish-app`), sync the phone, and wait until no meal is left to send, so nothing arrives on the NAS after the copy:

```sh
server/nas.sh stop       # deploys first, then the server; copy-db still works
server/nas.sh copy-db ~/.config/coach/nas.db
server/cloud.sh import-circle ~/.config/coach/nas.db --dry-run
server/cloud.sh import-circle ~/.config/coach/nas.db
server/cloud.sh pair     # then answer the consent questions on the phone
```

To go back while the NAS's data is there: `server/nas.sh start`, and pair the phone with it. Delete the copies on the Mac afterwards.

## Running costs

The ceiling is $50 a month for hosting and AI together (`coach/spending.py`). Every hour the server asks OpenRouter what its key has cost this month (UTC). At 80% the admin is told, once a month: a to-do in their app, a message to the sign-in ntfy topic, and a line on the admin page until the month ends. Nothing is switched off. For a hard stop, set a monthly credit limit on the key at OpenRouter.

- `HOSTING_USD` in `.env` is what the server itself costs a month, $8 on the public server. Change it if the price does. The NAS counts none by itself: while both run, add `HOSTING_USD=8` to its `.env` too, or its to-do comes $8 late.
- While the NAS and the public server both run, give them the same OpenRouter key, so each counts all of the AI cost.
- A new paid service (#55, #61) must be added to `Coach.check_spending`.

## Bug reports

Only the admin's own reports go to GitHub, which is public. Anyone else's wait on the admin page under "Problem reports" until marked as done; nothing sends them further.

The app's "What isn't working?" screen sends what the user typed to `POST /bugs`, and the server files the admin's as an issue on `Blowoffvalve/health-coach` (labels `bug` and `needs-triage`), titled by its first line. The issue body is the user's words plus one line: app version, Android version, phone model and the time (UTC). Nothing else is attached: no logs, readings or server details, because the repo is public. The app warns above the text box that anyone can read it, to the admin only (`public` in `GET /bugs`), and sends nothing until it knows which it is.

The report is stored on the NAS (`bug_report`) before it goes to GitHub, so one GitHub refuses (no token, bad token, network down) is kept and tried again every 15 minutes, until it is filed. The token is a fine-grained personal access token with only **Issues: read and write** on that one repo; it lives only in the server's `.env` as `GITHUB_TOKEN` (`server/nas.sh set-github-token`; `deploy` prints it masked). `GITHUB_REPO=<owner>/<repo>` in `.env` files them elsewhere. GitHub's refusals are logged with their reason, never the token.

## Pair the phone

On the public server: make a code (`server/cloud.sh pair`, or the admin page), enter the server as `https://<domain>` in the Coach app, and type the code. Set `coach.server=https://<domain>` in the untracked `android/local.properties` before building to have the address filled in. A phone still paired with the NAS then needs `coach.cleartextHosts=<tailscale-ip>` there too, or Android blocks its plain HTTP.

On the NAS:

1. Turn on Tailscale on the phone.
2. `server/nas.sh pair`.
3. In the Coach app, enter the server as `http://<tailscale-ip>:8765` (the NAS's Tailscale IP) and type the code. To prefill it and allow plain HTTP to that address, set `coach.server=http://<tailscale-ip>:8765` in the untracked `android/local.properties` before building.

A person has one phone: pairing another unpairs the first, whose requests then get 401 and whose open stream ends. After 5 wrong codes in 10 minutes from one address (or 100 from all), `/pair` answers 429 to that address (or to all), even for a right code, until the oldest is 10 minutes old (`coach/limits.py`).

**Moving to a new phone** needs no code from the admin while the old phone works (`coach/moving.py`). The old phone, under "Move to a new phone", shows a QR code of `/move/<code>`. The new phone's camera opens that page, which has the published app to install and a `coach://move` link that opens it. The app shows a two-digit number; the old phone shows three to pick from. The right pick pairs the new phone and unpairs the old one; a wrong pick cancels. The code can be scanned once, for 30 minutes, and the number then lasts 30 minutes. Moves under way are in memory, so a restart ends them: start again. The admin (in their own app) and the primary caregivers (on `/`) are told. The page can't tell whether the app is installed: that would take Android's verified links, which Google checks.

**Read-only token.** `server/nas.sh pair-readonly` prints a code that pairs a token which can only read: every `GET` route works, anything else answers 403 (`this token can only read`), and so does `GET /events`, because the stream marks messages delivered and would take them from the phone. It is for looking at the data from the Mac (Claude keeps it in `~/.config/coach/token`, mode 600) without being able to change it. It works only for an admin, and only in their own circle, even if they are a caregiver in others. Pairing a phone leaves it alone. Like every token it doesn't expire; unpair it on the admin page, in your own circle. Exchange the code the same way: `POST /pair` with `{"code": "..."}`.

## App updates

`server/nas.sh publish-app` publishes the app from this checkout: it runs the app's tests, builds a release APK, signs it and uploads it with its version and SHA-256. Each paired phone fetches and installs it by itself at its next 15-minute sync, or once the app has been left if it is on screen. Deploy the server first. Check out the commit you mean to publish; the command prints it, with `+dirty` for uncommitted changes in `android/`.

- **Back up the signing key.** It is `~/.android/debug.keystore` on the Mac, the key every installed copy of the app is signed with. Keep a copy somewhere safe, and never in git; the first build published puts a to-do for it on the admin's Home. Android refuses an update signed with another key, so without it every phone must uninstall the app, install it again and pair again. If the file is missing, the build makes a new key without a word: `publish-app` then refuses, as the key differs from the published build's. Only the very first build has nothing to compare with. The command prints the key's fingerprint; it should match `adb shell dumpsys package coach.app | grep signatures`.
- **Version.** `versionCode` is the minutes since 2026 began, taken at each build, so it always rises, whichever branch the build is from. A branch from before this still builds version 1, which Android refuses over a newer one: merge `main` into it first. There is no going back on phones: to undo a bad release, publish a new build of the old code.
- **Where it is kept.** `/srv/appdata/coach/data/app/`, which deploys leave alone: the published build, the one before it (a phone may be fetching it) and `latest.json`. The server refuses a version that isn't higher, another signing key, or a damaged upload, and what was published stays (`coach/app_release.py`).
- **On the phone.** "Install unknown apps" must be allowed for Coach; Home shows a button until it is. If Android wants the update confirmed, one "Update ready" notification opens its prompt. If an update is still unfinished after 3 minutes, an "Update waiting" notification and Sync status say to answer Play Protect. A version is tried at most once a day. Sync status shows the installed version and how the last update went. The rules are in `AppUpdater.kt`, Android's side in `AppUpdates.kt`.
- **Google Play Protect** may put up "App scan recommended" over whatever is on screen for a build it hasn't seen. "Scan app" sends the APK to Google (it holds the server's address, no health data); "Install without scanning", under "More details", doesn't. The app can't answer for the user.

## Web pages: signing in, a circle's pages and the admin page

`coach/web.py` serves them beside the API, at the server's own address: HTML made on the server, plain forms, and one script for sharing a link and counting ticks.

| Page | What |
|---|---|
| `/in/<secret>` | A sign-in link. Opening it changes nothing, so a chat app's preview doesn't use it up; its "Sign in" button does. Works once, within 48 hours |
| `/` | The circles the person may see, by their own name for each owner |
| `/people/<id>` | One circle: its features, which Home its owner sees, and what was changed. Readings come with #57 |
| `/people/<id>/features` | For the owner and primary caregivers: which modules are on, one tap to switch. Asks first about a glucose sensor that has started sending |
| `/people/<id>/setup` | Likewise: conditions, then `/setup/measurements`, then `/setup/features`, which ticks what they suggest |
| `/people/<id>/home` | Likewise: Simple or Full Home, the app's first screen |
| `/people/<id>/reminders`, `/reminders/times` | For the owner and primary caregivers: how medicine reminders reach the owner. See Medicines below |
| `/people/<id>/preferences` | For the owner, their own: text or voice, and quiet hours. If they are also a caregiver, everything on `/preferences` |
| `/people/<id>/changes` | For everyone in the circle: who changed which setting, and when |
| `/people/<id>/who` | For the owner: who can see the data, `/who/add` to invite someone, and each person's page with "Stop sharing" |
| `/people/<id>/medicines` | For everyone in the circle: the medicines, how long each lasts, and the last 7 days. The owner and primary caregivers also add one (`/photo` or `/add`), check it (`/<n>/check`), count and buy (`/<n>/count`, `/<n>/bought`), pause it, mark it "don't skip" or take it off the list. See Medicines below |
| `/people/<id>/lab-reports` | For everyone in the circle: lab reports, as pictures. The owner and primary caregivers also add one (`/add`), add a page (`/<n>/pages`) or remove one (`/<n>/remove`). See Lab reports below |
| `/people/<id>/copy` | For the owner and primary caregivers: save a copy, as a page to print or as spreadsheet files. See Turning off coach, and saving a copy below |
| `/people/<id>/missed` | For caregivers: the open alert about missed doses, who is checking, and "I'll check on X" |
| `/preferences` | For a caregiver, the same for every circle: text or voice, quiet hours (on their own clock, which the page reads from the browser), which owners' alerts may wake them, and how often they get a digest. See Preferences below |
| `/get-alerts` | For a caregiver: turns on alerts in this browser. See Alerts below |
| `/people/<id>/leave` | For a caregiver: end their own access. Their circle page says who else is in it, and takes their own name for the owner |
| `/join/<secret>` | An owner's invitation. Opening it changes nothing; "Join" does. Works once, within 48 hours |
| `/move/<code>` | For an owner's new phone: get the app (`/move/<code>/coach.apk`), or open it. Works while the move is under way (see Pair the phone) |
| `/privacy` | The privacy notice, for anyone: the same text as in the app |
| `/ask` | "Ask for a new link". Someone the server knows (signed in, or holding a link from the last 2 days) just asks; anyone else types a name, which the admin sees as typed, unchecked |
| `/admin` | For the admin, after a code: requests for links, problem reports, circles, people, their signed-in browsers and links, pairing codes, phones, modules ("Features" on the page), Simple or Full Home. Never health data |

- **Sessions** last 30 days from the last visit, one per browser: a cookie scripts can't read, sent over HTTPS only once `COACH_URL` is `https://`. Only its hash is stored. Ending someone's last access also ends their unused links; a browser still signed in shows only that it ended, and OK there signs them out everywhere.
- **The admin page** also asks for a code from an authenticator app (`coach/totp.py`), good for 12 hours. The first sign-in shows the key to add to the app. Each code works once.
- **First time:** `server/nas.sh admin-link`, open the link, add the key. **Lost authenticator:** `server/nas.sh reset-authenticator`, which also ends every session and link the admin had.
- **When someone asks,** ntfy sends "Someone is asking to sign in" to the topic deploys use (`SIGN_IN_NTFY_URL`, copied from theirs by `server/nas.sh set-sign-in-ntfy`; run it again if that topic changes): no name, no link, not even the admin page's. Asking again while waiting sends nothing more.
- **Limits,** each counted apart: in 10 minutes 5 wrong links and 5 requests per address, 5 wrong codes per admin, and 100 of each in all. Wrong links never block a right one. At most 20 typed names wait at once; people the server knows always can.
- **Links** start with `COACH_URL` (in `.env`), by default `http://<COACH_HOST>:<COACH_PORT>`. The Share button needs HTTPS, so on the NAS there is only Copy.
- **In the owner's app:** Features opens `/people/mine/features`, the choice of Home `/people/mine/home`, and "Text or voice, and quiet hours" `/people/mine/preferences`, inside the app (`FeaturesScreen.kt`), signed in by the phone's own token in the cookie `coach_phone`. It works while the phone is paired, never opens the admin page, and a link to `/` closes the screen. A read-only token doesn't work.
- **Before the owner agrees** a circle's pages say so and take nothing. A caregiver can still leave.
- **Deleted within a minute of ending:** codes, links and sessions. Requests go after 30 days.

### Preferences

They belong to a person (`person`, `Store.preferences`), so someone in several circles sets them once, in the app or in a browser. Only they can change them, and the record of settings changes leaves them out.

- **Text or voice** (`delivery`) is null until they save the page. Until then an owner has voice and anyone else text, also when a caregiver later gets a circle of their own. Nothing speaks yet (#55).
- **Quiet hours** go by the clock where the person is (`Preferences.is_quiet`): an owner's phone keeps their zone up to date; for anyone without a paired phone, the browser sends it when they save. Across a clock change they start and end at the same times on the clock. They hold alerts to caregivers; the owner's own reminders don't follow them yet (#55).

### Adding, removing and leaving

`coach/access.py` does all three, and tells everyone it concerns, each in their own words for the people in it.

- **The owner invites someone:** a name, whether they can change things (No is picked), then the phone's share sheet with the link. The app opens it for a `coach://share` link on that page; in a browser there is Copy. Whoever joins is signed in but sees nothing: the owner's Home asks, and shows the name typed by whoever used the link, in case it reached the wrong person. Someone signed in already joins with their account; anyone else becomes a new one. Someone the circle knew before keeps its name for them, and the owner reads that they stopped sharing with them.
- **The admin adds someone:** they see the circle at once, and the owner's Home says so, with "Stop sharing with X". Someone the owner removed or turned down (`membership.ended_by`) waits for the owner's Allow instead.
- **Ending access** works from the next request on: every page and route asks `Store.roles` each time.
- **Who is told:** caregivers by a line on `/` until they tap OK (`POST /read`; a `notification` row of kind `access`), never sent to a phone; the owner by a to-do, so it is also a notification. An admin with their own circle gets a to-do too, and `/admin` lists the last 2 weeks and any circle with caregivers but no primary one. Not whoever did it, whose page says so.
- **Who ended it** is only on `/admin/circles/<id>/ended`. `GET /reminders` leaves the to-dos about access out for anyone but the owner: one missing would give it away.

## Medicines

The rules are in `coach/medicines.py` (no database), one circle's medicines in `coach/medication.py`, the pages in `coach/medicine_pages.py`. All of it needs the module `medication`. The coach only reminds of what was entered: it never suggests a dose, a time or a change.

- **Adding one.** The model copies what is on a photo of a prescription or pack: name, strength, how many, and times only if printed. Whatever it can't read stays blank, and its words for how to take it are shown beside the lines. The photo isn't kept, and needs the owner's yes to `ai_photos`; without it only typing is offered. **Nothing starts until a person has ticked every line,** and the ticks count only for the values they were shown. After that it doesn't change: a new dose or time is a new medicine.
- **Doses** are planned from each medicine's times and weekdays, on the owner's clock. One local time is one dose, so a flight doesn't ask twice. Not possible yet: every other day, or only when needed.
- **Reminders** are given by the owner's phone itself (#133), at any hour and outside the daily cap, so they also come without a connection. Each gets harder to ignore until it is answered (`medicines.Ladder`): the home screen when it is due, a silent notification after 10 minutes, one with a sound after 20, and after 30 an alarm that rings and speaks, again 10 and 30 minutes later. The phone gets the schedule, the steps and the sentences from `POST /medicines/sync`, works out the doses on its own clock, and hands back its answers and how far each reminder got (`dose.step`). A comment `: doses` on the open stream tells it to ask again.
- **An app from before that** has never synced (`phone.doses_synced_at`) and is still sent plain reminders of kind `medicine`, with their `dose`, when it is due and 10 and 30 minutes later.
- A dose can be answered from 4 h before it is due. One nobody could be asked about within the hour isn't asked about late, and isn't counted as missed; nor is one whose time a flight east jumped over. Pausing or removing a medicine ends what it was still asking.
- **Settings:** `/people/<id>/reminders` has how far reminders go and whether the home and lock screens name the medicine, and `/reminders/times` the minutes. Text only in the owner's preferences means that nothing speaks.
- **Quiet hours:** a dose due in the owner's quiet hours makes a sound only if someone accepted that (`medicine.quiet_sound`), when checking the medicine or later on its page. Without, it stops at the silent notification.
- **What is spoken:** the model writes a few sentences per medicine and part of the day ahead of time, from the name, how many and the part of the day, with the owner's yes to `ai_photos`. `medicines.usable` lets one through only with the exact name and amount and otherwise nothing but `SAYABLE` words. Without a usable one, `fixed_sentence`. The phone adds the owner's name.
- **Missed:** no "taken" 10 minutes after the alarm last spoke, 30 after the sound if that was the last step, or 60 after it was due if it is only shown (each can be changed), or someone said it wasn't taken. The server decides (`dose.missed_at`), once the phone has synced after that time: until then it may hold an answer. A phone that isn't in touch for 2 hours isn't waited for any longer, and the alert says so. Screens say "not answered".
- **What is left** goes down by one dose for every dose due, taken or not, from the last count. Buying adds, counting replaces, pausing stops it. The owner (a to-do) and every caregiver (a line on `/`) hear 7 days before the first dose there isn't enough for (1 to 60, per medicine), at 3 days and at 1. The first asks for a recount.
- **Digests:** every day, every 3 days or every week from 8:00 on the caregiver's clock, a line on `/` says how many doses were taken and which weren't. Neither digests nor refill notices are pushed: only alerts are approved for the push services.

## Alerts

`coach/alerts.py`: something caregivers should check on now. For now, missed doses: 2 in a row of one medicine, 3 of any within 7 days, or 1 of a medicine marked "don't skip". A dose counts towards one alert only.

- **One alert is open at a time per circle;** more missed doses join it, and tell again whoever was told unless someone is checking. The primary caregivers are told first, or everyone if there are none; an hour later, if nobody is checking, everyone.
- **"I'll check"** goes to one person, however many tap at once, and everyone sees who. It pauses the alert for an hour. "They took it" marks the doses taken and "They didn't take it" leaves them missed; both end the alert, and those who were told read how it went. "I can't after all", or an hour without an answer, opens it to everyone again. The owner answering the reminders ends it too. No page says who was told and didn't act.
- **Quiet hours** hold a message until they end, unless the caregiver ticked "wake me" for that owner. It is dropped if someone is checking by then.
- **Sending:** each message is a `notification` of kind `alert`. `Coach.send_pushes` sends it, every 5 s, to every browser where its reader turned alerts on, and tries again until each push service has taken it or 12 hours have passed. The service keeps it 12 hours for a phone that is off. A caregiver who has a circle of their own also gets it in their app.
- **Web push** goes only to Google's and Apple's services (`push.SERVICES`), so not to Firefox. **The message is empty:** the browser's own copy of `/push.js` has the words, "There's an alert for you". It needs HTTPS, so on the NAS alerts only show on the page. The signing key is `push-key.pem` beside the database, made at the first start; **losing it silences every browser until each turns alerts on again,** so it moves with the database.
- **On an iPhone** alerts only work for a page on the Home Screen, which has none of Safari's cookies. `/get-alerts` therefore puts a sign-in link in the page's manifest: opening Coach from the Home Screen signs in once with it.

## Lab reports

`coach/labs.py`: one or more pictures and the day of the test, nothing else (#60). The pages are in `coach/lab_pages.py`.

- **Pictures only.** No model reads them, so there are no values, trends or ranges: nothing measures yet whether a value is copied right (#81), and a wrong one would look like a result.
- **In the database,** not beside it, so they are copied and moved with everything else: at most 100 reports of 20 pages, 3 MB a page. Removing a report deletes its pictures at once, though backup copies last about 7 days more; the row stays, with who removed it, so its id can't come to mean another report.
- **JPEG, PNG or WebP only,** told by the bytes. A PDF has to be a screenshot or a photo.
- **A photo is stored as it is sent,** with whatever the phone wrote in it, such as where it was taken. The page's script (`web.SCRIPT`) makes it smaller first, which drops that; it only fails to in a browser without scripts, or with a picture that browser can't open.
- **Who may** add, remove or see one is in `LAB_ROUTES`: `Labs` doesn't check.
- They aren't a module: there is nothing to remind of or work out.

## Consent and the privacy notice

`coach/consent.py` holds what an owner is asked and the notice; the app shows both as the server sends them (`GET /consent`).

- **Nothing is stored before the owner agrees.** Until then every route about their circle answers 428, for caregivers too, except `/consent` and `/setup`, the scheduler skips them, and the app sends nothing. What there is by then: the circle's names, who is in it, and the paired phone.
- **Three questions,** each a kind of use: `cloud_and_circle` (required), `ai_photos` (photos and messages) and `ai_speech`. Each answer is a row in `consent` with the date, the version of the text and who was present. A later change adds a row, or ends the yes it takes back; the app doesn't ask who is present then.
- **A "no" is checked before every call.** `CircleCoach.model_if_agreed` is the only way to the model. Without the yes, `POST /meals` with a photo or words alone, and `/estimate`, answer 403; the morning summary uses its template; the phone speaks fixed sentences about medicines; and a meal is logged by typing its calories. Nothing uses speech yet. Medicines are typed in rather than photographed. GitHub gets only the admin's own bug reports, ntfy nothing about anyone, and the push services an empty message.
- **Changing words:** give the question a new `version` and add its fingerprint in `tests/test_consent.py`. Nobody is asked again. **A new kind of use** is a new `Question`: everyone who has agreed is asked once, on its own screen, and it is off until they say yes.
- **Changing a company, or where the server is:** edit `_NOTICE` or `PLACES`; `COACH_PLACE` in `.env` picks the place, as the NAS and the public server run the same code. It must be true when it is deployed. Nobody is asked again.
- **A new service** makes `test_every_module_that_calls_out_is_known` fail until it is added there: check the owner's choice before its calls, and test the "no".

## Turning off coach, and saving a copy

`coach/turning_off.py`: only the owner can do it, from their app; the admin has no button for it.

- **Off** is a row in `time_off` without an end, and the required consent withdrawn. So everything that waits for consent stops, and answers 428: uploads, rules, reminders and alerts. Caregivers have no role in the circle meanwhile (`Store.roles`). The owner can still turn it back on, save a copy, and hear about alerts in circles they are a caregiver in.
- **Who is told:** each caregiver on their page, with a push message in the words of an alert (it has no content, so it can't say more). A caregiver with a circle of their own, and the admin, also by a to-do in their app.
- **3 days before the deletion** the owner's phone gets one message (kind `deletion`).
- **Turned back on,** everything is as it was. Medicines start from then: doses in between are on no list. Records that reach into the time off are refused, unless the owner says to add them (`/days-off`); the phone then sends its history again. Medicines counted before are marked until counted again (`/medicines/recount`).
- **After 30 days** (`store.OFF_KEPT`) the scheduler deletes the circle (`Store.delete_circle`) and rebuilds the file: every row, what others were told about it, and the owner's account, unless they are an admin or have a place in another circle. If another circle's history mentions them, an account without a name stays for it. The admin page keeps the day, not whose it was. The provider's backups go about 7 days later.
- **A new table** with a `circle_id` is deleted with the rest by itself. `tests/test_export.py` fails until it is in the files or in `export.LEFT_OUT`.

`coach/export.py` makes the copy, for the owner and primary caregivers. The page to print has the last 3 months; the zip has everything from the start, with the pictures of lab reports. In neither: messages, the record of changes, and who the caregivers are. When a caregiver saves one, the owner gets a to-do that says so.

## API

All routes except `/pair` and `/phone/move/scan` (and the web pages above) need `Authorization: Bearer <app token>`; without a valid one the server answers 401, and a read-only token answers 403 to anything but `GET` (and to `GET /events`).

**Which circle, and who may.** A path alone is about the caller's own circle. `/circles/<id>` before it (`GET /circles/2/today`) names another they have a role in. `ROUTES` in `coach/server.py` says who may use each route, and `tests/test_roles.py` checks every role against every one:

| Role in the circle | Can |
|---|---|
| Owner | everything |
| Primary caregiver | view, answer alerts, and `PUT /profile` and `/settings/...`. A `zone` they send is ignored: it says where the owner is |
| Caregiver, once the owner allowed them (`membership.allowed_at`) | answer alerts, and view: every `GET` but `/notifications`, `/bugs`, `/consent` and `/phone/move`, which are the owner's own |
| Admin | `GET /setup` only |

A role that isn't enough gets 403. Someone with no role, not allowed yet, or whose place has ended gets 404, the same as for a circle that doesn't exist. `/events` is only ever for a person's own circle.

| Route | Body / query | Answer |
|---|---|---|
| `POST /pair` | `{"code": "12345678"}` | `{"token": "..."}`, or 403 if the code is wrong, used or expired; 429 after too many wrong ones |
| `GET /consent` | | `{"agreed", "questions": [{"about", "version", "name", "required", "answer", "screens": [{"title", "text", "if_no", "lists_people"}]}], "people": [{"name", "can_change"}], "notice": [{"heading", "text", "points"}]}`. `answer` is null until asked; `people` are those who can see the circle now. The owner only |
| `POST /turn-off`, `POST /turn-on` | | `{"turned_off": {"deleted_on"} or null, "days_off": {"from", "minutes"} or null, "recount"}`, which `GET /consent` has too. `days_off`: until the owner has said whether to add that time. `recount`: medicines have a count from before. Twice is fine |
| `POST /days-off` | `{"add": true}` | as `/turn-off`. Whether to store what was measured while coach was off |
| `POST /consent` | `{"answers": [{"about", "agreed", "version"}], "present": "Amara", "people": [...]}`: the first time every question, with the required ones true, `present` 1–100 characters and `people` as `GET` answered them; later any of the choices, on their own | as `GET /consent`. 400 on anything else, 409 if a `version` isn't the current one (not checked when a yes is taken back) or `people` have changed since; on either nothing is stored. Sending the same answers again changes nothing |
| `POST /samples` | `{"zone": "America/Chicago", "samples": [...], "deleted": ["<record id>"]}` (sample fields below) | `{"stored": n, "deleted": n}` |
| `GET /today?zone=America/Chicago` | phone's current IANA zone; without it, the zone from the latest upload (UTC before any) | `{"date", "zone", "steps", "glucose": {"mg_dl", "time", "source"} or null, "budget": {"eaten", "target", "remaining", "basis", "burn"}}` (budget below) |
| `POST /bugs` | `{"id": "<uuid>" (optional), "text": "What went wrong...", "app": {"version", "android", "device"} (optional)}` | `{"bug": {"id", "title", "created", "issue": {"number", "url"} or null, "error"}}`: stored, then filed as a GitHub issue at once (see Bug reports). `issue` is null and `error` says why if GitHub refused or there is no token yet; the server keeps trying. With an `id`, a retry answers the stored report and files nothing more. 400 (nothing stored) unless the text has 1–4,000 characters, each `app` field is text of at most 80, and the id is 1–64 letters, digits or dashes |
| `GET /bugs` | | `{"bugs": [bug, ...], "public": true}`: the latest 10 reports, newest first, as `POST /bugs` answers them; `public`: whether the caller's become GitHub issues (only the admin's; anyone else's have `issue` and `error` null) |
| `PUT /profile` | `{"sex": "male" or "female", "birth_year", "height_cm", "weight_kg"}`; an older app sends `age` instead of `birth_year` (with both, the year counts) | the stored profile; 400 if a field is missing or out of range (18–110 years old). The server keeps the birth year. The current weight, exact or in whole pounds as an older app sends it back, changes nothing; any other is stored as a weight measured now |
| `GET /profile` | | `{"sex", "age", "height_cm", "weight_kg"}`, all null before onboarding. `age` is this year less the birth year; `weight_kg` the newest weight |
| `GET /activity?zone=America/Chicago` | zone as for `/today` | `{"date", "steps": {"today", "usual", "same_weekday"}, "sleep": {"minutes", "usual"}}`: today's steps so far and last night's sleep (minutes; null when none is recorded), each next to the owner's usual (see Usual below; null until there is one) |
| `GET /home` | | `{"home": "simple" or "full", "name"}`: which Home the owner's app shows, and what the reader calls the owner (null until someone has named them). It is changed on the web pages |
| `PUT /settings/budget` | any of `{"deficit", "floor", "activity_factor"}` | the stored settings, as `GET` answers them; fields left out keep their value. 400 (nothing changes) unless deficit is a whole 0–1,000, floor a whole 1,000–3,000 and the factor 1.0–2.0 |
| `GET /settings/budget` | | `{"deficit", "floor", "activity_factor", "burn_correction"}`, by default `500`, `1500`, `1.2`, `0`. `burn_correction` (kcal/day, in force today) is set by the weekly report's recalibration, not by the user |
| `PUT /settings/meal-windows` | `{"windows": [{"name": "lunch", "start": "12:00", "end": "14:00"}, ...], "zone": "America/Chicago"}`, times local to the phone; `zone` optional, and becomes the phone's zone (so prompts follow local time before the first sync) | the settings, as `GET` answers them; the windows replace any before, and `[]` turns meal prompts off, learned ones too. 400 (nothing changes) unless every window has a name of 1–30 characters and HH:MM times with start before end (no window crosses midnight), names differ (ignoring case), none overlap, and there are at most 8 |
| `GET /settings/meal-windows` | | `{"windows", "current", "history_days", "eaten_days"}`: `windows` the user's own, in time order (null before the user has set them; onboarding asks); `current` the ones prompts use now, each with `"ask"` (when its prompt goes: halfway for the user's own), `"learned": true` or `false`, and `"from_glucose"`: whether rises in glucose had a part in learning it (see Learned meal times below; null when `windows` is); `history_days` the days with meals logged in the last 4 weeks, `eaten_days` those with a meal logged or seen as a rise (what counts towards learning; the same as `history_days` with no meal windows) |
| `PUT /settings/walk-times` | `{"times": ["12:30", "18:00"], "zone": "America/Chicago"}`, HH:MM local to the phone; `zone` optional, as for meal windows | the stored times, as `GET` answers them; they replace any before, a time given twice counts once, and `[]` means no walk reminder. 400 (nothing changes) unless every time is HH:MM and there are at most 8 |
| `GET /settings/walk-times` | | `{"times": ["12:30", "18:00"]}`, in order; null before the user has chosen (Home asks) |
| `PUT /settings/sleep` | `{"bedtime": "23:00", "wake": "07:00", "wind_down_check": "Phone on charge in the kitchen", "zone": "America/Chicago"}`, local to the phone; bedtime may be later than wake (across midnight); `wind_down_check` optional (the wind-down reminder names it; null or blank clears it, and left out the stored one stays); `zone` optional, as for meal windows | the stored settings. 400 (nothing changes) unless both times are HH:MM and differ and the check is text of at most 120 characters |
| `GET /settings/sleep` | | `{"bedtime", "wake", "wind_down_check"}`, all null before the user has set them (onboarding asks) |
| `PUT /settings/modules` | any of `{"glucose", "meals", "weigh_in", "walk", "sleep", "medication"}`, each true or false | all six, as `GET` answers them; those left out stay as they are. 400 (nothing changes) for anything else |
| `GET /settings/modules` | | `{"glucose": true, "meals": true, "weigh_in": true, "walk": true, "sleep": true, "medication": true}` |
| `GET /settings/changes` | | `{"changes": [{"id", "time", "by", "by_you", "by_owner", "setting", "old", "new"}, ...]}`, the latest 100, newest first. `by`: the reader's or the circle's name for them; an admin who wasn't in the circle is "The person who set the app up". `old` and `new` hold only what changed, and are null for `conditions` and `profile` (it says only that they changed) |
| `POST /meals` | `{"id": "<uuid>" (optional), "photo": "<base64>", "mime": "image/jpeg", "marked": true (optional), "caption": "2 wraps of semo" or null, "zone": "America/Chicago", "time": "<ISO with offset>" (optional, default now)}`. The estimate comes from the photo (and caption); `marked` says the photo is a copy with the user's magenta marks on it, and then only the marked food is counted, unless the words say otherwise; a share of one container in the words ("a third", "shared by 4 of us") is applied to its calories and named in the item; or, with no photo, from the caption alone (a few words when the plate is gone); or, with `"same_as": "<meal id>"` instead, from that earlier meal: its items, total, caption, notes and `not_eaten` are copied, with no model call ("same again"); or, with `"total_kcal"` (0–5,000) and a caption, no photo, those are its calories, with no model call | `{"meal": {"id", "time", "caption", "items": [{"name", "kcal"}], "total_kcal", "notes": ["<what the user said was wrong>"], "not_eaten": [{"name", "kcal"}]}, "budget": {...}}`, and a newly estimated meal carries `estimate_ms`, the model's time; 400 if there is neither a photo nor a caption, the photo is not base64 or not JPEG/PNG/WebP, `marked` isn't true or false, `same_as` isn't a string, or the id isn't 1–64 letters, digits or dashes; 403 if it needs an estimate and the owner said no to AI; 404 if `same_as` names no live meal; 409 if the meal with that id was deleted; 502 if the model fails; 503 if the server has no OpenRouter key. On any error nothing is stored. With an `id` the upload is idempotent (see below) |
| `POST /meals/<id>/estimate` | `{"note": "it's efo riro, not egusi", "photo": "<base64>" (optional), "mime": "image/jpeg", "marked": true (optional, as for `POST /meals`), "items": [{"name", "kcal"}] (optional), "zone"}`: what the estimate got wrong, 1–500 characters. The phone sends the photo again, as the server keeps none; `items` are edits not saved yet, to start from instead of the stored ones | the meal estimated again, `{"meal", "budget"}` as `POST /meals` answers it. The model gets the photo, the caption, the last estimate, the `not_eaten` items (told to leave them out) and every note so far (the latest 10 are kept), and is told to take the user's word over the photo. The answer replaces the items and the total, one set by hand too, and the note joins the meal's `notes`. Can be repeated. 400 on a bad field, 404 if there is no such meal (or it was deleted meanwhile), 502/503 as `POST /meals`; on any of these nothing changes |
| `GET /meals/recent` | | `{"meals": [meal, ...]}`: the latest 6 distinct meals of the last 30 days, newest first, what "same again" offers. Meals with the same dishes (item names, ignoring case and order) count as one, shown as the newest |
| `GET /meals?zone=America/Chicago&date=2026-12-08` | zone as for `/today`; `date` optional, default today | that day's meals, oldest first, with that day's budget: `{"date", "meals": [meal, ...], "budget": {...}}`; 400 if `date` isn't YYYY-MM-DD or is later than today |
| `PUT /meals/<id>` | any of `{"items": [{"name", "kcal"}], "not_eaten": [{"name", "kcal"}], "total_kcal", "time": "<ISO with offset>", "zone"}` | `{"meal", "budget"}`; fields left out stay as they are. New `items` recount the total unless `total_kcal` is given too, and a `total_kcal` on its own keeps the items. `not_eaten` ("Didn't eat" in the app) replaces the list of items taken off because the user didn't eat them: they count for nothing, and later estimates leave them out. Without it, an item added back to `items` leaves that list, as does one a later estimate brings back; an estimate can only do that when its note names the dish. `time` must fall between the start of yesterday (in `zone`) and now (2 minutes' grace for a phone clock running fast). 400 on a bad field (nothing changes), 404 if there is no such meal |
| `DELETE /meals/<id>?zone=America/Chicago` | | `{"deleted": "<id>", "budget": {...}}`; 404 if there is no such meal |
| `POST /weights` | `{"id": "<uuid>" (optional), "weight_kg": 88.4, "zone": "America/Chicago", "time": "<ISO with offset>" (optional, default now)}` | `{"weight": {"id", "weight_kg", "time"}, "budget": {...}}`, `time` local to where it was measured. The newest weight by measured time is the current one, which the budget's fallback burn uses. 400 (nothing stored) unless the weight is 35–300 kg, the time is ISO with an offset and not in the future (2 minutes' grace), and the id is 1–64 letters, digits or dashes. With an `id`, a retry answers the stored entry and adds nothing |
| `GET /weights?days=30` | `days` optional, 1–366, default 30 | `{"weights": [weight, ...]}`, measured in the last `days`, oldest first |
| `POST /phone/unlocks` | `{"time": "<ISO with offset>", "zone": "Europe/London" (optional)}`; the zone becomes the owner's, as an unlock after a flight can come before any upload | `{"unlocked": "<UTC time>" or null}`: today's first unlock of the phone after the set wake time (`/settings/sleep`), a sign of being up when the Fitbit charged overnight and the phone stayed put. The app reports only that one. The server keeps only that one, replaced each day, and ignores any other an older app sends (before the wake time, later, or another day's). Runs the engine. 400 unless the time is ISO with an offset, within the last two days and not in the future |
| `POST /phone/move` | `{}` | `{"code", "expires"}`: a code for the owner's phone to show their new one. Ends the move before it |
| `GET /phone/move` | | `{"numbers": [82, 47, 15] or null, "expires"}`: what the old phone picks from, null until the code is scanned; `expires` null with no move under way |
| `POST /phone/move/pick` | `{"number": 47}` | `{"result"}`: `"moved"` (the caller's token has stopped working), `"wrong"` (cancelled), `"expired"`, or `"not scanned"` |
| `POST /phone/move/scan` | `{"code", "token"}`, without an app token: `token` is the new phone's own, 32 random bytes as base64url | `{"number"}`: the one to show, the same each time it asks, null once it was picked and `token` works. 410 if the move has ended, 409 if another phone scanned the code, 429 after too many wrong ones |
| `GET /rises?zone=America/Chicago` | zone as for `/today` | `{"rises": [{"start", "baseline_mg_dl", "peak_mg_dl"}]}`: the rises in glucose still waiting for an answer (see Missed meal below), newest first, `start` local to `zone` |
| `POST /rises/declined` | `{"start": "<ISO with offset>"}` | `{"declined": "<UTC time>"}`: "I didn't eat" for the rise that started then. It, and a rise seen starting within 45 min of it (the same rise, with more readings), are no longer listed or asked about. Saying it twice is fine. 400 unless `start` is ISO with an offset and not in the future |
| `GET /reminders?zone=America/Chicago` | zone as for `/today` | `{"reminders": [{"id", "title", "body", "due"}]}`: what the user has to do, due now and not yet done, oldest first, `due` local to `zone`. The app shows them on Home (see Reminders below). One about who sees the data also has `caregiver: {"id", "name"}`, and only the owner gets it |
| `POST /reminders/<id>/done` | | `{"done": "<id>"}`: it leaves Home for good. Saying it twice is fine; 404 if there is no such reminder |
| `GET /medicines` | | `{"medicines": [{"id", "name", "how_many", "when", "paused", "lasts"}], "doses": [dose, ...], "next": [dose, ...]}`. `doses`: due in the last 12 h and not answered, or answered "taken" within the hour (for Undo); `next`: the next due, several if at one time. A dose is `{"id", "name", "strength", "how_many", "answer": "taken" or null, "can_answer", "due"}`, `due` on the owner's clock. Empty with the module off |
| `POST /medicines/sync` | `{"zone", "answers": [{"dose", "taken", "at", "step": 1-4 or null}], "reached": [{"dose", "step"}]}` | What the phone reminds from: `{"name", "show_name", "after", "medicines": [{"id", "name", "strength", "how_many", "weekdays", "times": [{"time", "steps": [[step, minutes after], ...], "missed_after", "say": [...]}]}], "doses": [{"id", "due", "answer", "answered_at", "asked"}]}`. `doses`: those due up to `after` in the last 12 h, or answered early; the phone works out the later ones. An answer about a dose that isn't there is let go. Twice is fine |
| `POST /doses/<id>/taken`, `POST /doses/<id>/undo` | | as `GET /medicines`; 404 if there is no such dose, or it isn't due within 4 h. Saying it twice is fine |
| `GET /alerts` | | `{"alerts": [alert, ...]}`: the open ones about anyone the caller is a caregiver for; not under `/circles/<id>`. An alert is `{"id", "circle", "who", "title", "doses": [text], "count", "checking": {"you", "name", "since"} or null, "silent"}`; `silent`: a sentence saying the owner's phone hasn't been in touch for a while, null if it has |
| `POST /alerts/<id>/answer` | `{"answer": "check", "taken", "not_taken" or "cant", "count"}` | `{"alert": alert or null}`, null once it has ended. Caregivers only, so under `/circles/<id>`. `count`: how many doses the caller was shown, with `taken` and `not_taken`. 404 if it has ended, 409 if someone else is checking or more doses joined since |
| `POST /caregivers/<id>/stop` | | `{"stopped": <id>}`: the owner stops sharing with that person (`id` from a reminder's `caregiver`), at once; 404 if they have no place in the circle |
| `GET /events` | header `Last-Event-ID: <id>` (optional) | the notification stream (server-sent events, below) |
| `POST /notifications/test` | `{}` | a test notification (`kind` `"test"`), sent down the stream; outside the daily cap |
| `POST /notifications/phone` | `{"key": "data_stall:...", "title": "...", "body": "..."}` | `{"post": true, "title", "body"}` if the phone may show its glucose stall alert: the text passed the tone check and the phone's day was under the cap; it shows the title and body answered, as the tone check wrote them. The place is then taken (kind `data_stall`, screen `lingo`, listed by `GET /notifications`, never streamed). Asking again for a key already given answers `true` with the stored text and counts once. `{"post": false}` at the cap or on failing text: the phone asks again later. 400 unless the key starts `data_stall:` (at most 120 characters) and title and body are 1–500 characters, and for a key ending `:back` (glucose flowing again takes no place: the phone takes the alert down itself) |
| `POST /notifications/delivered` | `{"id": n}` | `{"delivered": n}`: the phone has shown every message up to `n`; 400 unless `n` is a whole number |
| `GET /notifications?zone=America/Chicago&date=2026-12-08` | zone as for `/today`; `date` optional, default today | that day's notifications, oldest first: `{"date", "notifications": [{"id", "kind", "title", "body", "screen", "time", "expires", "delivered"}]}`; 400 if `date` isn't YYYY-MM-DD. The day is the phone's day when each was sent |
| `GET /setup` | | `{"last_upload", "phone_paired"}`: whether the circle works, for the admin. Times or null, and nothing about health |
| `GET /app` | | `{"latest": {"version_code", "version_name", "size", "sha256"}}`: the published build of the app, or `{"latest": null}`. For any paired phone, whatever its circles; not under `/circles/<id>` |
| `GET /app/apk` | | that build's APK; 404 with nothing published |
| `GET /status` | | `{"revision", "last_upload", "types": [{"type", "source", "newest", "count"}]}`: newest sample (its end, for sessions) per type and source app. `revision`: the commit running (see Deploys from GitHub) |
| `GET /samples?type=sleep&since=2026-12-01T00:00:00Z` | one type; `since` optional | `{"samples": [{"id", "type", "source", "start", "end", "start_offset", "end_offset", "value", "detail"}]}`, oldest first |

Every sample has `id` (Health Connect record id), `type`, `source` (the app that wrote it), `start`, `end`, `start_offset` and `end_offset`, plus its type's own field:

| `type` | `end` | Field | Stored `value` | `detail` |
|---|---|---|---|---|
| `steps` | required | `count` | count | |
| `heart_rate` | required | `series`: `[{"time", "bpm"}]`, at least one | mean bpm | the series |
| `resting_heart_rate` | null | `bpm` | bpm | |
| `hrv` | null | `rmssd_ms` | RMSSD ms | |
| `sleep` | required | `stages`: `[{"start", "end", "stage"}]` (may be empty) | session minutes | the stages |
| `exercise` | required | `exercise_type` (Health Connect code) | minutes | the type code |
| `calories_burned` | required | `kcal` (total, not active) | kcal | |
| `blood_glucose` | null | `mg_dl` | mg/dL | |

Samples are keyed by Health Connect record id (or source + type + start when there is none), so re-uploads, and records Fitbit rewrites later under the same id, replace instead of adding. Times are ISO 8601 with an offset; `start_offset`/`end_offset` are the record's own UTC offset in seconds, so a sample's local time survives travel. `deleted` removes records by Health Connect id, except one the same batch also stores: Fitbit rewrites a night by deleting it and writing it again under the same id, so it exists now (the app also sends only each record's latest change). A batch with any bad sample is refused whole (400). `tests/fixtures/upload.json` is the exact body the app sends, with one record of each type: the app's `UploadPayloadTest` and the server's `UploadContractTests` both check against it.

Today's steps are the busiest single source's total for the day, because Fitbit and the phone's own step counter both write steps to Health Connect and adding them would double-count. Today's glucose is the newest reading whenever it was taken: Lingo's arrive ~3 h late and are clipped at 200 mg/dL, so the app labels it with its age and shows 200 as "200 or higher".

**Budget.** The target is the day's burn − the deficit, never below the floor (settings above, stored in the database; 500 and 1,500 by default). `basis` says where `burn` came from:

- `"fitbit"`: Health Connect's total calories for the day, from the fresh source with the most (so two apps don't double-count), counting only the part of each record inside the day. That covers the day up to the source's newest record (or now, for a record still running); the rest of the day, to midnight, is added at the profile's rate (or, with no profile, at the source's own rate since its first record that day). Fitbit's total calories grow all day, so "burned so far − 500" alone would sit at the floor every morning. This way the target starts at the profile estimate and becomes Fitbit's real number as the day goes on.
- `"profile"`: Mifflin-St Jeor from the profile × the activity factor (1.2, sedentary, by default), when no source has burn for the day whose newest record ended within 3 h of now (or before the day's end, for a finished day). Fitbit's calories normally arrive within ~20 min.
- `null`, with `target` and `remaining` null: no profile and no fresh Fitbit burn.

`burn` includes the burn correction from the weekly recalibration (below), in force from the Monday its report went: a day's budget uses the latest correction set on or before that day, so past days keep the target they had. A correction never takes the target below 1,500, whatever the floor setting (unless the target was already lower without it).

Eaten is the sum of meals whose time falls on today in the request's zone, and remaining is target − eaten, which can go negative. A meal's `time` is local, with the offset it was eaten at. The photo itself is not stored, only the estimate (the app keeps a small thumbnail on the phone, so "same again" can show the plate, and the photo as sent for 3 days, so a correction can be estimated from it again). A meal moved to yesterday (`PUT /meals/<id>` with an earlier `time`) leaves today's budget and counts on the day it was eaten.

**Offline meals.** The app queues a meal photo on the phone before sending it, under an id it chose, and sends it again until the server answers. So `POST /meals` with an `id` already stored answers that meal as it is now (corrections included) without calling the model again. If that meal was deleted since, the answer is 409 and nothing comes back. For that reason a deleted meal keeps its id and when it was deleted, and nothing else: its food, words and calories are overwritten in the database file at once.

**Notifications.** The app holds `GET /events` open from a foreground service; no Firebase or other third party is involved. Each message is one event: `id:` the notification's id, `data:` JSON `{"kind", "title", "body", "screen", "time", "expires"}`, and `"dose"` for a medicine reminder; `expires` is the end of its lifetime (below), when the phone takes it down. `screen` is what a tap opens in the app: `home`, `camera`, `meals`, `weight` or `missed_meal`. On connecting, the server first replays what the phone hasn't had: with `Last-Event-ID` (the last id the phone showed), everything after it, which also marks everything up to it `delivered`; without the header, everything not yet marked. The app also confirms each message as it shows it (`POST /notifications/delivered`), so `delivered` is current while the stream stays up. Then it sends a `: ready` comment, then new messages as they are sent, and a `: keepalive` comment after 30 s of quiet, so the phone can tell a dead connection and reconnect. A message the phone hasn't had by the end of its lifetime is dropped, not delivered late: meal prompt 1 h, weigh-in 3 h, walk 30 min, missed meal 6 h, wind-down 1 h, reminder 24 h, summary 24 h, weekly report 24 h, medicine 30 min, alert 12 h, test 1 h.

**Taking notifications down.** The phone takes a message down once it stops being true, without asking the server: at its `expires`; a meal prompt when a meal eaten no more than 2 h before it was shown (or later) is logged on the phone; the weigh-in when a weight is logged. A newer message of the same kind replaces the one showing for meal prompt, weigh-in, walk, missed meal, wind-down, summary and weekly report; a dose's next reminder replaces the one before, and answering takes it down; to-dos and test messages each stay until they expire or are dismissed. The glucose stall alert comes down as soon as glucose flows again, night or day (see below).

**What a place under the cap pays for.** The cap limits interruptions, so a place is taken when a message is sent (or the phone's stall alert is given one) and is never given back: a message that later expires, is answered, is replaced by a newer one or is dismissed still counts for its day. Taking a message down is housekeeping and never takes a place, so it can't crowd out a prompt.

The coach engine (`coach/engine.py`) is a pure decision function: given the state (the phone's local time, what has been sent today) its rules propose notifications, and it returns the ones to send now. A scheduler runs it every minute, and every `POST /samples` runs it too (a failing rule is logged and doesn't fail the upload). It sends at most 10 a day (the phone's day, from the zone of its latest upload; test messages don't count). When more are proposed than fit, the higher priority wins: meal prompt > weigh-in > walk > missed meal > wind-down > reminder > summary > weekly report. Each proposal has a key, so a rule can propose the same prompt every minute and it still goes out once. The rules so far:

- **Meal prompt** ("Have you eaten?", opens the camera). For each of the meal windows (`/settings/meal-windows`: the user's own, or learned ones, below; in the phone's zone), once a day, from its ask time (halfway through the user's own windows) until it ends, unless a meal eaten inside the window today is logged (a meal logged late but timed inside the window counts; deleted ones don't). A meal is matched on the clock where it was eaten, so lunch in New York still counts as lunch after the phone moves to Chicago. So a 12:00–14:00 lunch window prompts at 13:00 if nothing is logged yet, and logging lunch at 12:30 means no prompt.

  **Learned meal times.** Once meals are logged, or seen as a rise in glucose, on at least 14 days within the last 4 weeks, prompts follow when the user actually eats. Each meal's time is read on the clock where it was eaten (its own offset), so a week in another zone doesn't shift lunch, and the windows apply in the phone's current zone. A habit is a stretch of the day where, on at least a third of the days with meals logged, a meal was eaten within 45 min (so the odd snack between two meals doesn't join them into one); its window is that stretch, starting about 45 min before the usual earliest time, so a meal eaten a little early still counts. It asks 15 min after the time by which the meal was eaten on three days in four, and may until at least 30 min after that; times are on a 5-min grid, within the day, and a window ends where the next learned one starts. A habit keeps the name of the user's window it overlaps most, or else of one within 90 min that no habit overlaps (lunch said 12:00–14:00 but eaten at 15:00 is still lunch, asked once), so a switch-over mid-day doesn't ask twice; one with neither is named for its time of day ("breakfast", "lunch", "snack", "dinner", "late meal"). A meal the user rarely logs isn't a habit and keeps the user's own window, unless a learned one overlaps it: prompts are for the meals that go unlogged. The user's own windows still apply whenever the last 4 weeks have fewer than 14 such days, and `[]` (no prompts) stays no prompts. Deleted meals don't count. `GET /settings/meal-windows` shows which windows are learned and when each asks; the app shows them in settings, above the user's own.

  **Meal times from glucose.** With the glucose module on, a rise (see Missed meal) counts as a time the user ate, unless a logged meal explains it (one meal, not two), it began during sleep, the user answered "I didn't eat", or it began from 30 min before a workout to 60 min after one. With rises among the times, a habit needs 40% of the days instead of a third: rises are less regular than logged meals, and one lunch would split into several windows, each with its prompt. A rise is read on the clock of the sleep, workout or meal nearest in time, because the phone stamps glucose with the zone it is in when it sends it, which after a flight isn't where it was taken; the reading's own offset counts only when there is nothing else. Glucose comes about 3 h late, so this learns a pattern; it can't say the user has just eaten.
- **Weigh-in** ("Weekly weigh-in", opens weight entry). Once a week: as soon as the user is awake after a night, and within 4 h of waking, unless a weight measured in the last 7 days (today and the 6 days before, phone's days) is logged, so a weight logged on a Monday means no prompt until the next Monday. Unanswered, it asks again each morning (at most once a day) until a weight is logged. Waking is the end of a sleep session at least 3 h long that ended today (a shorter one is a nap), or, because sessions land 35 min to 2 h late (or never, with the Fitbit on its charger overnight), the set wake time (`/settings/sleep`) once at least 100 steps since it, or the phone's first unlock since it (`POST /phone/unlocks`), show the user up. An unlock before the set wake time (checking the phone in the night) doesn't count. It is never proposed while asleep (it would be dropped for the day), but the first sign of being up after a session is enough (see Quiet while asleep), nor inside the set sleep window: up at 3 am between pieces of the night isn't the morning, and a user up before the set wake time is asked at it. The latest of these wakings counts. A session landing after the steps already sent it doesn't send another: one per day.

- **Walk** ("Time for a walk", opens home). At each time of day the user set (`/settings/walk-times`, on the phone's own clock), every day, whatever they have eaten: "12:30 is one of your walking times. Even 10 minutes helps." It goes at the first tick from that time, for at most 30 min after it (held back by the cap, or while the phone's new time zone isn't known yet), and is then gone for the day. Once per time and phone's day: flying west, where 12:00 comes a second time, doesn't remind twice. Of two times less than 30 min apart that are both due, only the later goes. No times, no reminder. It goes at the first sign the user is up (see Quiet while asleep). One due before the steps reach the server goes when they do, within its 30 min; one still unsent by then is skipped. Until the user has chosen, Home asks "When would you like to walk?", with "No reminder" as an answer.

- **Missed meal** ("Did you eat around 12:00?", opens the missed-meal screen). Lingo's glucose reaches the server ~3 h late, every 5 min, clipped to 55–200 mg/dL, so a meal nobody logged shows up hours later as a rise. A rise is a reading at least 30 mg/dL above the lowest reading in the hour before it; it started at the last reading within 5 mg/dL of that low (so sensor noise earlier in the hour doesn't move it back), which is the time the prompt names, in the phone's zone. A low under 70 is a compression low (read low, or clipped at 55): the rise out of it is measured from the highest reading in the hour before the low, so getting back to the usual level isn't a meal; a slow drift (dawn) never rises 30 within the hour; a gap in the readings has nothing to rise from; a 200 still counts. Only the source with the most readings is used. Readings that climb on from a rise belong to it until a new low after its peak. A rise is asked about if it started within the last 12 h, not inside a sleep session, with no meal logged from 90 min before its start to 30 min after (a meal shows on the sensor 10–15 min late and a rise starts 15–30 min in; deleted meals don't count), and the user hasn't said "I didn't eat" for it (`POST /rises/declined`). One prompt per rise: a rise seen again starting within 45 min of one already asked about (more readings, or rewritten ones) is the same rise, and when a batch of glucose shows several, only the newest is asked about; the screen lists them all (`GET /rises`). Not proposed while asleep: it waits for waking, so an evening snack is asked about in the morning. The app answers with a recent meal again (`same_as`, at the rise start), a photo, a few words, or "no".

- **Wind-down** ("Time to wind down", opens home). Once a night, from 30 min before the set bedtime (`/settings/sleep`) until bedtime: "Bed at 23:00. Your check: …" with the user's `wind_down_check`, or a general line without one. A bedtime after midnight (00:15) sends it the evening before (23:45), once. No sleep times, no wind-down.

- **Morning summary** ("Your morning summary", opens home). Once a day after waking, written by the model (through OpenRouter, zero-retention, like meal estimates) from these facts, local to the phone:
  - last night's sleep: the sleep sessions ending since 18:00 yesterday, pieces joined: minutes asleep, first start, last end;
  - overnight glucose: the readings (busiest source) from the night's start to its end (or, before the night lands, the set bedtime to waking): count, first and last time, mean, % in 70–140, CV and lowest, computed by `coach/glucose.py`. Lingo's are ~3 h late, so they run to about 3 h before the summary;
  - yesterday: calories eaten against the target (yesterday's budget), steps (busiest source), and the biggest rise after a logged meal (pre-meal baseline, peak, minutes back to baseline);
  - the clinician flags, below.

  Waking is as for the weigh-in. The summary goes at the first sign the user is up, once the night's sleep session has landed (one of 3 h or more has ended), for at most 2 h after the user was first seen up (the first step record or unlock after the set wake time), then goes without it. A late wake defers it, however late. The model is asked once per summary (a summary held back by the cap doesn't ask again), and isn't sent the flags: they follow its text, so they can't be dropped. A peak of 200 is marked `peak_clipped` (Lingo through Health Connect stops there) and the template says "or more". If there is no model, it fails, its text is over 600 characters or it fails the tone check, a template says the same numbers, flags included.

  **With the module off** (`sleep`) and Glucose on, the clinician flags still go, on their own ("About your glucose", kind `flags`), when the summary would have gone; for someone with no set sleep times and no sleep recorded, from 9:00. Each morning is looked at once and each low or high told once: a look that finds nothing is kept as a dropped message, so nothing more goes that day. With the summary on, flags are only in it.

  **Clinician flags**, each a sentence suggesting contacting a clinician: a low under 70 in the last 30 h (2 or more readings, at most 15 min apart: a single odd reading is noise) that isn't a compression low (one is when it started while asleep, in a sleep session or the set sleep window, came on fast, with a reading at least 20 mg/dL higher in the 20 min before it, and was over within an hour; a slow slide in the night, or a low that lasts, is flagged); 2 or more readings over 250 in the last 30 h (Lingo through Health Connect is clipped at 200, so only another source can trigger it); fasting trending at 126 or more, the median of the latest 3 mornings' 03:00–06:00 mean within the last 7 days, counting a morning only with 2 h or more of readings (this morning's, ~3 h late, is usually partial). 30 h is a day plus glucose's delay, so a reading never falls between two summaries (it can show in two).

- **To-do** (its own title, opens Home; kind `reminder`, its old name). A one-off chore for the owner lives in the app, so they never have to remember it. The server schedules each to-do from the data (`_schedule_reminders`, every tick) or adds it in an upgrade; from its due time the app lists it on Home with a Done button (`GET /reminders`), and the engine notifies it once. Due while asleep, it goes at the first sign the user is up. So far: "Check missed-meal detection", 3 days after the first missed-meal prompt: ask Claude to review how well the prompts matched the meals; "Check your birth year", once, from the upgrade that worked it out from an age (saving a birth year in the profile also marks it done); and "Set up the admin page", for the admin after the upgrade to web sign-in, which goes by itself once the authenticator is set up; and "Choose your features" and "Your glucose sensor is sending data" (see Suggesting modules), which have a Choose button instead of Done and go once anyone in the circle has answered; "New: medicine reminders", once, for circles from before medicines, which goes once someone decides on the module; and a medicine running out (see Medicines).

- **Weekly report** ("Your weekly report", opens home). Every Monday, once the user is up after the night (waking as for the weigh-in; not inside the set sleep window). Templated, not model-written (it goes nowhere but the phone). It compares the week just ended (Monday to Sunday, phone's zone) with the week before, which it gives in brackets: average weight, kcal eaten a day (days with meals logged) against the average target and how many days were logged, steps a day (busiest source), sleep a night (the sleep starting from 18:00 the evening before to 12:00, nights of 3 h or more), glucose (busiest source: % in 70-140, mean, CV) and the average rise after a logged meal. A metric without data says "none". It ends with the target (`coach/weekly.py`):

  **Recalibration.** The weight trend says what the burn and meal estimates got wrong. Over the 4 weeks before the report, from the first weigh-in in them, the burn that explains the trend is the average logged intake (days with meals logged) plus 7,700 kcal per kg lost a day, from a least-squares line through every weigh-in; less the average estimated burn (before any correction) on those days, that is the correction, kcal/day, added to the burn from the report's day on. It needs weigh-ins on 3 or more days (three weekly weigh-ins), the first at least 14 days before the report, and meals logged on at least half the days from it; otherwise the report says why the target is unchanged. The correction moves at most 150 kcal a week (weight swings with water), to at most ±500, and a change under 50 is noise and leaves it. The report states the change ("150 kcal a day lower from today, 2,000 to 1,850 on a day like last week") and the trend against what the estimate, as corrected so far, predicts. It is stored (`burn_correction`) when the report is written, once per week.

**Modules.** `engine.NEEDS` says which modules each kind of message needs: with one off it isn't sent. A missed-meal prompt needs Glucose and Meals; the weekly report, Meals. Summaries leave out what a module that is off would have said, and the model isn't sent it. Off hides and silences, and nothing more: samples, meals queued on the phone and settings are still stored, so switching on again shows everything. The set sleep times stay in the app without Wind-down and morning summary, as they also keep the coach quiet at night. Birth year, height and weight are asked for and stay editable whichever modules are on. Every setting changes through `CircleCoach.change_setting`, which records who did it, in the same transaction.

**Home.** The app's first screen comes in two versions, set per person (`person.home`) by the owner, a primary caregiver or the admin. Simple, for new circles, shows what's due, today's activity (`GET /activity`) and who can see the data, with the rest behind "More". Full shows everything whose module is on. Whoever owned a circle before #73 keeps Full.

**Usual.** `coach/usual.py` works out the owner's usual from their last 8 weeks, today left out: the middle value, so one odd day doesn't move it. Steps are compared with the same weekday, or with all days when there are fewer than 4 of it (`same_weekday` says which); days without steps don't count. Sleep is compared with all nights of 3 hours or more, which belong to the morning they end, on the clock where they were slept. With fewer than 4 days or nights there is no usual.

**Suggesting modules.** `coach/suggest.py` lists the conditions and which modules each suggests. A new circle has every module off, and a to-do asks to choose. A suggestion is only a ticked box: nothing switches until someone confirms. `circle_module.suggested_by` keeps what suggested a module when someone last decided on it, so one turned down (there, on the Features page, or "Not now" to a sensor) is ticked again only for something new. A device counts while it has sent data in the last 30 days (`DEVICE_KEPT`); until then nothing mentions it, but for the admin's Features page, which lists every module. Conditions are used for nothing else: they aren't in summaries or sent to the model, an admin outside the circle can't see them, and the record says only that they changed.

**Quiet while asleep.** Nothing goes out while the user is asleep (all but the wind-down go at the first sign of being up, below), which is either rule:

- inside a sleep session (any source; in practice Fitbit). Fitbit sends a night in pieces, each arriving 10–35 min after it ends and the last up to 1–2 h after the first (measured in ticket 01, #2), so the user counts as awake only once no new piece has arrived for ~45 min: 80 min after a session ends (counted from the end, because a record's arrival time moves when Fitbit rewrites it hours later). After that, asleep until they are up, for at most 2 h after the end, so a still morning at the desk isn't taken for sleep;
- inside the set sleep window (`/settings/sleep`, in the phone's zone) with no recent steps, because sessions only arrive after waking.

**At the first sign.** The walk reminder, weigh-in, missed meal, reminders, morning summary, weekly report and meal prompt don't wait out the 80 min: once a session has ended, 100 steps since, or the phone's first unlock after the set wake time coming after the session too, count as up at once. The cost is that 100 steps between two pieces of a night can let one through (the weigh-in, summary and weekly report still never go inside the set sleep window). The meal prompt still goes only from its ask time: a user asleep then doesn't get it on waking. A wind-down whose time falls inside the 80 min is dropped.

"Up" means at least 100 steps (more than a trip to the bathroom) from the busiest step source; "recent" is the last 45 min, because Fitbit steps take up to ~21 min to reach Health Connect and the phone uploads every ~15 min. The rules that go at the first sign propose nothing until then. Should one still propose a summary, reminder or weekly report while asleep, it is held and goes out at the first tick after waking (under the cap and priority like anything else; a held summary that misses the cap stays held, up to its 24 h lifetime). Every other kind is time-bound and is dropped: its key counts as used, so it isn't sent late when the user wakes. Both are kept in `notification`, with the status `held` or `dropped`. Test messages, medicine reminders and alerts are outside this, as they are outside the cap.

The glucose stall alert is the exception to the server deciding: the phone watches Health Connect itself (it must work with the server out of reach or unpaired) and shows the alert itself, but first asks for a place under the cap (`POST /notifications/phone`), so it counts toward the 10 like everything else. It ranks after the weigh-in and before walks, though in practice it takes whatever place is free when it asks; at the cap it waits for the next day. It keeps its own quiet hours (22:00–07:00), not the sleep rules. When the server can't be reached it is shown without asking and isn't counted. "Still stalled" reminders replace the alert in place. When glucose flows again the phone takes the alert down at once, without asking for a place, even at the cap or at night: if it is still showing it is replaced silently by "Glucose is back" (how many hours of readings never arrived), which goes by itself after an hour; if the user already dismissed it, nothing is shown.

Every message but medicine reminders and alerts, which are fixed words and a name someone entered, passes the tone check (`coach/tone.py`) before it can take a place under the cap. Judging words with a kinder equivalent are rewritten ("over budget" becomes "past today's budget", "cheat meal" becomes "meal", "junk food" becomes "snacks"). Restriction ("stop eating", "don't eat", "skip dinner"), "ate too much" and shame ("guilty", "failed", "bad choice") fail the check. Model-written text that fails falls back to its template, and a message with no passing text is not sent. Only the kind is logged, never the text.

## Database

SQLite, one file for every circle (`GLOSSARY.md`): an owner's data plus who can see it. The tables are in `coach/schema.py`, each with what it holds; the agreed model is in issue #50.

- **One circle never sees another's.** Every table with a circle's data has the circle's id in its key. The routes, the scheduler and the pollers reach the tables only through `CircleData` (`coach/store.py`), which adds the circle to every statement itself. The admin page spans circles, so it goes through `Store`, which has nothing that reads health data for it. A phone (`phone`) belongs to a person; what they may see follows from the circle they own, their places in others (`membership`) and whether they are the admin (`Store.roles`). People and circles are made on the admin page; everyone upgraded is called "Owner".
- **The database refuses bad data:** strict tables (SQLite 3.37 or later), 0/1 checks on yes/no columns, and foreign keys, switched on for every connection. `tests/test_circles.py` fails on a table without them, and on a route it doesn't check.
- **What is deleted is gone:** deleted and rewritten text is overwritten (`secure_delete`), and the write-ahead log is emptied after a meal or a lab report is deleted. Notifications are deleted after 90 days.

**Upgrading.** `coach/upgrade.py` turns the single-user server's database (before #68) into a circle of one at the first start. It copies the database to `coach.db.before-circles` beside it, then does everything in one transaction. A row that breaks the new tables' rules stops it: the database stays as it was, the server doesn't start, and the deploy puts the old code back. Once upgraded, the file is rebuilt so none of the old rows can be read in it. If another process had it open, that part is done at the next start ("not fully wiped" in the log). The copy still holds what the upgrade wiped (deleted meals, the unlock log), so the server deletes it after 7 days.

The first circles server's database (#68) gets people, roles and phones (#69) the same way, with its copy in `coach.db.before-people`. Its owner becomes the admin. Of several phones only the first paired stays so, since the database doesn't record which is in use; if that is the wrong one, pair again.

The people server's database (#69) gets web sign-in (#70) the same way, with its copy in `coach.db.before-sign-in`. Every module starts on. The admin gets a to-do to set up the admin page.

The web sign-in server's database (#70) gets consent (#71) the same way, with its copy in `coach.db.before-consent`. An owner whose phone had already sent health data goes on as before, with AI for photos and messages on; their answers have the version `before-asking` and nobody present, so the record doesn't claim they read a text. The app asks them once about speech. Any other owner is asked everything first.

The consent server's database (#71) gets the empty record of settings changes (#108) the same way, with its copy in `coach.db.before-settings-change`.

The settings-change server's database (#108) gets conditions (#72) the same way, with its copy in `coach.db.before-conditions`. Its circles keep the modules they have on.

The conditions server's database (#72) gets Simple and Full Home (#73) the same way, with its copy in `coach.db.before-simple-home`. Its owners keep Full.

The Simple Home server's database (#73) gets the empty table of invitations (#74) the same way, with its copy in `coach.db.before-invitations`.

The invitations server's database (#74) gets medicines (#56) the same way, with its copy in `coach.db.before-medicines`. `membership.is_nearby` goes. Circles that had chosen their features have the new module off, and their owner a to-do that says it is there.

The medicines server's database (#56) gets text or voice (#77) the same way, with its copy in `coach.db.before-preferences`. Nobody has chosen yet.

The preferences server's database (#77) gets the empty tables of lab reports (#60) the same way, with its copy in `coach.db.before-lab-reports`.

The lab-reports server's database (#60) gets the empty tables of turning off coach (#76) the same way, with its copy in `coach.db.before-turning-off`.

The turning-off server's database (#76) gets the reminder ladder (#133) the same way, with its copy in `coach.db.before-ladder`. Medicines there keep making a sound at any hour, and doses that were missed stay so.

If the new server upgrades the database and then doesn't come up, `coach-deploy` puts the copy back with the old code (from the version of that script that knows how: `server/nas.sh install-deploy`). Without that, the old code refuses to start on the upgraded file (`TRAP` in `coach/upgrade.py`, or the newer version number), so no upload goes into the wrong tables: the phone keeps them. To go back by hand within the 7 days: stop the container, move the copy over `coach.db`, delete `coach.db-wal` and `coach.db-shm`, and deploy the old commit. What was logged since the upgrade is lost.

**Rehearsal,** on a copy of the real database: `server/nas.sh copy-db ~/.config/coach/coach.db`, then `python3 server/tests/rehearse_upgrade.py ~/.config/coach/coach.db`. It upgrades a scratch copy and compares row counts and every route's answers, over 20 days, with the code that made it.

## Tests

```sh
cd server && python3 -m unittest discover -s tests -t .
```

Tests run the real HTTP server on a free local port against a temporary database with a fake clock (`tests/harness.py`). With `COACH_TEST_UPGRADED=1` each starts on an upgraded single-user database instead of a new one, with `circles` on an upgraded #68 one, with `people` on an upgraded #69 one, with `sign_in` on an upgraded #70 one, with `consent` on an upgraded #71 one, with `settings_change` on an upgraded #108 one, with `conditions` on an upgraded #72 one, with `simple_home` on an upgraded #73 one, with `invitations` on an upgraded #74 one, with `medicines` on an upgraded #56 one, with `preferences` on an upgraded #77 one, with `lab_reports` on an upgraded #60 one, and with `turning_off` on an upgraded #76 one; CI runs all fourteen. The tests of what the push services get are skipped without `cryptography` (`pip install cryptography`). Every owner in them has agreed to everything and has every module on, unless the test says `agreed=False` or `confirmed=False`.
