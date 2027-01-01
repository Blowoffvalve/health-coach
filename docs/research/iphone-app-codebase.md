# What can the two apps share?

Research for [#314](https://github.com/Blowoffvalve/health-coach/issues/314), part of the map [#311](https://github.com/Blowoffvalve/health-coach/issues/311). Checked on 2026-12-31, against `main` at `66f6c33`. Nothing was built or installed: what follows comes from the makers' pages, their source code and this repo's code. "Inferred" marks what I concluded from them.

## Short answer

- **All three ways work on iPhone today,** and all three need Xcode. This project's Mac can run the newest one; it has only Apple's command line tools now.
- **Little of today's code carries over, whichever way is chosen.** The app has no caregiver screens, and no file of it compiles for iPhone as it is. Sharing pays off on the new screens, up to about 48 of them, not on the old ones.
- **Only Compose Multiplatform avoids building each screen twice.** Kotlin Multiplatform with SwiftUI screens shares the layer under the screens, which is thin here if the server sends finished words and numbers.
- **Compose's weak spot is very large text.** On iPhone it stops at 1.8 times the normal size, where Apple's own text goes to about 3.1 times. VoiceOver is supported.
- **Both Kotlin ways tie the Android app's build to JetBrains' supported versions.** This repo is already ahead of them for Gradle and the Android plugin.
- **Recommendation, for the owner to decide in [#318](https://github.com/Blowoffvalve/health-coach/issues/318):** Compose Multiplatform for the caregiver screens, if a trial of one screen passes first. If it fails, two separate apps.

## Comparison

| | Separate SwiftUI app | Kotlin Multiplatform, SwiftUI screens | Compose Multiplatform for both |
|---|---|---|---|
| **Screens built** | Twice | Twice | Once |
| **Shared** | The server's API, wireframes, wording | Also API client, data classes, rules | Also screens, theme, charts |
| **How settled on iPhone** | Apple's own | Stable. Swift export, the newer bridge to Swift, is Beta | Stable since 1.8.0 (May 2025); now 1.13.0 |
| **Large text** | All of Apple's sizes, with its text styles | The same | Follows the setting, but only up to 1.8 times |
| **VoiceOver** | Built in | Built in | Supported, mapped from Compose's semantics |
| **Charts** | Swift Charts, or drawn again | The same; the calculations can be shared | Today's Compose drawing can be reused |
| **Notifications** | Swift | Swift | Swift for the part that changes an alert before it shows; the rest in Swift or Kotlin |
| **App size** | Smallest | Adds Kotlin's runtime; no figure found | JetBrains says about 9 MB more than SwiftUI |
| **Change to the Android app** | None | New shared module, other libraries for time, JSON and HTTP | The same, and caregiver screens live in that module |
| **Claude, from a command line** | `xcodebuild`, simulator | The same, plus Gradle | The same; most screen work can be tried on Android first |
| **Xcode** | 26 or later to upload; 27.3 is the newest | 27.0 is the version listed for Kotlin 2.5.0 | The same |
| **macOS** | 26.6 or later for Xcode 27 | The same, on Apple silicon | The same |
| **Oldest iPhone system** | iOS 15 with Xcode 27; 16 for Swift Charts | iOS 15; 18 with Swift export | iOS 15 with Xcode 27 (Compose itself: 14) |

Sources are in the sections below.

## What today's Android app could give

Counted in `android/coach/src/main/java/coach/app` at `66f6c33`: 57 files, 11,631 lines.

| Group | Size | What it means |
|---|---|---|
| Imports `android.*` or `androidx.*` (Compose included) | 44 files | Needs Android or a Compose library |
| Imports neither | 13 files, 2,528 lines | Plain Kotlin, but every one uses `java.*` or `org.json`, which Kotlin for iPhone doesn't have |

**What a caregiver's app could reuse:**

- **The chart code,** the best candidate. `Charts.kt` (447 lines) works out the lines, gaps and the words read aloud, with `java.time` and `org.json` ([imports](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/src/main/java/coach/app/Charts.kt#L3-L16)). `ChartViews.kt` (297 lines) draws them on Compose's `Canvas`, and its only import from outside Compose and Kotlin is `java.time.Instant` ([imports](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/src/main/java/coach/app/ChartViews.kt#L3-L60)). Each chart already has its words for a screen reader ([line 161](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/src/main/java/coach/app/ChartViews.kt#L161)).
- **The theme.** `Theme.kt` (74 lines) has no Android import.
- **The way of calling the server,** about 30 lines at the end of `CoachApi.kt`, written on Java's `HttpURLConnection` ([lines 671 to 703](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/src/main/java/coach/app/CoachApi.kt#L671-L703)). The other 670 lines are about the owner's own data: meals, weight, pairing, moving phones.

**What stays on Android:** reading Health Connect, medicine alarms, the home screen widget, the background connection, uploads and the app's own updates. They are in the [manifest](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/src/main/AndroidManifest.xml). Caregivers need none of them, except some way to get alerts (#313).

**The owner's charts can't be taken over whole.** Their data comes from Health Connect on the phone ([ChartScreens.kt, lines 95 to 99](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/src/main/java/coach/app/ChartScreens.kt#L95-L99)); a caregiver's has to come from the server.

**`FeaturesScreen.kt` doesn't help.** It is a browser view for the server's pages, tied to Android's `WebView`, and the map rules such pages out.

**The server can carry much of the sharing, in any of the three ways.** It already works out a caregiver's days, usual values and sentences in Python ([overview.py](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/server/coach/overview.py#L27-L46), and each chart's words in [tile_pages.py](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/server/coach/tile_pages.py#L44-L62)). If the new API sends those, the apps hold few rules, and a correction reaches both phones without an app update. Inferred: this also leaves little for the middle option to share.

## 1. A separate SwiftUI app

- **Large text:** system fonts support Dynamic Type by themselves ([Apple, Typography](https://developer.apple.com/design/human-interface-guidelines/typography)). Body text goes from 17 points to 53 at the largest accessibility size, about 3.1 times (same page). The layout still has to cope with it.
- **Charts:** Swift Charts is part of iOS from version 16 and "supports localization and accessibility features" ([Apple, Swift Charts](https://developer.apple.com/documentation/charts)). Apple also offers [audio graphs](https://developer.apple.com/documentation/accessibility/representing-chart-data-as-an-audio-graph), which play a chart as sound. Whether Swift Charts can draw this app's grey gaps and draggable marker as they look on Android wasn't tried; drawing by hand is the fallback.
- **The existing app:** nothing changes, and neither does its build.
- **The cost:** every caregiver screen is written, reviewed and looked at twice, in two languages, and each later change too. Nothing but tests and review keeps the two alike.

## 2. Kotlin Multiplatform with SwiftUI screens

- **How settled:** the core is Stable on iOS ([JetBrains, stability](https://kotlinlang.org/docs/multiplatform/supported-platforms.html)). Google "officially" supports it for sharing business logic between Android and iOS ([Google](https://developer.android.com/kotlin/multiplatform)).
- **The bridge to Swift:** the established one goes through Objective-C. The newer Swift export is Beta and needs iOS 18 ([JetBrains, Swift export](https://kotlinlang.org/docs/native-swift-export.html)).
- **Large text, VoiceOver, charts:** as in a SwiftUI app, because the screens are one.
- **The cost:** both the double screens of option 1 and the build changes of option 3.

## 3. Compose Multiplatform for both

- **How settled:** Stable on iOS, which JetBrains defines as usable "even in the most conservative of scenarios" ([stability](https://kotlinlang.org/docs/multiplatform/supported-platforms.html)). Version 1.13.0 came out on 2026-12-01 ([releases](https://github.com/JetBrains/compose-multiplatform/releases)) and matches Jetpack Compose 1.13.0 ([versions](https://kotlinlang.org/docs/multiplatform/compose-compatibility-and-versioning.html)).
- **On Android nothing is swapped out:** the Android side uses Google's own Compose artifacts ([JetBrains](https://kotlinlang.org/docs/multiplatform/compose-multiplatform-and-jetpack-compose.html)).
- **Look:** everything is drawn on a canvas, so it stays the same when iOS changes ([FAQ](https://kotlinlang.org/docs/multiplatform/faq.html)). It won't look like Apple's own apps unless it is made to. Scrolling follows the platform, and back gestures work ([platform differences](https://kotlinlang.org/docs/multiplatform/compose-platform-specifics.html)).
- **VoiceOver:** Compose's semantics are mapped to iOS's accessibility objects, for most Material screens automatically. Test tags reach Apple's UI tests ([accessibility](https://kotlinlang.org/docs/multiplatform/compose-ios-accessibility.html)). High contrast needs a palette of its own (same page).
- **Single screens can be SwiftUI,** inside Compose or around it ([SwiftUI integration](https://kotlinlang.org/docs/multiplatform/compose-swiftui-integration.html)). So the choice isn't all or nothing.

### The limit on large text

JetBrains' documentation doesn't mention it; its source does. In [FontScale.ios.kt of 1.13.0](https://github.com/JetBrains/compose-multiplatform-core/blob/v1.13.0/compose/ui/ui/src/iosMain/kotlin/androidx/compose/ui/scene/FontScale.ios.kt), each iPhone text size becomes one factor for all text. A comment there says the accessibility sizes "don't match" iOS's own.

| iPhone setting | Compose | Apple's body text |
|---|---|---|
| Default | 1.0 | 17 points |
| First accessibility size | 1.4 | 28 points (1.6 times) |
| Third | 1.6 | 40 points (2.4 times) |
| Largest | 1.8 | 53 points (3.1 times) |

For comparison, this project checks its Android screens at 1.5 ([app.py, line 44](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/.claude/skills/verify-coach-app/app.py#L44)). Inferred: an app can set a larger factor itself through `LocalDensity`, from the iPhone's setting. I found no JetBrains page that recommends it, and it wasn't tried.

## Notifications

- **Changing an alert before it shows** takes a notification service extension, a separate bundle inside the app ([Apple](https://developer.apple.com/documentation/usernotifications/modifying-content-in-newly-delivered-notifications)). Inferred: a small Swift one is the simplest in all three ways.
- **Permission and opening the right screen** use Apple's system frameworks, which Kotlin can also call ([Objective-C interop](https://kotlinlang.org/docs/native-objc-interop.html)). Pure Swift modules can't be called from Kotlin yet (same page).
- **The choice of codebase therefore doesn't decide how alerts arrive.** #313 covers that.

## App size

- JetBrains' announcement of 1.8.0 gives [about 9 MB more than the same SwiftUI app](https://blog.jetbrains.com/kotlin/2025/05/compose-multiplatform-1-8-0-released-compose-multiplatform-for-ios-is-stable-and-production-ready/). That page refused my request, so the figure comes from a search engine's summary of it. It is also 19 months old.
- I found no maker's figure for the middle option, and no recent independent measurement.
- Inferred: a few megabytes don't matter for a small group of caregivers.

## What changes in the existing app's build

For both Kotlin options, not for a separate SwiftUI app.

- **A new module.** The Android app's plugin can't be combined with the multiplatform one: Google says to keep the application in a module of its own ([Google](https://developer.android.com/kotlin/multiplatform/plugin)). `:coach` already is one, so it would stay, and a shared library would come beside it. The library has no build types and no `BuildConfig` (same page).
- **Other libraries in the shared code:** `java.time`, `org.json` and `HttpURLConnection` have to go there. The usual replacements are `kotlinx-datetime`, which is [marked Beta](https://github.com/Kotlin/kotlinx-datetime) and leaves out the names of months and days, `kotlinx.serialization` and Ktor. Owner code that isn't shared can stay as it is.
- **Versions have to wait for JetBrains.** The [compatibility guide](https://kotlinlang.org/docs/multiplatform/multiplatform-compatibility-guide.html) lists for Kotlin 2.5.0:

| | Listed up to | This repo | |
|---|---|---|---|
| Gradle | 9.8.1 | [9.9.3](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/gradle/wrapper/gradle-wrapper.properties#L3) | ahead |
| Android Gradle plugin | 9.4.1 | [9.5.3](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/build.gradle.kts#L2) | ahead |
| Xcode | 27.0 | none; 27.3 is the newest | would be ahead |

Being ahead doesn't mean that it fails; it means it isn't covered. For Xcode, JetBrains says a newer one than recommended "might break some Kotlin features", mostly the import of third-party native libraries ([source](https://kotlinlang.org/docs/native-lib-import-stability.html)). The safe way is to go back to Gradle 9.8.1 and plugin 9.4.1, and install Xcode 27.0.

Compose 1.13.0 also needs Android `compileSdk` 37.1 ([what's new](https://kotlinlang.org/docs/multiplatform/whats-new-compose-113.html)), which [this repo has](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/android/coach/build.gradle.kts#L11).

## Xcode and macOS

- **Every way needs Xcode.** JetBrains says so for [building](https://kotlinlang.org/docs/multiplatform/quickstart.html) and for [tests on iPhone's simulator](https://kotlinlang.org/docs/multiplatform/multiplatform-run-tests.html). Apple's command line tools on this Mac have Swift 6.4.4, but no iPhone SDK, no `xcodebuild` and no simulator.
- **Xcode 27 to 27.3 need macOS 26.6 or later** ([Apple](https://developer.apple.com/support/xcode/)). This Mac has 27.3.1. They build for iOS 15 and later, and simulate iOS 17 and later.
- **Uploads to Apple** need Xcode 26 or later with the iOS 26 SDK, since 2026-04-28 ([Apple](https://developer.apple.com/news/upcoming-requirements/)). Inferred from the earlier dates on that page: the minimum goes up about once a year, so somebody has to update Xcode yearly.
- **Kotlin for Apple** builds only on Apple silicon since 2.5.0 ([what's new](https://kotlinlang.org/docs/whatsnew25.html)). This Mac has it.

## What Claude can build and test from a command line

**The same in all three ways, once Xcode is there:**

- Build and test with [`xcodebuild test`](https://developer.apple.com/documentation/xcode/running-tests-and-interpreting-results), and get simulators with [`xcodebuild -downloadPlatform iOS`](https://developer.apple.com/documentation/xcode/downloading-and-installing-additional-xcode-components).
- Let Apple's UI tests tap through the app and [audit each screen](https://developer.apple.com/documentation/xcuiautomation/xcuiaccessibilityaudittype) for clipped text, contrast, text size and touch areas (iOS 17 and later). JetBrains documents the same audit for Compose screens.
- Let Claude tap and take screenshots itself. [Xcode 27's release notes](https://developer.apple.com/documentation/xcode-release-notes/xcode-27-release-notes) say that agents can start simulators, touch and capture the screen. Normally the project has to be [open in Xcode](https://developer.apple.com/documentation/xcode/giving-external-agents-access-to-xcode). The release notes describe a preview that runs without that, switched on with `sudo`, and call it early.

**Where they differ:**

- **SwiftUI** has the shortest chain: one tool and one language. Xcode's previews for agents are made for it.
- **The Kotlin ways** run Gradle inside Xcode's build, with Xcode's script sandbox turned off ([direct integration](https://kotlinlang.org/docs/multiplatform/multiplatform-direct-integration.html)). Release builds for iPhone take "an order of magnitude more time than debug" ones ([compile times](https://kotlinlang.org/docs/native-improving-compilation-time.html)).
- **Compose** screens can be tried in the Android emulators that the project already uses, before the iPhone's turn. One UI test can run on both phones with `./gradlew :shared:iosSimulatorArm64Test`, but that test API is still Experimental ([JetBrains](https://kotlinlang.org/docs/multiplatform/compose-test.html)). Each screen still has to be looked at on iPhone.

**The factory needs work in every case:**

- Its screen check knows only Android emulators ([factory/README.md](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/factory/README.md)).
- Its rules for what needs the owner's yes name only `android/` paths ([factory.py, from line 93](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/factory/factory.py#L93)), and so does the hook that asks for a screen check ([app-check.py, line 26](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/.claude/hooks/app-check.py#L26)). An iPhone folder, or a shared one outside `android/`, would slip past both until they are added.
- CI runs the app's tests on Linux ([ci.yml, line 71](https://github.com/Blowoffvalve/health-coach/blob/66f6c33/.github/workflows/ci.yml#L71)). iPhone tests need a Mac: GitHub has the label `xcode-27`, free for public repositories ([GitHub](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)), with Xcode 27.0 to 27.3 on it ([image](https://github.com/actions/runner-images/blob/main/images/macos/xcode-27-arm64-Readme.md)).

**What no simulator settles (inferred):** how VoiceOver feels in the hand, and whether an alert sounds on a locked phone. Those need an iPhone.

## What I couldn't confirm

- That this repo's Gradle 9.9.3 and Android plugin 9.5.3, or Xcode 27.3, work with Kotlin 2.5.0. Nothing was built.
- How good VoiceOver is on real Compose screens. JetBrains describes what is supported, not what goes wrong, and I didn't get a list of open bugs.
- That raising Compose's text factor above 1.8 works well on iPhone.
- App size today, for either Kotlin option.
- How long iPhone builds and screen checks take on this Mac.
- Whether the Xcode tools without an open project are still a preview in 27.3, and whether they work with the factory's sessions.

## What this means for "One codebase for both apps, or two?" (#318)

**Facts**

- Every caregiver screen is new on both phones, so nothing has to be converted to share screens.
- The map wants the same for a caregiver on both phones. One set of screens gives that by itself; two sets need checking for it at every change.
- The middle option costs the most parts for the least sharing: two sets of screens and a shared module.
- The two Kotlin options start with the same module. Going from Compose to SwiftUI screens later keeps the shared logic and loses the iPhone use of the screens.
- Option 1 leaves the owners' app and its build alone. The Kotlin options put owners' updates and the iPhone app on one set of versions.

**Options**

1. **Two apps:** SwiftUI on iPhone, Compose on Android, and a server that sends finished words and numbers. Best for large text and an iPhone feel, and no risk to the Android app. Costs every screen twice, for good.
2. **Shared logic, SwiftUI screens.** Makes sense only if the apps get much logic of their own, such as working without a connection.
3. **Shared screens with Compose.** Each screen is written once. Costs a stricter choice of versions, a look that isn't Apple's, and work on very large text.

**Recommendation (the decision is the owner's): option 3, after a trial.** With up to about 48 screens, one reviewer and a look of the project's own, writing each screen once outweighs the rest. The trial is one real screen, an open alert with a chart, before the others are built. It passes if:

- it can be read and used at the iPhone's largest text size;
- it can be used with VoiceOver, on a real iPhone;
- Claude can build it, test it and take its pictures without anyone opening Xcode;
- the owners' app still builds and passes its tests with the versions JetBrains lists.

If the large text or VoiceOver fails and can't be put right, take option 1. Whichever is chosen, let the server send finished words and numbers: it makes both apps smaller and keeps the way back cheap.
