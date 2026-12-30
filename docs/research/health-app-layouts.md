# How other health apps arrange many features

Research for [#242](https://github.com/Blowoffvalve/health-coach/issues/242), read on 2026-12-30. It informs the layout decision and doesn't make it.

**How to read it.** "Seen" means I looked at the vendor's own screenshots on Google Play (US, English). They are marketing pictures: they show order and colour, but may be cropped, idealised or behind the app. I ran none of the apps. "Says" means the vendor's or Google's text. The rest is marked as my reading.

## In short

- The four big trackers open on today's numbers. Each has a short, fixed set of sections, and keeps settings behind a profile picture, a gear or a ⋮ menu. None was seen with settings on the first screen.
- Android's guidance: a bottom bar for 3 to 5 main sections, whose positions never change; no drawer in new designs; settings grouped, with sub-screens from 15 up.
- So seven features that can each be switched off can't be seven tabs. Fixed sections, with the features inside them, fit the guidance.
- "Few colours" has good models: Lingo and Withings use one main accent on a plain background. Google and Samsung give each topic its own colour.

## The five apps

| | Sections | First screen, top to bottom | Settings |
|---|---|---|---|
| **Lingo** ([listing](https://play.google.com/store/apps/details?id=com.abbott.lingo.wellness)) | Bottom bar, 4 tabs with a + button in the middle: Today, Challenges, Discover, You (seen) | Current glucose and its chart; day picker; a message for the day (seen) | A gear on the You tab, beside Progress and Profile (seen) |
| **Google Health**, formerly Fitbit ([listing](https://play.google.com/store/apps/details?id=com.fitbit.FitbitMobile)) | Bottom bar, 4 tabs: Today, Fitness, Sleep, Health. [Only Today and Health](https://support.google.com/googlehealth/answer/14237011?hl=en) without a paired Fitbit or Pixel Watch (says) | Chosen numbers (one ring, three bars); a coach message; "Your day so far" (seen). [The numbers can be added, removed and reordered](https://support.google.com/googlehealth/answer/14237011?hl=en) (says) | [Profile picture, top right](https://support.google.com/googlehealth/answer/14237011?hl=en) (says) |
| **Samsung Health** ([listing](https://play.google.com/store/apps/details?id=com.sec.android.app.shealth)) | A row of 6 icons without words at the top of Home; the screens are titled Activity, Sleep, Vitals, Mindfulness and Nutrition, after a first one for favourites (seen). Also a [bottom bar with Together](https://www.samsung.com/us/support/answer/ANS10001382) (says) | A written message; the last workout; energy score with 7 days (seen). [Home can be edited, and its categories reordered](https://www.samsung.com/us/support/answer/ANS10001351) (says) | [⋮ menu, then Settings](https://www.samsung.com/us/support/answer/ANS10001390) (says) |
| **Withings** ([listing](https://play.google.com/store/apps/details?id=com.withings.wiscale2)) | Bottom bar, 3 tabs: Home, Achieve, Share (seen) | [Alerts, a + button, score cards, then the latest measurements with "My Focus" on top](https://support.withings.com/hc/en-us/articles/202455286-Withings-App-Home-tab) (says; the screenshot matches) | [Profile, then a gear](https://support.withings.com/hc/en-us/articles/360022391893-Withings-App-Android-Changing-the-units) (says). Devices have their own button on Home (seen) |
| **Medisafe**, medicine reminders ([listing](https://play.google.com/store/apps/details?id=com.medisafe.android.client)) | Tabs not seen. Its help names [Home and Medications](https://help-center.medisafe.com/en/articles/8103148-how-do-i-add-a-dose-of-my-med) and [Manage](https://help-center.medisafe.com/en/articles/8097988-how-can-i-change-my-home-screen-style) (says) | A week strip; then the day's doses in cards by time; a + button (seen) | [Manage > App Settings > General Settings](https://help-center.medisafe.com/en/articles/8097988-how-can-i-change-my-home-screen-style) (says, April 2025) |

What stands out:

- **What is due comes first only in the reminder app.** The trackers lead with a number or a message. Our settled order (due now, meals, numbers) joins the two; I saw no app that does exactly that.
- **One number, one small chart, one card.** Withings: name and time, big number, a word on the trend, a small line chart. Samsung: the same with bars for 7 days. Tapping for more is [stated by Google](https://support.google.com/googlehealth/answer/14237011?hl=en).
- **Logging has a fixed place**: a + in Lingo's bar, at the top of Withings' Home, floating in Medisafe.

### Colour (my reading of the screenshots)

No vendor text I found states a colour rule. These are counts by eye, not measurements.

| App | Colours, and what for |
|---|---|
| Lingo | White, near-black buttons. **Blue** for what is selected and most data, **purple** for some bars and numbers, red for a badge. A blue-purple picture only behind the main chart. |
| Withings | Off-white and black. **Blue** for most lines, links and buttons. Small topic icons in other colours; green for good, red for a problem, always beside a word on Home. |
| Medisafe | **Blue** for the frame and buttons, **coral** for the + button and medicine pages, green ticks, red for a warning. One picture is dated March 2020, so they may be old. |
| Google Health | One colour per topic: teal fitness, purple sleep, blue health; also green, orange and red for ratings. |
| Samsung Health | The most: tinted background, whole cards in red, blue or navy, and several colours within one chart. |

## What Android's guidance says

**Bottom bar** ([Material 3 guidelines](https://m3.material.io/components/navigation-bar/guidelines), [accessibility](https://m3.material.io/components/navigation-bar/accessibility))

- For 3 to 5 main pages, not for single tasks. With fewer than 3, use tabs instead.
- Destinations have fixed positions: don't scroll them or change their place.
- Each needs an icon and a label of 1 or 2 words. Don't remove labels, or shrink or cut them.
- Don't use several colours in the bar.
- **Large text:** the bar grows taller and labels may wrap. The whole label must stay visible up to 2x. (The guidelines page says not to wrap; the accessibility page allows it for scaled text.)

**Drawer**

- [No longer recommended](https://m3.material.io/components/navigation-drawer/overview) in the current version of Material 3 (Expressive), which points to an expanded navigation rail opened from a menu icon.
- The older advice was a drawer for [5 or more main sections](https://m3.material.io/components/navigation-drawer/guidelines), and not together with a bottom bar.
- Android's layout guide calls it [less ideal than the bar on phones](https://developer.android.com/design/ui/mobile/guides/layout-and-content/layout-and-nav-patterns), because people must reach for the top.

**Settings and grouped lists** ([Android settings guide](https://developer.android.com/design/ui/mobile/guides/patterns/settings), [Material 3 lists](https://m3.material.io/components/lists/guidelines))

- Settings are usually not a main section. Put them in the top bar, a menu or another section, last except for help and feedback.
- Settings hold what is rarely used. Frequent actions belong with their feature.
- Group them under headings. **From 15 settings, move related ones to a sub-screen**, titled exactly like the row that opens it.
- Show the current value under the label rather than an explanation. Labels may wrap.
- Be careful with a profile icon as the way to settings.

**Large text and colour**

- Android 14 and later goes up to [200% text, and apps should be tested there](https://developer.android.com/about/versions/14/features#non-linear-font-scaling).
- Things to tap: [at least 48 x 48 dp, larger is better](https://developer.android.com/guide/topics/ui/accessibility/apps). Contrast at least 4.5:1 for small text.
- [Don't tell things apart by colour alone](https://developer.android.com/guide/topics/ui/accessibility/principles#cues-other-than-color).
- Material's [colour roles](https://m3.material.io/styles/color/roles) allow a one-accent look: primary for the most important actions, secondary and tertiary for less. I found no maximum number of colours.

## What fits our app

What has to be arranged: seven features, each of which can be off (`Modules.kt`); on Full Home, today's numbers, 17 text links and up to five permission requests (`Home` in `MainActivity.kt`); on Simple Home, a More list of up to 21 rows (`SimpleHome.kt`). Both lists mix settings with places to look things up. If the settings alone come to 15 or more, the guidance asks for sub-screens, not only headings.

| Option | For | Against |
|---|---|---|
| **1. Home plus one grouped menu**, opened by one clearly named button; no bar | Closest to Simple Home, so both Homes share one menu. Nothing changes place when a feature goes off. Works at any text size | Everything beyond Home is two or three taps away. The menu mixes places visited often (medicines, blood pressure) with yearly settings, unless its groups separate them |
| **2. Bottom bar with 3 fixed sections**, such as today, my health records, and settings (names to be chosen) | What Lingo, Google and Withings do. Splits "look at" from "set up". Always visible. Three labels have room at 2x text | Takes height on every screen, more at large text. The middle section may be nearly empty with few features on. Simple Home either gets a bar too or works differently from Full |
| **3. Home plus a row of topics at the top** (Samsung) | Room for more than five; a topic can go when its feature is off | Samsung's row drops the words. With words it scrolls sideways at large text, hiding topics. A second level of navigation, on top of a menu for settings |
| **4. A tab per feature** | One place for all about a feature | Up to 7 or 8 tabs, against a limit of 5. Tabs would move or vanish as features change; fewer than 3 is also discouraged. (Google Health itself drops from 4 tabs to 2, so vendors do bend this) |
| **5. Drawer** | Room for everything | No longer recommended, and out of sight. No app here was seen using one |

Options 1 and 2 fit the guidance best; 4 and 5 go against it. They also combine: the menu of option 1 can be the last section of option 2, and the same menu can serve as Simple Home's More.

**On width** (my estimate, not a source): on a 360 dp wide phone, 3 tabs get 120 dp each and 5 get 72 dp. At 2x text an 8-letter word needs about 105 dp, so it fits among 3 but not among 5. Wireframes should check this.

Whichever is chosen:

- The groups in the menu should stay put, and make sense with only one or two rows left in them.
- Logging a meal needs its own fixed place, not a row in settings.
- Permission requests: I found nothing in these sources on where to put several at once. That stays open (#246).
- One accent, with red kept for problems and always with a word, is within what Lingo and Withings do.

## Not verified

- **The apps themselves.** Order and colours come from store pictures, for one made-up user, in light mode mostly. What a new user or one without a device sees may differ.
- **Samsung's bottom bar**: the pictures don't show it. Samsung's help confirms Home and Together; I couldn't confirm the current full list.
- **Medisafe's tabs**: named only piecemeal in its help. One of its store pictures is dated 2020.
- **Lingo's help pages** refuse automated reading. A search excerpt from them agrees with the pictures (settings icon on the You tab); I couldn't open the page.
- **How any of the five behaves at large text**: no vendor text found, not tested.
- **How many settings each app has**, and how they are grouped inside.
