# Words on screens

For anything people read: the app, web pages, notifications and spoken reminders. The terms are defined in `GLOSSARY.md`; this is what screens say instead.

## People

- Never show role names. Say "you", or the person's own name in that circle. Only the admin page may say "owner" and "caregiver".
- Owners and caregivers read about the admin only in the privacy notice, as "the admin", never by name.

## Terms

| In code and issues | On screens |
|---|---|
| Module | "feature" |
| Widget | "home screen", the phone's own |
| QR code for moving to a new phone | "the square" |
| Missed dose nobody has answered for | "not answered": it may still have been taken |
| Dose | the medicine's own unit, such as tablets, ml or puffs |
| Digest | may be "summary" |
| First up | "got up" |

## Plain wording

From the user's comments on the wireframes (2026-12-28). Would someone who has never seen the app understand the line on its own?

- "Today" and "yesterday", never the weekday or date for those two.
- One fact per line. Not "Last 7 days, to yesterday. Phone last heard from 4 min ago."
- Everyday phrases: "No alerts", not "Nothing needs you". "Mum’s phone last sent data 4 minutes ago", not "last heard from". "Some may be missing", not "there isn’t enough data for that day".
- If a sentence describes how numbers change or compare, show a chart instead.
- A button that puts a reminder off says "Remind me later", not "Not today" (the user, 2026-12-29). If it only comes back another day, it names the day: "Remind me tomorrow". Once tapped, it says when it comes back: "We’ll remind you this evening".
- A text that is stored and read later keeps the date, and the page names the day when it is opened (`medicines.stored_day` and `with_days`): a stored "yesterday" is wrong a day on.

## What to leave out

Also from the user's comments and answers (2026-12-23 to 2026-12-29).

- **Detail nobody needs to act.** The time where Mum is, without "6 hours ahead". No line about the doctor when a reading is removed.
- **Companies, countries and technology.** Not OpenAI, OpenRouter, Germany or Tailscale. Say "AI" and "the cloud", so changing a supplier changes no screen. Only the privacy notice names them.
- **Telling on people.** Say who is taking care of it, never who was told and didn't act: not "Ngozi was told an hour ago".
- **What the app can't know.** Not how near someone lives, nor a medicine's colour or shape, which differ by country. Compare steps with the same weekday: a church or market day isn't like the others.
- **Labels for people.** Not "elder", and not "family" for caregivers: the app doesn't know who is related.

## Exact words

- Keep the medical word when it's the one people meet elsewhere, and explain it: "Systolic (the upper number)", not "Upper number" alone.
- Never "There’s a reason for this" or "There was a reason" (the user, 2026-12-30): say what was done. "Leave these days out", "Left out", "Count these days again".
- Never tell the owner to go to another page (#279): "under Privacy", "in Budget settings". Link to it, and let going back return to where they were, or leave the page out. A caregiver's browser keeps a text that fits it: links to the owner's pages in the app are for the owner.
- A button does the thing or says what it does: "I’ll check if Mum is up", not "See the alert".
