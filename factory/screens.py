"""What the app-validate thread asks of its session, and how it shows the pictures on a PR. The rest is in factory.py."""
import json
import pathlib
import re

import notes

DRIVER = ".claude/skills/verify-coach-app/app.py"
PICTURES = "reports/verify/app"
MARKED = re.compile(r"-marked-\d+\.png$")  # as the driver names them
MOST = 16  # pictures on a PR: more, and nobody looks at them
TEXTS = {"type": "array", "items": {"type": "string"}}
CAPTION_WORDS = 10
SIZES = {"normal": "normal text", "large": "large text", "both": "normal and large text", "": ""}
PROBLEMS = {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["picture", "caption", "screen", "size", "wrong"],
    "properties": {"picture": {"type": "string"}, "caption": {"type": "string"}, "screen": {"type": "string"},
                   "size": {"enum": list(SIZES)}, "wrong": {"type": "string"}}}}
LOOKED = {"type": "object", "additionalProperties": False, "required": ["verdict", "problems", "not_checked", "pictures"],
          "properties": {"verdict": {"enum": ["pass", "fix", "could_not_look"]}, "problems": PROBLEMS, "not_checked": TEXTS,
                         "pictures": {"type": "array", "items": {
                             "type": "object", "additionalProperties": False, "required": ["file", "shows"],
                             "properties": {"file": {"type": "string"}, "shows": {"type": "string"}}}}}}


def prompt(files, minutes):
    listed = "\n".join(f"- {file}" for file in files)
    return f"""Look at the coach app's screens in this checkout, which holds a pull request. Another agent changed what the app shows:

{listed}

Follow .claude/agents/app-verifier.md here, and .claude/skills/verify-coach-app/SKILL.md, which it uses. Change no file in the checkout,
commit nothing and start no other agent. Drive the app only with {DRIVER}: it runs emulators of its own, and this session may use
it. `adb` itself, any phone, and emulators you didn't start stay out of bounds. android/local.properties holds only the SDK's place, on
purpose: don't run `task setup`. Run a command that takes over 2 minutes in the background, and wait for it to end before you answer.

You have {minutes} minutes. Then this session is ended, and what you found is lost. Note the time with `date` now, and answer within
{minutes - 10} minutes. So look first at every screen this changes, at both sizes, and only then at rare states that take long to set up.
What you don't reach goes in `not_checked`. If that is a whole screen this changes, the answer isn't "pass" but "could_not_look".

Answer:
- "pass": nothing is wrong in what this change does to the screens, and you recorded the pass as the agent's file says.
- "fix": `problems` lists what must be fixed first. Leave out what was so before.
- "could_not_look": the emulators, the build or the server didn't work, though not because of this change. `problems` says what failed.
If the change itself keeps the app from building or starting, that is "fix".

Each of the `problems` is shown to the owner as a picture, not described:
- `picture`: the file name of its own marked picture, which `{DRIVER} mark` makes: see the agent's file. Every problem that shows on a screen
  has one. Empty only if there is nothing to see, for example because the app didn't build or start.
- `caption`: what is wrong in a few plain words, at most {CAPTION_WORDS}. Without a picture: what failed, in one line.
- `screen`, `size` and `wrong`: for the builder, who fixes it from these and the picture. Say in `wrong` exactly what is wrong and where.
  `screen` and `size` are empty if it is about no screen.

`pictures`: the others, at most {MOST} from {PICTURES}, by file name, for the owner, who decides from them whether to merge. Take the ones that show
what changed, at normal and at large text, in the order to look at them, and leave out those of `problems`. `shows` says in a few plain words what to
look at. `not_checked` lists, briefly, what needs a real phone or that you couldn't reach.
Your whole answer and the pictures become public: only made-up data, no addresses."""


def failed(why):
    """A problem that shows on no screen."""
    return {"picture": "", "caption": why, "screen": "", "size": "", "wrong": why}


def there(file, folder):
    """The name of a picture that exists, or "". A name is only a name: nothing outside the folder."""
    name = file.rsplit("/", 1)[-1]
    return name if re.fullmatch(r"[\w-]+\.png", name) and (pathlib.Path(folder) / name).is_file() else ""


def to_redo(look, folder):
    """What to ask the session again, because the owner couldn't see a problem from its answer. Empty if nothing."""
    wrong = []
    for problem in look["problems"]:
        name = there(problem["picture"], folder)
        if (problem["screen"] or problem["picture"]) and not MARKED.search(name):
            wrong.append(f"- It has no marked picture: {problem['wrong']}")
        if name and len(problem["caption"].split()) > CAPTION_WORDS:
            wrong.append(f"- Its caption has more than {CAPTION_WORDS} words: {problem['caption']}")
    if not wrong:
        return ""
    return ("The owner sees each problem as a marked picture with a short caption, and these can't be shown like that:\n\n" + "\n".join(wrong)
            + f"\n\nPut that right, with `{DRIVER} mark` for a picture, and give the same answer again. The emulators may still run: stop them "
            "when you're done. Leave `picture`, `screen` and `size` empty only if there is nothing to see on a screen.")


def captions(pairs):
    """Each picture once, by its name or address. One that shows two problems has both captions."""
    found = {}
    for picture, caption in pairs:
        found[picture] = f"{found[picture]}; {caption}" if picture in found else caption
    return found


def chosen(look, folder):
    """The pictures it named that exist, each once, with their captions: those of the problems, and the others."""
    wrong, others = captions((name, p["caption"]) for p in look["problems"] if (name := there(p["picture"], folder))), {}
    for picture in look["pictures"]:
        if (name := there(picture["file"], folder)) and name not in wrong:
            others.setdefault(name, picture["shows"])
    return wrong, dict(list(others.items())[:max(0, MOST - len(wrong))])


def one_line(text):
    """Safe inside a table and an attribute."""
    return re.sub(r"\s+", " ", text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|").replace('"', "&quot;")


def table(pictures):
    """Pictures side by side, each with its caption. `pictures`: address and caption."""
    cells = [f'<img width="260" alt="{one_line(shows)}" src="{address}"><br>{one_line(shows)}' for address, shows in pictures]
    rows = [cells[i:i + 3] + [""] * (3 - len(cells[i:i + 3])) for i in range(0, len(cells), 3)]
    return "| | | |\n|---|---|---|\n" + "\n".join(f"| {' | '.join(row)} |" for row in rows)


def unseen(problems):
    """Those without a picture, a line each."""
    return "\n".join(f"- No picture: {one_line(p['caption'])}" for p in problems)


# The last line of the factory's own comments, which GitHub doesn't show: who wrote it and, from the validator, on which commit
# and what the builder needs to fix each problem: people see the pictures instead.
FROM_BUILDER = "<!-- factory: builder -->"
FROM_VALIDATOR = re.compile(r"<!-- factory: validator (\w+) (pass|fix|could_not_look)(?: (\{.*\}))? -->")


def read(comments, owner, repo):
    """What the PR's comments say: the validator's last report, and what the owner wrote, in all and (`since`) after that report.
    Others can comment too: they don't count."""
    report, owners = None, []
    for one in comments:
        if one["author"]["login"].lower() != owner.lower():
            continue
        body = one["body"].strip().replace("\r\n", "\n")
        text, _, last = body.rpartition("\n")
        if marked := FROM_VALIDATOR.fullmatch(last.strip()):
            pictures = re.findall(rf'<img width="\d+" alt="([^"]*)" src="https://raw\.githubusercontent\.com/{re.escape(repo)}/(\w+)/([\w/-]+\.png)">', text)
            address = {path.rsplit("/", 1)[1]: f"https://raw.githubusercontent.com/{repo}/{commit}/{path}" for _, commit, path in pictures}
            problems = json.loads(marked[3] or "{}").get("problems", [])  # none in a report from before they had pictures
            report = {"id": one["id"], "head": marked[1], "verdict": marked[2], "pictures": pictures,
                      "problems": [p | {"address": address.get(p["picture"], "")} for p in problems], "since": [], "last": 0,
                      "says": re.sub(r"\n{3,}", "\n\n", re.sub(r"^(\|.*|The other pictures:)$", "", text, flags=re.M)).strip()}
        elif not notes.split(body)[1]:  # no other thread of the factory
            owners.append(body)
            if report:
                report["since"].append(body)
                report["last"] = notes.when(one["createdAt"])
    return report, owners


def fixed(points):
    """The builder's reply to whoever sent the work back."""
    return "## Fixed\n\n" + "\n".join(f"- {p}" for p in points) + "\n\nIt is reviewed again.\n\n" + FROM_BUILDER


def for_builder(problems, files):
    """Each problem in words, with the picture to open. `files`: picture's name to where it is."""
    return "\n".join("- " + ", ".join(filter(None, (p["screen"], SIZES[p["size"]]))) + (": " if p["screen"] or p["size"] else "") + p["wrong"]
                     + (f"\n  Marked in {files[p['picture']]}" if p["picture"] in files else "") for p in problems)


def comment(look, wrong, others, base, head, reasons=()):
    """The PR's comment. `wrong` and `others`: the pictures of the problems and the rest, file name to caption; `base`: the address
    they are under."""
    said = {"pass": "The screens are fine. **Yours to merge:** on GitHub, or say here, in your own words, that it can go in.", "fix": "Something is wrong on the screens, so it goes back to the builder.",
            "could_not_look": "The screens couldn't be looked at."}[look["verdict"]]
    parts = [f"## Screens\n\n{said}"]
    if reasons:
        parts.append("Also for you to decide:\n" + "\n".join(f"- {r}" for r in reasons))
    # `wrong` has only names that exist, without the folder that the session may have put before them.
    problems = [p | {"picture": name if (name := p["picture"].rsplit("/", 1)[-1]) in wrong else ""} for p in look["problems"]]
    if wrong:
        parts.append(table((f"{base}/{name}", shows) for name, shows in wrong.items()))
    if blind := [p for p in problems if not p["picture"]]:
        parts.append(unseen(blind))
    if others:
        parts.append(("The other pictures:\n\n" if wrong else "") + table((f"{base}/{name}", shows) for name, shows in others.items()))
    if look["not_checked"]:
        parts.append("Not checked:\n" + "\n".join(f"- {n}" for n in look["not_checked"]))
    return "\n\n".join(parts + ["Emulators at normal and 1.5x text, with made-up data.",
                                notes.mark(f"validator {head} {look['verdict']}", problems=problems)])
