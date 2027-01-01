# Health coach

A family health coach: an Android app and a small server you run yourself. It reads steps, sleep, heart rate, glucose, blood pressure, weight and blood oxygen from the phone, turns them into a few well-timed prompts, and lets the people you choose help you set it up.

It reminds, tracks and shows trends. It doesn't diagnose, suggest changes to medicines or act as an emergency service.

## What it does

- **Reads your devices** through Android's Health Connect, about every 15 minutes: Fitbit and the Abbott Lingo glucose sensor today.
- **Estimates meals** from a photo or a few words, against a daily calorie budget. It asks when glucose rises and no meal was logged.
- **Sends a few prompts a day** for meals, walks, weigh-ins, winding down, a morning summary and a weekly report. It stays quiet while you sleep.
- **Reminds you of your medicines,** once a person has checked each line read from a photo of the pack: first on the home screen, then with a sound, and in the end out loud, also without a connection. It warns before they run out, and tells your caregivers when several reminders in a row go unanswered.
- **Shows your blood pressure**, from Samsung Health, typed in or said aloud, next to a target that you or someone you let change things has confirmed. Measured on 3 days or more in a week and above it on most of them, it's called worth mentioning to the doctor. After a very high reading it says what to do, and alerts the people who chose that. It can remind you to measure, at the times you or they pick, and to set a Galaxy Watch up with a cuff again before it stops measuring.
- **Works without internet:** Home, your meals and what's left today look the same, and a meal eaten before counts at once. A change to a meal shows at once too, and is sent when there's a connection.
- **Charts your numbers** on Home: glucose, steps, heart rate, sleep and weight, each only if something measures it. A tap opens a larger one, to go back in time and read any moment. Where nothing was measured the chart is grey.
- **Notices when your watch or band stops sending,** and reminds you to put it on, charge it or open the app it syncs with. After a day your caregivers see it too. They also see when notifications are off on your phone, as your reminders can't show then.
- **Keeps your lab reports** as pictures, by the day of the test, each to download. Nothing reads what is on them.
- **Lets you leave,** with your data: save a copy to print or as spreadsheet files, and turn off the app. You can undo that for 30 days; then everything is deleted.
- **Fits the person.** Each part can be switched off. The conditions you tick and the devices you have only suggest which parts to turn on.
- **Helps you get the phone ready,** one step per screen, while whoever runs the server follows on a call. A link brings the app to a phone that doesn't have it.
- **Lets others help.** Each person's data is a circle. Its owner's caregivers can sign in on the web to see small charts of the last days' blood pressure, steps, resting heart rate and sleep, and of your weight, next to what's usual or the target, when you were first up, blood oxygen if you have a device that measures it, and what was changed. A change that lasts, such as fewer steps, is called worth mentioning to the doctor. They're told if there's no sign that you're up some hours after your usual time, and if your phone has been offline for a day. If they're allowed to, they can change settings. One of them can say they'll check on you, and the others see who. If they live in another time zone, each of you sees what time it is for the other, and alerts keep to their own quiet hours.

Planned next: blood pressure, and doctor visits. See the [open issues](https://github.com/Blowoffvalve/health-coach/issues).

## How it fits together

```
Fitbit, Lingo → Health Connect → Android app ⇄ server (Python, SQLite) → OpenRouter
                                                  ⇅
                                       web pages for caregivers
                                       and whoever runs the server
```

| Folder | What's in it |
|---|---|
| `server/` | The coach: rules, prompts, API, web pages and database. Python's standard library, and `cryptography` to sign caregivers' alerts, in Docker. It runs on a public server behind HTTPS |
| `android/` | The app (`:coach`, Kotlin and Compose, Android 14 or later). `:app` is an early measurement test |
| `evals/` | Checks how well the AI estimates meals |
| `design/wireframes/` | The screens, agreed before they are built |

## Install the app

You need an Android phone (Android 14 or later), and the server's address and a pairing code from the person who runs the server.

If that person sent you a link to the app, use that instead: it has the app and fills in the address, so you type only the code.

1. On the phone, open the [latest Release](https://github.com/Blowoffvalve/health-coach/releases/latest) in the browser and tap `coach.apk`.
2. Open the download. The first time, Android says the browser isn't allowed to install apps: tap **Settings**, turn on **Allow from this source**, go back and tap **Install**.
3. Google Play Protect may offer to scan the app, because it doesn't come from Google Play. **Scan app** sends the app's file to Google. It names no server and holds no health data. To skip that, choose **Install without scanning**, under **More details**.
4. Open Coach, and type the server's address and the code.

**To check the download,** compare its SHA-256 with the one in the Release's notes. On a computer: `shasum -a 256 coach.apk` (macOS, Linux) or `certutil -hashfile coach.apk SHA256` (Windows). The notes also have the fingerprint of the certificate it is signed with, which `apksigner verify --print-certs coach.apk` shows.

Later versions come from the server the phone is paired with, not from GitHub. Android takes an update only if it is signed with the same key, so if that server publishes builds of its own, install the app from there instead.

## Run your own

You need a small cloud server and a domain, an Android phone, and a computer with Python 3.13 and the Android SDK. An [OpenRouter](https://openrouter.ai) key is for meal estimates: without one, say no to AI for photos when the app asks, and type the calories in yourself.

1. **Server:** follow [The public server](server/README.md#the-public-server).
2. **App:** plug in the phone and run `task install`. To send phones your own builds, see [App updates](server/README.md#app-updates).
3. **Pair:** run `server/cloud.sh pair`, and type the server's address and the code into the app.

## Work on it

The usual steps are [go-task](https://taskfile.dev) commands; `task` lists them all.

```sh
task test              # server tests, on a new and every older database, and app tests
task install           # build the app and install it on the phone plugged in
task merge PR=<n>      # wait for CI, merge, wait until the server runs it
task release PR=<n>    # the same, then publish the app to every paired phone and as a GitHub Release
```

Merging to `main` deploys the server, once CI passes. Phones install a published app by themselves.

**The factory** is a script on the admin's Mac that takes issues labelled `ready-for-agent` and has Claude build and review them, then merges and deploys them. It asks first where a mistake would matter, such as sign-in, the database or how a screen looks. How it works and how to run it: [the factory](factory/README.md).

## Privacy

- **Health data stays on your server,** with these exceptions: if the owner agrees, photos of meals and medicines, text about meals, the figures for a summary, and a medicine's name for what the phone says out loud go through OpenRouter to AI providers that keep nothing. If they agree to voice, what they say to the app goes to OpenAI to be written down, which doesn't keep it. Alerts to caregivers pass through Google or Apple with no content at all.
- **Nothing is stored before the owner agrees.** The app asks first, and answers can be changed later.
- **This repository is public.** Never put health data, server addresses or keys in code, issues or pull requests.

## More

- [Server guide](server/README.md): deploying, the API, the rules behind each prompt, the database
- [Evals](evals/README.md)
