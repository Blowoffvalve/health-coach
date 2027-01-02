# The iPhone and Android apps are built separately

Decided 2027-01-01 (#318). Changed 2027-01-02 (#400): a check notices when one app is left behind.

The iPhone app is written in SwiftUI, Apple's own tools. The Android app stays as it is, in Kotlin with Compose, and caregiver mode is built in it. They share the server, the wireframes and the wording, but no code.

The iPhone app looks like Coach, not like Apple's own apps, so one wireframe covers both phones unless something has to differ. Text follows the size set on the iPhone. Screens are designed and checked at the normal size and at the first accessibility size, about 1.6 times as large. Above that a screen may look clumsy, but it still scrolls and its buttons work.

Turned down:

- **Shared screens with Compose Multiplatform.** Each caregiver screen would be written once. But its text on an iPhone stops at 1.8 times the normal size, where Apple's goes to about 3.1, and the owners' Android app would have to wait for JetBrains to support each new version of its build tools.
- **Shared code under SwiftUI screens.** It still means building every screen twice, and little would be left to share.

## Consequences

- Every caregiver screen is written, reviewed and checked twice, and so is each later change. Once both apps have a screen, a change to it is one issue and one PR for both. A new screen is an issue for each phone, and the two are linked.
- A list in the repository says which file in each app draws which wireframe. A PR that changes such a screen in one app only is stopped, unless it names the issue for the other app or gives a reason. The price is a list to keep up, and some PRs stopped for nothing.
- The Android app's build doesn't change.
