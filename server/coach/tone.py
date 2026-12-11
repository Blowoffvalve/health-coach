"""The tone check every outgoing message passes, templated or model-written.

Every message is a plan for the next meal or action: never "stop eating", never restriction or skipping meals, never
shame. Phrasing with a kinder equivalent is rewritten; anything else on the banned list fails the check, and the
message is not sent as written.
"""
import re

# (pattern, replacement): judging words with a neutral equivalent.
REWRITES = [
    (re.compile(r"\bover (?:your |the |today's )?budget\b", re.I), "past today's budget"),
    (re.compile(r"\bcheat (meal|day|snack)s?\b", re.I), lambda m: {"day": "day off"}.get(m[1].lower(), m[1])),
    (re.compile(r"\bjunk food\b", re.I), "snacks"),
]

# Restriction, "you ate too much", and shame. No safe rewrite: the message fails.
BANNED = re.compile("|".join([
    r"\b(?:stop|quit) eating\b",
    r"\b(?:don't|dont|do not|never) eat\b",
    r"\bno more (?:food|eating|snacks?|carbs?|sugar)\b",
    r"\b(?:ate|eaten|eating|eat) (?:too much|way too)\b",
    r"\bover-?(?:ate|eat|eats|eating|eaten|indulg\w*)\b",
    r"\bbinge\w*",
    r"\bskip(?:ping)? (?:your |the |a |this |tonight's |today's )?(?:next )?(?:meal|breakfast|lunch|dinner|supper)s?\b",
    r"\bguilt\w*",
    r"\bashamed\b",
    r"\bshame\w*",
    r"\bdisgust\w*",
    r"\blazy\b",
    r"\bwillpower\b",
    r"\b(?:you|you've|you have) (?:failed|blew)\b",
    r"\bfailure\b",
    r"\bbad (?:choices?|foods?|days?|meals?|eating|habits?)\b",
    r"\bnaughty\b",
    r"\bpig(?:ged)? out\b",
    r"\bgluttony\b",
    r"\bcheat(?:ed|ing) on\b",
]), re.I)


def clean(text: str) -> str | None:
    """`text` with judging words rewritten, or None if it fails the tone check."""
    text = text.replace("’", "'").replace("‘", "'")
    for pattern, replacement in REWRITES:
        text = pattern.sub(replacement, text)
    return None if BANNED.search(text) else text
