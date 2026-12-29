# Glossary

The words this project uses, in code, issues and specs. The app and the caregiver's web page never show role names: they say "you", or the person's own name in that circle. Owners and caregivers read about the admin only in the privacy notice, as "the admin", never by name. The admin page is the exception: it may say "owner" and "caregiver".

## People and access

- **Circle:** one owner's data, plus the caregivers who can see it. The boundary for access: nothing in one circle is visible from another.
- **Owner:** the person whose data the circle holds. Decides who sees it and can stop at any time. Every circle has exactly one, and a person owns at most one circle. _Avoid: elder, patient, user, care recipient._
- **Caregiver:** a person who can see a circle's data. One person can be a caregiver in several circles and also own their own. _Avoid: family member; the app doesn't know who is related._
- **Primary caregiver:** a caregiver who can also change reminders, medicines, targets and modules, as the owner can. A circle can have several, or none.
- **Admin:** runs the server, creates circles and sees whether each setup works. The role alone gives no access to health data. _Avoid: owner, for this meaning._
- **Membership:** a caregiver's place in a circle. Owners don't have one.
- **Invitation:** the owner's link asking someone to join their circle.
- **Sign-in link:** the admin's link that signs in someone who already has an account. _Avoid: invitation, for this meaning._
- **Pair / unpair:** connect a phone to its owner, or cut it off. _Avoid: revoke, disconnect._
- **Move:** the owner pairs a new phone from the old one, which is unpaired. Screens call the QR code "the square".

## Ending things

- **End access:** a caregiver stops being able to see a circle, whoever caused it: the owner, the caregiver or the admin.
- **Stop sharing:** the owner ends one caregiver's access. Nothing is deleted.
- **Leave:** a caregiver ends their own access.
- **Turn off coach:** the owner switches the whole app off, for themselves and everyone who sees their data. The data is deleted after 30 days unless they turn it back on. _Avoid: stop everything._

## The app

- **Home:** the app's first screen, Simple or Full. _Avoid: home screen, for this meaning._
- **Home screen:** the phone's own, where app icons sit. On screens, use it instead of "widget".
- **Module:** a set of features switched on or off per circle, such as medication or glucose. Screens call them "features".
- **Condition:** something about the owner's health, ticked by them or a primary caregiver, such as diabetes. "Losing weight is a goal" is ticked like one. Used only for suggestions.
- **Suggestion:** a module ticked for someone to confirm, because of a condition or a device. Never switches anything itself.

## Reminders and medicines

- **Reminder:** asks the owner to do something for their health at a set time, such as taking a medicine or a walk.
- **To-do:** a one-off chore for the owner, listed on Home until done. _Avoid: reminder (the old name, still used in the `/reminders` routes)._
- **Ladder:** the order in which a reminder gets harder to ignore.
- **Notification surface:** one of the ladder's four steps: home screen, lock screen, sound, spoken alarm. _Avoid: level, height._
- **Dose:** one planned taking of one medicine. Screens use the medicine's own unit, such as tablets, ml or puffs. _Avoid: tablet, unless it is one._
- **Missed dose:** a dose with no "taken" answer after its last reminder, or one someone says wasn't taken. It may still have been taken, so screens say "not answered" until someone says otherwise.

## Telling people

- **Alert:** pushed to caregivers because someone should check on the owner now, such as missed doses or "not up yet".
- **Checking:** a caregiver has said they'll find out how the owner is. The others see who, and the alert pauses for them. _Avoid: claim, "I've checked", "I called"._
- **Nudge:** a change worth mentioning to the doctor. Shown on the owner's page and never pushed.
- **Notice:** tells people something happened, such as access ending or a medicine running low.
- **Digest:** a caregiver's regular update. Their page may call it a "summary".
- **Morning summary:** the owner's message after waking.
- **Doctor summary:** pages printed for the doctor.

## Health data

- **Health record:** one record from the phone's Health Connect, such as a step count for 15 minutes or a glucose reading. _Avoid: sample (the old name, still used in the `/samples` routes)._
- **Lab report:** one lab test's printed results, kept as pictures with the day of the test. Nothing reads what is on them. _Avoid: lab results, unless the values themselves are meant._
- **Device:** something that measures the owner and sends their health data, such as a watch, band or glucose sensor. It is the owner's once it has sent something, until 30 days pass without anything. _Avoid it for the owner's phone ("the phone") and for where a caregiver signs in ("signed-in browser")._
- **Usual:** worked out from the owner's own recent weeks. Never typed in.
- **Set wake time, set bedtime:** the ones typed in. _Avoid: usual._
- **First up:** the time of the day's first sign that the owner is up: phone use, steps or the end of a night's sleep. _Avoid: wake-up time; "first unlock" is only the phone's part of it._
- **Target:** the limit the owner or a primary caregiver confirmed. _Avoid: threshold._
- **Guideline:** the published figure a target is filled in from.
