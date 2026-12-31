"""What the app-validate thread asks of its session, and how it shows the pictures on a PR. The rest is in factory.py."""
import pathlib
import re

import notes

DRIVER = ".claude/skills/verify-coach-app/app.py"
PICTURES = "reports/verify/app"
MOST = 16  # pictures on a PR: more, and nobody looks at them
TEXTS = {"type": "array", "items": {"type": "string"}}
LOOKED = {"type": "object", "additionalProperties": False, "required": ["verdict", "problems", "not_checked", "pictures"],
          "properties": {"verdict": {"enum": ["pass", "fix", "could_not_look"]}, "problems": TEXTS, "not_checked": TEXTS,
                         "pictures": {"type": "array", "items": {
                             "type": "object", "additionalProperties": False, "required": ["file", "shows"],
                             "properties": {"file": {"type": "string"}, "shows": {"type": "string"}}}}}}


def prompt(files):
    listed = "\n".join(f"- {file}" for file in files)
    return f"""Look at the coach app's screens in this checkout, which holds a pull request. Another agent changed what the app shows:

{listed}

Follow .claude/agents/app-verifier.md here, and .claude/skills/verify-coach-app/SKILL.md, which it uses. Change no file in the checkout,
commit nothing and start no other agent. Drive the app only with {DRIVER}: it runs emulators of its own, and this session may use
it. `adb` itself, any phone, and emulators you didn't start stay out of bounds. android/local.properties holds only the SDK's place, on
purpose: don't run `task setup`. Run a command that takes over 2 minutes in the background, and wait for it to end before you answer.

Answer:
- "pass": nothing is wrong in what this change does to the screens, and you recorded the pass as the agent's file says.
- "fix": `problems` lists what must be fixed first, each with the screen, the text size and what is wrong. Leave out what was so before.
- "could_not_look": the emulators, the build or the server didn't work, though not because of this change. `problems` says what failed.
If the change itself keeps the app from building or starting, that is "fix".

`pictures`: at most {MOST} from {PICTURES}, by file name, for the owner, who decides from them whether to merge. Take the ones that show
what changed, or what is wrong, at normal and at large text, in the order to look at them. `shows` says in a few plain words what to
look at. `not_checked` lists, briefly, what needs a real phone or that you couldn't reach.
Your whole answer and the pictures become public: only made-up data, no addresses."""


def chosen(look, folder):
    """The pictures it named that exist, each once. A name is only a name: nothing outside the folder."""
    found = {}
    for picture in look["pictures"]:
        name = picture["file"].rsplit("/", 1)[-1]
        if re.fullmatch(r"[\w-]+\.png", name) and (pathlib.Path(folder) / name).is_file():
            found.setdefault(name, picture["shows"])
    return dict(list(found.items())[:MOST])


def one_line(text):
    """Safe inside a table and an attribute."""
    return re.sub(r"\s+", " ", text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|").replace('"', "&quot;")


# The last line of the factory's own comments, which GitHub doesn't show: who wrote it and, from the validator, on which commit.
FROM_BUILDER = "<!-- factory: builder -->"
FROM_VALIDATOR = re.compile(r"<!-- factory: validator (\w+) (pass|fix|could_not_look) -->")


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
            report = {"id": one["id"], "head": marked[1], "verdict": marked[2], "pictures": pictures, "since": [], "last": 0,
                      "says": re.sub(r"\n{3,}", "\n\n", re.sub(r"^\|.*$", "", text, flags=re.M)).strip()}
        elif not notes.split(body)[1]:  # no other thread of the factory
            owners.append(body)
            if report:
                report["since"].append(body)
                report["last"] = notes.when(one["createdAt"])
    return report, owners


def fixed(points):
    """The builder's reply to whoever sent the work back."""
    return "## Fixed\n\n" + "\n".join(f"- {p}" for p in points) + "\n\nIt is reviewed again.\n\n" + FROM_BUILDER


def comment(look, pictures, base, head, reasons=()):
    """The PR's comment. `pictures`: file name to what it shows; `base`: the address they are under."""
    said = {"pass": "The screens are fine. **Yours to merge:** on GitHub, or say here, in your own words, that it can go in.", "fix": "Something is wrong on the screens, so it goes back to the builder.",
            "could_not_look": "The screens couldn't be looked at."}[look["verdict"]]
    parts = [f"## Screens\n\n{said}"]
    if reasons:
        parts.append("Also for you to decide:\n" + "\n".join(f"- {r}" for r in reasons))
    if look["problems"]:
        parts.append("\n".join(f"- {p}" for p in look["problems"]))
    cells = [f'<img width="260" alt="{one_line(shows)}" src="{base}/{name}"><br>{one_line(shows)}' for name, shows in pictures.items()]
    if cells:
        rows = [cells[i:i + 3] + [""] * (3 - len(cells[i:i + 3])) for i in range(0, len(cells), 3)]
        parts.append("| | | |\n|---|---|---|\n" + "\n".join(f"| {' | '.join(row)} |" for row in rows))
    if look["not_checked"]:
        parts.append("Not checked:\n" + "\n".join(f"- {n}" for n in look["not_checked"]))
    return "\n\n".join(parts + ["Emulators at normal and 1.5x text, with made-up data.",
                                f"<!-- factory: validator {head} {look['verdict']} -->"])
