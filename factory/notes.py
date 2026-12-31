"""What the factory's threads tell each other on a PR: a comment for people, with a hidden last line that says which thread wrote it.

The app-validate thread's comments have a last line of their own, in screens.py. The implement thread's first note is the last line of
the PR's own text.
"""
import json
import re

MARK = re.compile(r"<!-- factory: (\S+)(?: (.*))? -->")


def mark(thread, **data):
    """The hidden line. Without angle brackets inside, so that nothing in it can end it early."""
    return f"<!-- factory: {thread} {json.dumps(data).replace('<', chr(92) + 'u003c').replace('>', chr(92) + 'u003e')} -->"


def split(body):
    """A text without its hidden last line, who wrote that ("" if there is none) and what it holds."""
    body = body.strip().replace("\r\n", "\n")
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
