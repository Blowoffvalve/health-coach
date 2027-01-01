"""What the factory writes on GitHub: a comment for people, with a hidden last line that says which thread wrote it. On a PR that is how
the threads tell each other things. On an issue it is how the owner's answers are told from the factory's own words.

The app-validate thread's comments have a last line of their own, in screens.py. The implement thread's first note is the last line of
the PR's own text.
"""
import datetime as dt
import hashlib
import json
import re

MARK = re.compile(r"<!-- factory: (\S+)(?: (.*))? -->")


def mark(thread, **data):
    """The hidden line. Without angle brackets inside, so that nothing in it can end it early."""
    return f"<!-- factory: {thread} {json.dumps(data).replace('<', chr(92) + 'u003c').replace('>', chr(92) + 'u003e')} -->"


def split(body):
    """A text without its hidden last line, who wrote that ("" if there is none) and what it holds."""
    body = body.strip().replace("\r\n", "\n")
    if body.startswith("## Evals\n"):  # by .claude/hooks/eval-check.py, from the owner's account
        return body, "evals", {}
    text, _, last = body.rpartition("\n")
    found = MARK.fullmatch(last.strip())
    if not found:
        return body, "", {}
    try:
        data = json.loads(found[2] or "{}")
    except ValueError:  # app-validate's and older ones hold plain words
        data = {}
    return text.strip(), found[1], data if isinstance(data, dict) else {}


def read(comments, owner):
    """The factory's notes and the owner's own words, in order: {id, by, text, data}, `by` is "" for the owner. Others don't count."""
    found = []
    for one in comments:
        if one["author"]["login"].lower() == owner.lower():
            text, by, data = split(one["body"])
            found.append({"id": one["id"], "by": by, "text": text, "data": data})
    return found


# How the factory's comments on an issue began before they had a hidden line.
UNMARKED = re.compile(r"The factory needs you\.|The owner answered:\n|Merged in #\d+ and live\.")


def digest(title, body):
    """Tells one question from another, also one with the same title."""
    return hashlib.sha256(f"{title}\n{body}".encode()).hexdigest()[:16]


def when(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def replies(comments, owner):
    """The last question on an issue, as its hidden line's data (None: there is none), and what the owner wrote since: {text, at, changed}.
    `comments` as GitHub's API gives them. A question from before the hidden line has empty data. Others don't count."""
    asked, said = None, []
    for one in comments:
        if one["user"]["login"].lower() != owner.lower():
            continue
        text, by, data = split(one["body"])
        if by == "asks" or (not by and text.startswith("The factory needs you.")):
            asked, said = data, []
        elif asked is not None and text and not by and not UNMARKED.match(text):
            said.append({"text": text, "at": when(one["created_at"]), "changed": when(one["updated_at"])})
    return asked, said
