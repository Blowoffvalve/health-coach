# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker (GitHub labels on Blowoffvalve/health-coach).

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.

## Labels the factory uses

`factory/` builds, reviews and merges `ready-for-agent` issues by itself (ADR 0012), so set that label only on an issue that may go live that way. Record blockers as GitHub dependencies: it doesn't read them from the text.

Before you set `ready-for-agent`, check the issue against "Size: one build each" in `docs/agents/issue-tracker.md`, and split it first if it is too large.

| Label | Meaning |
|---|---|
| `in-progress` | The factory is building it. Don't start it by hand |
| `urgent` | Goes first, merges at any hour, and its app build reaches every phone once the user says it works. Only the user sets it |
| `built` | Live and closed; a check on a phone is still left. Goes once that is answered, and doesn't block other issues |
