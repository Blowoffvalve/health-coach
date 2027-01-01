# Google Play delivers the app

Decided 2026-12-31 (#111), extended to caregivers 2027-01-01 (#317). Until then the app updated itself from the coach's server (2026-12-21, #53, #101).

Owners get Coach and its updates from Google Play's **testing tracks**, and nowhere else. Updates must reach phones without anyone's help, and the updater didn't manage that: Google Play Protect asked about each new build, and the update waited until someone answered. From 2027 Google also plans to require that apps installed outside Play come from a registered developer.

- **One app, Play's.** It has no updater and no permission to install apps, which Play forbids. Turned down: keeping the self-updating app beside it for GitHub and for the factory's trial builds. That would be two apps to keep right.
- **Google signs it with Coach's own key,** of which it has a copy, so that phones keep their pairing and the meals not sent yet. Google refused the first key, Android's debug key, so an update moved phones to a new one, with the old key's word for it (version 525718). A phone that missed that update must uninstall the app and pair again. Uploads are signed with another key (`android/make-upload-key.sh`).
- **No exact-alarm permission.** Play keeps one for alarm clocks and calendars, and the other needs a switch of its own. An app exempt from battery saving may set exact alarms without either, and the setup asks for that exemption already.
- **Full screen stays, as the owner's choice.** On a locked phone the medicine alarm lights up and shows a big “Taken” button: easier than a notification for someone who finds phones hard. It is on until someone turns it off under My reminders. Play gives the permission by itself only to alarm clocks and calling apps, so the setup asks the owner for it. Without it the alarm still rings, vibrates and speaks.

**Tried on one phone first** (2026-12-31), because Google's documentation doesn't say: Play replaced a copy installed by hand, which stayed paired, and Health Connect works also in the background for an app that is only on internal testing.

## Consequences

- At most 100 people, each with a Google account that Google then knows uses Coach.
- Caregivers with Android will need to be on the tester list too, once the app has a part for them. They give their Google account on the invitation page, which says that Google will know, and wait until the admin has added it. Turned down: a Google Group they join themselves, which is more steps for them, and a public listing, for which Google may first ask for 12 testers for 14 days.
- People who run their own server can't get updates from GitHub any more.
- Internal testing gives a build to every tester at once, so only the admin is on it, and it takes the place of the trial builds. Other owners get a build on a closed testing track once the admin says it works. That track needs Google's health apps form, so it is set up before the first other owner joins. Turned down: one track for everyone, where a bad build reaches them together with the admin.
- A phone without the battery exemption may get its reminders late. Setup leads to that step until it is done.
- Without the signing key or the upload key nothing can be published as before: back up both.
