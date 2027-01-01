# Getting an iPhone app onto caregivers' phones

Research for [#312](https://github.com/Blowoffvalve/health-coach/issues/312), read on 2026-12-31. It informs the decisions and doesn't make them.

**How to read it.** Linked claims come from Apple's own pages, read that day. "My reading" marks a conclusion Apple doesn't state. Forum posts are labelled. The guidelines were last updated on 16 October 2026, and the developer agreement on 29 October 2026.

## In short

- **An unlisted App Store app fits best on paper.** Caregivers tap a link and install from the App Store, updates arrive by themselves, and the app can't be found by searching. It goes through the same review as a public app, plus a request that Apple can decline.
- **TestFlight suits a trial, not the permanent way.** Builds stop opening after 90 days, and Apple's agreement forbids using it for "continuous distribution" to get around the App Store.
- **The biggest risk is who submits the app.** Apple says healthcare apps, and apps that need sensitive user information, should come from a legal entity and not an individual developer. An organization account needs a registered legal entity. So the yearly fee may not be enough.
- **The reviewer needs a way in that keeps working:** a server reachable from the internet, made-up data, and a sign-in that doesn't expire. Today's link, which works once within 48 hours, doesn't fit that.
- **Also plan for** deleting an account from inside the app, a privacy policy, privacy labels, and a statement on whether the app is a regulated medical device.

## The ways compared

| | App Store, public | App Store, unlisted | TestFlight, external testers |
|---|---|---|---|
| **Review** | Every app and update. [At least 50% within 24 hours, 90% within 48](https://developer.apple.com/distribute/app-review/) | The same, plus [a request for unlisted distribution](https://developer.apple.com/support/unlisted-app-distribution/). Betas are declined | [Full review of the first build; later builds may not need one](https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/). [The same guidelines apply (2.2)](https://developer.apple.com/app-store/review/guidelines/#beta-testing) |
| **What a caregiver does** | Finds it or taps a link, then installs | [Taps a direct link](https://developer.apple.com/support/unlisted-app-distribution/), then installs | [Installs TestFlight, opens an email or public link, taps Accept, then Install](https://testflight.apple.com/) |
| **Updates** | [Automatic by default](https://support.apple.com/en-us/102629) | The same (my reading: it is an App Store app) | [Automatic if turned on; TestFlight asks after it is installed](https://testflight.apple.com/) |
| **What expires** | Nothing while the membership is paid | The same | [Each build, 90 days after upload. Then it no longer opens](https://testflight.apple.com/) |
| **Who can find it** | Anyone | [Anyone with the link. It is in no search, chart or category](https://developer.apple.com/support/unlisted-app-distribution/) | Anyone invited. [A public link can be passed on](https://developer.apple.com/help/app-store-connect/test-a-beta-version/invite-external-testers/), but can be limited or switched off |
| **Name shown** | [The seller's legal name](https://developer.apple.com/programs/enroll/) | The same (my reading) | Not confirmed. [Testers can see the developer's contact email](https://testflight.apple.com/) |
| **Limit** | None found | None found | [10,000 testers](https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/) |
| **Oldest iPhone** | What the app supports | What the app supports | [iOS 16](https://testflight.apple.com/) |

### Ways that fit less well

- **TestFlight for internal testers** (up to 100). Each must be [a user of the admin's App Store Connect account](https://developer.apple.com/help/app-store-connect/test-a-beta-version/add-internal-testers/), and the agreement limits it to [members of your company or organization](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/) (7.4). Builds also last 90 days.
- **Ad Hoc.** Apple's guidelines name it, and not the App Store, for an app that is [just for family and friends](https://developer.apple.com/app-store/review/guidelines/). There is no App Review step in Apple's instructions. But each phone must be [registered first, up to 100 iPhones a year](https://developer.apple.com/help/account/devices/devices-overview/), and [chosen in the signing profile](https://developer.apple.com/help/account/provisioning-profiles/create-an-ad-hoc-provisioning-profile/). My reading: each new phone needs work from the admin, and updates don't come through the App Store.
- **Private distribution** is [for organizations that use Apple Business or Apple School Manager](https://developer.apple.com/help/app-store-connect/manage-your-apps-availability/set-distribution-methods/).
- **Download from our own website**, as on Android. [Only in the EU, for organizations that pass a financial test](https://developer.apple.com/support/web-distribution-eu/), such as a million installs a year or a letter of credit for 1,000,000 USD.

### TestFlight's limit in the agreement

Section 7.4 of the [developer agreement](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/) allows external testing "solely for their testing and evaluation". It names "continuous distribution of demo versions of Your Application in an attempt to circumvent the App Store" as prohibited. My reading: a trial before release is fine, but caregivers using it for years isn't what it is for. Missing one upload would also shut every caregiver out until the next one.

### How an unlisted app is requested

1. Submit the finished app to App Review, and [say in the review notes that it is meant to be unlisted](https://developer.apple.com/support/unlisted-app-distribution/).
2. Send Apple's request form. Apple's examples are employees, partners and research studies. Family caregivers aren't named, and no rule excludes them either.
3. Once approved, a link appears, and [later versions stay unlisted](https://developer.apple.com/help/app-store-connect/manage-your-apps-availability/set-distribution-methods/).

Apple says [anyone with the link can install it](https://developer.apple.com/support/unlisted-app-distribution/), and suggests a way in the app to stop unauthorized use. An invitation does that.

If the request is declined, the app can be public. My reading: strangers could then find it, but could do nothing without an invitation.

## What App Review asks

### Who submits it

- [Guideline 5.1.1(ix)](https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage): apps "that provide services in highly regulated fields (such as … healthcare …) or that require sensitive user information should be submitted by a legal entity that provides the services, and not by an individual developer."
- [Apple's health page](https://developer.apple.com/health-fitness/) repeats it for services "in a highly regulated field, such as healthcare that requires the collection of sensitive user information".
- The wording is "should", and the coach reminds and tracks rather than giving care ([ADR 0000](../adr/0000-wellness-only.md)). Whether a reviewer would apply it is unknown.
- **Forum post, not Apple:** in January 2024 a developer quoted a rejection saying the account ["must be enrolled … as an organization, and not as an individual"](https://developer.apple.com/forums/thread/745323).
- An organization must be [a legal entity with a D-U-N-S number, a working website and an email address on its own domain](https://developer.apple.com/programs/enroll/). Trade names aren't accepted. A sole proprietor [enrolls as an individual](https://developer.apple.com/programs/enroll/).
- An individual account can be [changed to an organization later, on request](https://developer.apple.com/help/account/membership/updating-your-account-information/).
- App Review offers [30-minute video appointments](https://developer.apple.com/help/app-review/before-submitting-for-review/app-review-appointment) where this can be asked. Having an app record is optional. The answer is advice, not approval.

### Another person's health data

- Sharing someone's personal data [needs their permission first](https://developer.apple.com/app-store/review/guidelines/#data-use-and-sharing) (5.1.2(i)). Apps that [compile personal information without the person's explicit consent](https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage) aren't allowed (5.1.1(viii)). My reading: the review notes should explain that the owner agrees and invites each caregiver.
- Health data [can't be used for advertising or data mining, or kept in iCloud](https://developer.apple.com/app-store/review/guidelines/#health-and-health-research) (5.1.3).
- Medical apps [may get closer scrutiny](https://developer.apple.com/app-store/review/guidelines/#physical-harm), and apps should remind people to check with a doctor before medical decisions (1.4.1).
- Notifications [must not carry sensitive personal information, and the app must work without them](https://developer.apple.com/app-store/review/guidelines/#apple-sites-and-services) (4.5.4). This agrees with [ADR 0008](../adr/0008-alerts-outside-carry-no-health-data.md).
- **Medical device statement.** A new app in the EEA, UK or US must [say whether it is a regulated medical device](https://developer.apple.com/news/?id=nyqbfz1y) if its category is Health & Fitness or Medical, or if it has frequent medical content. "No" is a possible answer. Whether "No" is right for the coach is a legal question that this research doesn't settle.

### Invitation and sign-in

- I found no rule against an app that needs an invitation. An app [with significant account-based features may require a login](https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage) (5.1.1(v)).
- Name and email [may be asked for only if optional](https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage) (5.1.1(x)).
- Sign in with Apple, or a similar service, [isn't required when the app uses only its own accounts](https://developer.apple.com/app-store/review/guidelines/#login-services) (4.8).

### How the reviewer gets in

- Apple wants [an active demo account or a full demo mode, a sample QR code if needed, and a server that is live during review](https://developer.apple.com/app-store/review/guidelines/#before-you-submit).
- A demo mode in place of an account needs [Apple's approval first](https://developer.apple.com/app-store/review/guidelines/#app-completeness) (2.1(a)).
- The form has a username and password, and the demo account [must not expire](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information). If a code is used instead, it [goes in the notes in advance](https://developer.apple.com/help/app-review/before-submitting-for-review/complete-review). Without it, Apple may need a call, usually within three to five business days.
- Each type of account [needs its own credentials](https://developer.apple.com/help/app-review/before-submitting-for-review/complete-review). That may include primary and other caregivers.
- I found no rule against a self-run server. My reading: the reviewer needs one on the internet with made-up data, so that no owner's data is shown. Screenshots must also use [fictional account information](https://developer.apple.com/app-store/review/guidelines/#accurate-metadata) (2.3.9).

### Deleting an account

- An app that supports account creation [must let people start deleting the account inside the app](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion). Switching it off isn't enough.
- It may be done by hand later, if the app [says how long it takes and confirms when it is done](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion). Requiring an email or a phone call isn't allowed outside highly regulated industries.
- Accounts [created automatically for the user count too](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion). Apple's page doesn't mention accounts that someone else creates by invitation. My reading: assume the rule applies.

### Privacy

- A privacy policy is required, [linked on the store page and in the app](https://developer.apple.com/app-store/review/guidelines/#data-collection-and-storage). It covers what is collected, who gets it, how long it is kept and how to have it deleted.
- Privacy labels [must list data sent off the phone and kept](https://developer.apple.com/app-store/app-privacy-details/), even when it is used only to make the app work. My reading of what may apply: name, user ID, device ID (for notifications), and health data if caregivers enter or change any. Readings that are only shown aren't sent from the phone, so they seem to fall outside. That should be checked against the final screens.
- The labels are required [for the App Store](https://developer.apple.com/help/app-store-connect/manage-app-information/manage-app-privacy/).

### A real app, not a website

- Guideline 4.2 wants an app to go ["beyond a repackaged website"](https://developer.apple.com/app-store/review/guidelines/#minimum-functionality). The map already settles that every screen is built for the app.
- Apple also says an app that [only applies to a small niche market may not be approved](https://developer.apple.com/distribute/app-review/). That could matter for a public listing. Unlisted distribution is meant for [limited audiences](https://developer.apple.com/support/unlisted-app-distribution/).

## What the admin needs

**To start**

- An Apple Account with two-factor authentication, and [membership at 99 USD a year](https://developer.apple.com/programs/enroll/).
- With an individual account, [the person's legal name is the seller name](https://developer.apple.com/programs/enroll/), and [no other developer name can be set](https://developer.apple.com/help/app-store-connect/create-an-app-record/set-your-developer-name/).
- A Mac. Uploads need [Xcode 26 or later](https://developer.apple.com/news/upcoming-requirements/). The newest, [Xcode 27.3, needs macOS Tahoe 26.6](https://developer.apple.com/xcode/system-requirements) and builds for iOS 15 and up.
- Signing. [Xcode can manage it](https://developer.apple.com/help/account/provisioning-profiles/create-an-ad-hoc-provisioning-profile/). The key for notifications [doesn't expire](https://developer.apple.com/help/account/capabilities/communicate-with-apns-using-authentication-tokens/).
- A [support page with real contact information](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information), screenshots, an age rating, and [answers about encryption](https://developer.apple.com/help/app-store-connect/manage-app-information/overview-of-export-compliance/).
- A [trader statement for the EU](https://developer.apple.com/help/app-store-connect/manage-compliance-information/manage-european-union-digital-services-act-trader-requirements/). A trader's address, phone number and email are shown on the store page in the EU. Apple says a hobbyist with no commercial aim may not be a trader.

**Each year**

- Renew. If membership lapses, the app [can't be downloaded or updated, but keeps working where it is installed](https://developer.apple.com/help/account/membership/renewal/).
- Keep up with the lowest Xcode version allowed for uploads. [It last rose on 28 April 2026](https://developer.apple.com/news/upcoming-requirements/).
- Keep the app working on [each new iOS version](https://developer.apple.com/support/terms/apple-developer-program-license-agreement/) (6.8), and answer new questions from Apple, such as [two added to the age rating, due by 12 January 2027](https://developer.apple.com/help/app-store-connect/release-notes/).
- Apps with [no update for three years and very few downloads](https://developer.apple.com/help/app-review/safe-and-trusted-store/app-store-improvements) may be removed. A small group could fall under that download limit.
- A new signing certificate now and then. An expired one [doesn't affect apps already in the App Store](https://developer.apple.com/help/account/certificates/certificates-overview), but blocks new uploads.
- With TestFlight: a new build at least every 90 days.

## What this means for other tickets

### How does a caregiver join and sign in with the app? (#317)

Facts:

- A web link can [open the app if it is installed, and the website if not](https://developer.apple.com/documentation/xcode/allowing-apps-and-websites-to-link-to-your-content). So one link in the invitation can serve both cases.
- That needs the [server's domain written into the app, and a file on the server that Apple fetches](https://developer.apple.com/documentation/xcode/supporting-associated-domains). Today's Android app [names no server](../adr/0004-app-updates-itself-outside-google-play.md).
- I found no Apple page saying that an invitation survives the install. My reading: after installing, the caregiver goes back to the message and taps again, or types a code.
- The reviewer's sign-in must last through review, and through the review of each later update.

Options:

- **Link only:** the invitation page sends people to the store, and they tap the link again afterwards. It must not be used up by the first visit.
- **Code to type:** works without naming the server's domain in the app, but then the address has to be entered too.
- **Both:** the link, with a code to fall back on.
- **For the reviewer:** a demo server with a lasting code, or a demo mode that Apple has approved.

### The map (#311)

Facts:

- "Apple's yearly fee is approved" covers membership. It doesn't cover forming a legal entity, if one turns out to be needed.
- An individual's legal name becomes visible to everyone who opens the store page.

Options:

- **Ask App Review first**, in an appointment, whether 5.1.1(ix) applies. I didn't confirm whether booking one needs a paid membership.
- **Enroll as an individual and submit.** It is the cheapest start, and the risk is a rejection after the app is built. A TestFlight review of an early build would test this sooner, though passing it doesn't promise App Store approval.
- **Enroll as an organization from the start**, if there is a legal entity or the owner wants one.
- **TestFlight for the trial, then unlisted**, with a public listing as the fallback.

## Not confirmed

- Whether App Review would apply 5.1.1(ix) to this app, or accept an individual account.
- Whether Apple would grant unlisted distribution for family caregivers, and how long a request takes. Apple's pages give no time.
- Whether account deletion is required when the account comes from someone else's invitation.
- Which developer name TestFlight shows to testers.
- How long an Ad Hoc build runs, and the exact steps to install one. Apple's page for that didn't load.
- Whether the coach counts as a regulated medical device anywhere.
- Two forum threads, on unlisted links and on a rejected app without account deletion, couldn't be opened, so nothing here rests on them.
