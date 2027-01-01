# Glossary

The words this project uses in a sense of its own, in code, issues and specs.

## People and access

- **Circle:** one owner's data and the caregivers who can see it.
- **Owner:** the person whose data the circle holds. _Avoid: elder, patient, user, care recipient._
- **Caregiver:** a person who can see a circle's data. They may also own a circle, or be in several. _Avoid: family member._
- **Primary caregiver:** a caregiver who can also change the circle's settings. There can be several.
- **Admin:** the person who runs the server. Not someone who can see health data. _Avoid: owner._
- **Invitation:** a link from the owner asking someone to join their circle.
- **Sign-in link:** a link from the admin for someone who already has an account. _Avoid: invitation._
- **End access:** a caregiver stops being able to see a circle. It is "stop sharing" when the owner does it, and "leave" when the caregiver does.
- **Turn off coach:** the owner ends the whole app, for themselves and their caregivers. _Avoid: stop everything._

## The app

- **Home:** the app's first screen. _Avoid: home screen, which is the phone's own._
- **Module:** a set of features switched on or off per circle.
- **Condition:** something about the owner's health that they or a primary caregiver ticked. Includes goals, such as losing weight.

## Reminders and medicines

- **Reminder:** asks the owner to do something for their health at a set time.
- **To-do:** a one-off chore for the owner. _Avoid: reminder._
- **Ladder:** the steps by which a reminder gets harder to ignore: home screen, lock screen, sound, spoken alarm. _Avoid: level, height._
- **Dose:** one planned taking of one medicine, not the amount. _Avoid: tablet._
- **Missed dose:** a dose nobody has confirmed after its last reminder, or that someone says wasn't taken. The first kind may still have been taken.

## Telling people

- **Alert:** tells caregivers that someone should check on the owner now.
- **Checking:** a caregiver has said they'll find out how the owner is. _Avoid: claim._
- **Nudge:** a change in the owner's data worth mentioning to the doctor.
- **Notice:** tells people that something happened, with nothing urgent to do.
- **Digest:** a caregiver's regular update.

## Messages to the admin

- **Channel:** a stream of messages to the admin's own phone, outside the app, about running the coach. There are three, below. Not Android's notification channels, which are the kinds of notification someone can switch off in their phone's settings. _Avoid: topic._
- **Admin channel:** chores and news about running the server, such as sign-in requests and costs.
- **Deploy channel:** that a deploy of the server worked or failed.
- **Factory channel:** what the factory asks or tells the admin.

## Health data

- **Health record:** one reading or count from the phone's Health Connect, not a medical file. _Avoid: sample._
- **Device:** something that measures the owner, such as a watch or glucose sensor. Not their phone, nor what a caregiver signs in on.
- **Usual:** what is normal for this owner, worked out from their own recent weeks. A time someone typed in is a "set" one: set wake time, set bedtime.
- **First up:** the day's first sign that the owner is up. _Avoid: wake-up time, first unlock._
- **Target:** the limit the owner or a primary caregiver confirmed. _Avoid: threshold._
- **Guideline:** the published figure offered as a starting point for a target.
