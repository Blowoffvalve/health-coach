# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

This is a single-context repo: one `GLOSSARY.md` and one `docs/adr/` at the root.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root.
- **`docs/adr/`**: read ADRs that touch the area you're about to work in.

## Writing ADRs

Write one only if the decision passes all three tests:

1. **Hard to reverse:** changing it later costs a lot. A default, a formula or a page that could be added any day fails.
2. **Surprising without context:** someone reading the code would ask why.
3. **A real trade-off:** there were alternatives, and one was picked for a reason.

Any other decision goes, with its reason, in `server/README.md`, the code or its issue. So do rules and numbers, even when they follow from an ADR.

Write it in the session that settles the decision, in the format of the ADRs there: what was decided, when, the issue, why, and what was turned down. When a decision changes, edit its ADR and say what changed and when. Mark one "superseded by" when another ADR replaces it; delete one that turns out to fail the tests. Never renumber or reuse a number: a gap is fine.

Git tracks only `docs/adr/` and the files in `docs/agents/` that `.gitignore` names, and the repo is public. Keep out what `issue-tracker.md` keeps out of issues, and anything about the user's family.

## Retiring working files

`.claude/hooks/scratch-sweep.sh` runs when a session starts and asks for this once a week. The rules are in `~/.claude/docs/scratch-sweep.md`. They also cover the older grills, plans and reviews directly in `docs/`. `follow-ups.md`, `data-model.*`, `agents/` and `research/` are living documents, so leave them.

## File structure

```
/
├── GLOSSARY.md
├── docs/adr/
│   ├── 0000-example-decision.md
│   └── 0001-another-decision.md
└── server/
```

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

Most words don't belong in it. Add one only if someone who knows ordinary English and ordinary software would use it wrongly here. Say what it means in a sentence or two, and leave out:

- rules, numbers and reasons: they go in an ADR, `server/README.md` or the issue
- code details, such as table and route names
- what screens call it: that goes in `screen-wording.md`

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0007 (example decision), but worth reopening because…_
