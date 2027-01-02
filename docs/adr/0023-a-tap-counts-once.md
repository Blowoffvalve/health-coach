# A tap counts once, and the app says only what the server confirmed

Decided 2027-01-01 (#365). Not built yet.

When someone changes something in an app, the connection can break after the server got it and before the phone hears back. So the phone gives every tap and every form a number, and sends it along. The server keeps the number with its answer, and answers a repeat without doing it again. This holds for every change, also the next one somebody adds.

- **The button waits.** "You're checking" shows only once the server has said so. If the phone never reached the server, the app says that nobody has been told. If it did and got no answer, the app says that it isn't confirmed yet, and keeps asking the server whether the tap arrived.
- **The app only asks.** It never sends a tap again by itself: a late "I'll check" would let someone think that the others knew (#337). A number the server says hasn't arrived is refused if it still comes in later. Otherwise the phone could say that nobody was told, and be wrong a second later.
- **A corrected form replaces the first.** If someone changes what they typed and taps Save again while the first wasn't confirmed, the second counts in place of the first: 28 tablets, not 30 and not 58. If others have built on the first since, such as by counting the tablets, theirs stays and the person is told.

Turned down:

- **One message for every tap that fails.** It is simpler, but would say "Nobody has been told" while the others read that someone is checking, and don't call.
- **Refusing the corrected form,** and sending the person to correct it on another page. It was recommended, as it works the same for every change, but it isn't what the person means.
- **Counting both.** The warning before a medicine runs out would come weeks too late.

## Consequences

- Each kind of change that adds something (tablets bought, a medicine, a lab report, an invitation, a blood pressure) needs its own way to be replaced. Switches, times and the target don't: the last one saved counts.
- A very high blood pressure that is corrected has alerted people already. The alert ends, and those who were alerted are told what the reading was. If it is still very high, the alert stays with the new numbers.
- The web pages have no such numbers. They only stop a second tap on the same button.
