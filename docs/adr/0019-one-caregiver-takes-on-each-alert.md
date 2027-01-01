# One caregiver takes on each alert, and the others see who

Decided 2026-12-30. Built this way since #56; now the rule for every alert to caregivers.

An owner can have several caregivers, and an alert reaches more than one of them. Without a named person, either everyone calls the owner or each thinks that someone else has. So a caregiver can claim any alert: one tap says "I'll check" or "I'll reach out", and from then on the others see who is talking to the owner, and later how it went. Claiming is the alert's main button.

## Consequences

- One person at a time. They can hand it back, and a claim that goes quiet runs out after a while, which each kind of alert sets, so an alert is never stuck with someone who forgot. For most kinds that tells everyone again; for an offline phone only the one who claimed it is reminded, and then the page says that nobody is reaching out.
- The server keeps the claim, because every caregiver's page has to show the same name.
- A new kind of alert comes with its claim button and its answers for how it went. The one for a phone that has been offline for 24 hours (#179) was the first since.
- Pages say who has taken it on, never who was told and didn't.

Turned down: messages that only inform, and leave it to the caregivers to agree among themselves who calls.
