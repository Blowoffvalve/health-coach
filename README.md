# Health coach

A family health coach: an Android app and a small server you run yourself. It reads steps, sleep, heart rate and glucose from the phone, turns them into a few well-timed prompts, and lets the people you choose help you set it up.

It reminds, tracks and shows trends. It doesn't diagnose, suggest changes to medicines or act as an emergency service.

## What it does

- **Reads your devices** through Android's Health Connect, about every 15 minutes: Fitbit and the Abbott Lingo glucose sensor today.
- **Estimates meals** from a photo or a few words, against a daily calorie budget. It asks when glucose rises and no meal was logged.
- **Sends a few prompts a day** for meals, walks, weigh-ins, winding down, a morning summary and a weekly report. It stays quiet while you sleep.
- **Reminds you of your medicines,** once a person has checked each line read from a photo of the pack: first on the home screen, then with a sound, and in the end out loud, also without a connection. It warns before they run out, and tells your caregivers when several reminders in a row go unanswered.
- **Keeps your lab reports** as pictures, by the day of the test. Nothing reads what is on them.
- **Lets you leave,** with your data: save a copy to print or as spreadsheet files, and turn off the app. You can undo that for 30 days; then everything is deleted.
- **Fits the person.** Each part can be switched off. The conditions you tick and the devices you have only suggest which parts to turn on.
- **Lets others help.** Each person's data is a circle. Its owner's caregivers can sign in on the web to see what was changed and, if they're allowed to, change settings. One of them can say they'll check on you, and the others see who. Their pages don't show readings yet.

Planned next: blood pressure, charts for caregivers, and doctor visits. See the [open issues](https://github.com/Blowoffvalve/health-coach/issues).

## How it fits together

```
Fitbit, Lingo → Health Connect → Android app ⇄ server (Python, SQLite) → OpenRouter
                                                  ⇅
                                       web pages for caregivers
                                       and whoever runs the server
```

| Folder | What's in it |
|---|---|
| `server/` | The coach: rules, prompts, API, web pages and database. Python's standard library, and `cryptography` to sign caregivers' alerts, in Docker. It runs on a NAS over Tailscale, or on a public server behind HTTPS |
| `android/` | The app (`:coach`, Kotlin and Compose, Android 14 or later). `:app` is an early measurement test |
| `evals/` | Checks how well the AI estimates meals |
| `design/wireframes/` | The screens, agreed before they are built |

## Run your own

You need a machine with Docker (a NAS on Tailscale, or a small cloud server), an Android phone, and a computer with Python 3.13 and the Android SDK. An [OpenRouter](https://openrouter.ai) key is for meal estimates: without one, say no to AI for photos when the app asks, and type the calories in yourself.

1. **Server:** follow [Deploy on the NAS](server/README.md#deploy-on-the-nas) or [The public server](server/README.md#the-public-server).
2. **App:** put `coach.server=<your server's address>` in `android/local.properties`, plug in the phone and run `task install`.
3. **Pair:** run `server/nas.sh pair` (`server/cloud.sh pair` on a public server) and type the code into the app.

## Work on it

The usual steps are [go-task](https://taskfile.dev) commands; `task` lists them all.

```sh
task test              # server tests, on a new and every older database, and app tests
task install           # build the app and install it on the phone plugged in
task merge PR=<n>      # wait for CI, merge, wait until the server runs it
task release PR=<n>    # the same, then publish the app to every paired phone
```

Merging to `main` deploys the server, once CI passes. Phones install a published app by themselves.

## Privacy

- **Health data stays on your server,** with one exception: if the owner agrees, photos of meals and medicines, text about meals, the figures for a summary, and a medicine's name for what the phone says out loud go through OpenRouter to AI providers that keep nothing. Alerts to caregivers pass through Google or Apple with no content at all.
- **Nothing is stored before the owner agrees.** The app asks first, and answers can be changed later.
- **This repository is public.** Never put health data, server addresses or keys in code, issues or pull requests.

## More

- [Server guide](server/README.md): deploying, the API, the rules behind each prompt, the database
- [Evals](evals/README.md)
