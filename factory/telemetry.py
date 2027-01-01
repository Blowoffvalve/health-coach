"""What the factory's work took, from its history: one HTML page, and a line for the log. Nothing here is sent anywhere.

The history's entries that count here, next to "started", "sent back", "needs you" and "live":
- "session": role, round, how, seconds, tool_seconds, steps, usd, tokens {new, stored, read, output},
  by_model {model: {usd, new, stored, read, output}}, context {start, end, peak, window}: how many tokens the session's first,
  last and largest call to the model read, and how many fit (missing if the session was stopped)
- "reviewed": by, problems (how many it found), narrow (it read only what came in from `main`)
- "waited": on ("ci", "deploy", "app", "hours", "yours", "screens" or "you"), seconds

`usd` is Claude Code's estimate, tokens times the list price. An entry from an older version lacks some of these.
"""
import datetime as dt
import html
import statistics
import time

TOKENS = {"inputTokens": "new", "cacheCreationInputTokens": "stored", "cacheReadInputTokens": "read", "outputTokens": "output"}
KINDS = {"build": "Building", "fix": "Fixing", "review": "Reviewing", "screens": "Looking at screens"}
WAITS = {"ci": "CI", "deploy": "deploy", "app": "app build", "hours": "merge hours", "yours": "your PRs", "screens": "screens", "you": "you"}
UNKNOWN = "not recorded"


def used(results, resumed):
    """What one run of Claude Code took. A resumed session's totals include the runs before it, so those can't be used."""
    runs = [r["model_usage_since_last_result"] for r in results if r.get("model_usage_since_last_result") is not None]
    if not runs and results:
        if resumed or not results[-1].get("modelUsage"):  # too much rather than too little
            return {"usd": results[-1].get("total_cost_usd") or 0}
        runs = [results[-1]["modelUsage"]]
    if not runs:
        return {"usd": None}
    by_model = {}
    for run in runs:
        for model, part in run.items():
            its = by_model.setdefault(model, dict.fromkeys(("usd", *TOKENS.values()), 0))
            its["usd"] = round(its["usd"] + (part.get("costUSD") or 0), 6)
            for theirs, ours in TOKENS.items():
                its[ours] += part.get(theirs) or 0
    return {"usd": round(sum(its["usd"] for its in by_model.values()), 6),
            "tokens": {name: sum(its[name] for its in by_model.values()) for name in TOKENS.values()}, "by_model": by_model}


def models(session):
    """What each model took of a session. All of it is under one name if the parts weren't recorded."""
    if session.get("by_model"):
        return session["by_model"]
    names = session.get("models") or [UNKNOWN]  # an older version kept only the names
    return {" + ".join(names): {"usd": session["usd"]} | (session.get("tokens") or {})}


class Tools:
    """How long a session had a tool running, for example the tests. Two at the same time count once."""

    def __init__(self):
        self.running, self.since, self.total = set(), None, 0

    def see(self, event, at):
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None  # some events have a plain text there
        for part in content if isinstance(content, list) else []:
            if event.get("type") == "assistant" and part.get("type") == "tool_use" and part.get("id"):
                if not self.running:
                    self.since = at
                self.running.add(part["id"])
            elif event.get("type") == "user" and part.get("type") == "tool_result" and part.get("tool_use_id") in self.running:
                self.running.remove(part["tool_use_id"])
                if not self.running:
                    self.total += at - self.since

    def seconds(self, at):
        return round(self.total + (at - self.since if self.running else 0))


class Context:
    """How full a session's context was. Each call to the model reads all of it, so a call's input is its size. What the
    session's own helpers read isn't counted: they have a context each."""

    def __init__(self):
        self.calls, self.model, self.window = [], None, None

    def see(self, event):
        if event.get("type") == "result":
            self.window = ((event.get("modelUsage") or {}).get(self.model) or {}).get("contextWindow")
        message = event.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        if event.get("type") != "assistant" or event.get("parent_tool_use_id") or not usage:
            return
        size = sum(usage.get(name) or 0 for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        if size:  # an error that Claude Code words itself has none
            self.calls.append(size)
            self.model = message.get("model")

    def sizes(self):
        if not self.calls:
            return None
        sizes = {"start": self.calls[0], "end": self.calls[-1], "peak": max(self.calls)}
        return sizes | ({"window": self.window} if self.window else {})


def thousands(tokens):
    return f"{tokens / 1000:,.0f}k"


def filled(context):
    """How a context grew. The largest is named only if it isn't the last, for example because Claude Code shortened it."""
    text = f"{thousands(context['start'])} → {thousands(context['end'])}"
    if context["peak"] > context["end"]:
        text += f", {thousands(context['peak'])} at most"
    window = context.get("window")
    return text + (f" ({context['peak'] / window:.0%} of {thousands(window)})" if window else "")


def duration(seconds):
    minutes = round(seconds / 60)
    if minutes >= 48 * 60:
        return f"{minutes // 1440} days {minutes % 1440 // 60} h"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def kind_of(entry):
    return {"reviewer": "review", "screens": "screens"}.get(entry.get("role"))


class Issue:
    """One issue's part of the history."""

    def __init__(self, number, entries):
        self.number, self.entries = number, entries
        self.title = next((e["title"] for e in reversed(entries) if e.get("title")), "")
        self.sessions, checked = [], False
        for entry in entries:
            if entry["what"] == "session":
                kind = kind_of(entry) or ("fix" if checked else "build")
                self.sessions.append(entry | {"kind": kind, "again": checked})
            checked = checked or entry["what"] in ("sent back", "reviewed") or (kind_of(entry) == "review" and entry["how"] == "ended")
        self.start = next((e["at"] for e in entries if e["what"] == "started"), None)
        self.live = next((e for e in reversed(entries) if e["what"] == "live"), None)
        self.sent_back = sum(e["what"] == "sent back" for e in entries)

    def waits(self):
        found = {}
        for e in self.entries:
            if e["what"] == "waited":
                found[e["on"]] = found.get(e["on"], 0) + e["seconds"]
        return found

    def outcome(self):
        ends = [e for e in self.entries if e["what"] in ("started", "needs you", "live")]
        end = ends[-1] if ends else {"what": "started"}
        pr = f", PR #{end['pr']}" if end.get("pr") else ""
        return {"live": "live", "needs you": "waits for you", "started": "being built"}[end["what"]] + pr


def issues(entries):
    found = {}
    for entry in entries:
        found.setdefault(entry["issue"], []).append(entry)
    return [Issue(number, its) for number, its in found.items()]


def spent(sessions):
    return sum(s["usd"] or 0 for s in sessions)


def money(sessions):
    if not sessions:
        return "–"
    unknown = sum(s["usd"] is None for s in sessions)
    return f"${spent(sessions):.2f}" + (f" + {unknown} unknown" if unknown else "")


def lasted(sessions):
    return duration(sum(s["seconds"] for s in sessions)) if sessions else "–"


def summary(entries, number):
    """The log's line about an issue that went live."""
    issue = next(i for i in issues(entries) if i.number == number)
    took = f" after {duration(issue.live['at'] - issue.start)}" if issue.start and issue.live else ""
    parts = [f"{KINDS[kind].lower()} {money(its)}" for kind in KINDS if (its := [s for s in issue.sessions if s["kind"] == kind])]
    peaks = [s["context"]["peak"] for s in issue.sessions if s.get("context")]
    largest = f", largest context {thousands(max(peaks))}" if peaks else ""
    return (f"#{number} live{took}: {len(issue.sessions)} sessions, {lasted(issue.sessions)}, {money(issue.sessions)}"
            f"{' (' + ', '.join(parts) + ')' if parts else ''}, sent back {issue.sent_back}x{largest}")


# --- the page ----------------------------------------------------------------------------------------------------------

STYLE = """
:root { color-scheme: light dark }
body { font: 15px/1.45 system-ui, sans-serif; max-width: 1100px; margin: 2rem auto; padding: 0 1rem }
h1 { font-size: 1.5rem; margin-bottom: 0 } h2 { font-size: 1.15rem; margin-top: 2.2rem }
.scroll { overflow-x: auto } table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums }
th, td { text-align: left; vertical-align: top; padding: .35rem .9rem .35rem 0; border-bottom: 1px solid #8884 }
th { font-weight: 600 } .n { text-align: right; white-space: nowrap } .quiet { opacity: .7 }
details { border-bottom: 1px solid #8884; padding: .7rem 0 } summary { cursor: pointer } summary b { margin-right: .4rem }
summary div { margin-left: 1.1rem } details td { white-space: nowrap }
"""


def table(head, rows, numbers=()):
    def row(tag, cells):
        return "<tr>" + "".join(f"<{tag}{' class=n' if i in numbers else ''}>{html.escape(str(c))}</{tag}>"
                                for i, c in enumerate(cells)) + "</tr>"
    return f"<div class=scroll><table>{row('th', head)}{''.join(row('td', r) for r in rows)}</table></div>"


def when(at):
    return f"{dt.datetime.fromtimestamp(at):%d %b %H:%M}"


def totals(found, now):
    week = now - 7 * 86400
    spans = [(lambda at: at >= week), (lambda at: True)]
    sessions = [[s for i in found for s in i.sessions if within(s["at"])] for within in spans]

    def later(its):
        return f"{spent([s for s in its if s['again']]) / spent(its):.0%}" if spent(its) else "–"
    rows = [["Issues that went live", *(sum(bool(i.live and within(i.live["at"])) for i in found) for within in spans)],
            ["Session time", *map(lasted, sessions)]]
    rows += [[f"{title}, cost", *(money([s for s in its if s["kind"] == kind]) for its in sessions)]
             for kind, title in KINDS.items()]
    rows += [["Total cost", *map(money, sessions)], ["Share of the cost that was rework", *map(later, sessions)]]
    return table(["", "Last 7 days", "All"], rows, (1, 2))


def costs_by_model(found, now):
    parts = [{"model": model, "kind": s["kind"], "at": s["at"], "usd": its["usd"]}
             for i in found for s in i.sessions for model, its in models(s).items()]
    rows = []
    for model in sorted({p["model"] for p in parts}, key=lambda m: -spent([p for p in parts if p["model"] == m])):
        its = [p for p in parts if p["model"] == model]
        rows.append([model, *(money([p for p in its if p["kind"] == kind]) for kind in KINDS),
                     money([p for p in its if p["at"] >= now - 7 * 86400]), money(its)])
    return table(["Model", *KINDS.values(), "Last 7 days", "All"], rows, range(1, len(KINDS) + 3)) if rows else "<p>Nothing yet.</p>"


def contexts(found):
    rows = []
    for kind, title in KINDS.items():
        its = [s["context"] for i in found for s in i.sessions
               if s["kind"] == kind and s.get("context") and s.get("role") != "answer"]  # those only read a few words
        if its:
            shares = [c["peak"] / c["window"] for c in its if c.get("window")]
            rows.append([title, len(its), thousands(statistics.median(c["start"] for c in its)),
                         thousands(statistics.median(c["end"] for c in its)), thousands(max(c["end"] for c in its)),
                         f"{max(shares):.0%}" if shares else UNKNOWN])
    return table(["Session", "How many", "Start, median", "End, median", "End, largest", "Fullest"], rows,
                 range(1, 6)) if rows else "<p class=quiet>Nothing recorded yet.</p>"


def session_rows(s):
    """The session, and under it a line for each model if it used more than one."""
    its = models(s)
    rows = [session_row(s, " + ".join(its))]
    if len(its) > 1:
        rows += [["", "", "", "", "", "", "", "", *(f"{part[name]:,}" for name in TOKENS.values()), model, f"${part['usd']:.2f}"]
                 for model, part in its.items()]
    return rows


def session_row(s, model):
    tokens = s.get("tokens") or {}
    return [when(s["at"]), KINDS[s["kind"]], s.get("round", UNKNOWN), s["how"], duration(s["seconds"]),
            duration(s["tool_seconds"]) if "tool_seconds" in s else UNKNOWN, s.get("steps", UNKNOWN),
            filled(s["context"]) if s.get("context") else UNKNOWN,
            *(f"{tokens[name]:,}" if name in tokens else UNKNOWN for name in ("new", "stored", "read", "output")),
            model, "unknown" if s["usd"] is None else f"${s['usd']:.2f}"]


def one_issue(issue):
    facts = [issue.outcome()]
    if issue.live and issue.start:
        facts.append(f"{duration(issue.live['at'] - issue.start)} from start to live")
    facts += [f"sessions {lasted(issue.sessions)}", f"sent back {issue.sent_back}x"]
    waits = issue.waits()
    waited = ", ".join(f"{WAITS.get(on, on)} {duration(seconds)}" for on, seconds in waits.items())
    if issue.live and issue.start:
        rest = issue.live["at"] - issue.start - sum(waits.values()) - sum(s["seconds"] for s in issue.sessions)
        if rest >= 60:
            waited += f"{', ' if waited else ''}other {duration(rest)}"
    costs = ", ".join(f"{title.lower()} {money([s for s in issue.sessions if s['kind'] == kind])}" for kind, title in KINDS.items())
    head = ["Ended", "What", "Round", "How", "Time", "In tools", "Steps", "Context", "New", "Cache stored", "Cache read", "Output",
            "Model", "Cost"]
    return (f"<details><summary><b>#{issue.number}</b>{html.escape(issue.title)}<div>{html.escape(' · '.join(facts))}</div>"
            f"<div>Cost {html.escape(money(issue.sessions))}: {html.escape(costs)}</div>"
            f"<div class=quiet>Waited for: {html.escape(waited or UNKNOWN)}</div></summary>"
            f"{table(head, [row for s in reversed(issue.sessions) for row in session_rows(s)], (4, 5, 6, 7, 8, 9, 10, 11, 13))}</details>")


def reviewers(found):
    reviews, sessions = {}, [s for i in found for s in i.sessions if s["kind"] == "review" and s["how"] == "ended"]
    for issue in found:
        for e in issue.entries:
            if e["what"] == "reviewed":
                reviews.setdefault(e["by"], []).append(e["problems"])
    if not reviews:
        return "<p class=quiet>Nothing recorded yet.</p>"
    rows = []
    for by, problems in reviews.items():
        its = [s for s in sessions if s.get("by", "Claude") == by]
        known = [s["usd"] for s in its if s["usd"] is not None]
        rows.append([by, len(problems), sum(n > 0 for n in problems), sum(problems),
                     duration(sum(s["seconds"] for s in its) / len(its)) if its else UNKNOWN,
                     f"${sum(known) / len(known):.2f}" if known else UNKNOWN])
    return table(["Reviewer", "Reviews", "With problems", "Problems found", "Average time", "Average cost"], rows, (1, 2, 3, 4, 5))


def page(entries, now=None):
    now = time.time() if now is None else now
    found = sorted(issues(entries), key=lambda i: i.entries[-1]["at"], reverse=True)
    return f"""<!DOCTYPE html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>The factory's telemetry</title><style>{STYLE}</style>
<h1>The factory's telemetry</h1>
<p class=quiet>Written {when(now)}, and again whenever an issue goes live or stops for you. Costs are Claude Code's estimate: tokens
times the list price. The subscription covers them, so they aren't billed.</p>
<h2>Totals</h2>{totals(found, now)}
<h2>Costs by model</h2>{costs_by_model(found, now)}
<h2>Context</h2><p class=quiet>How many tokens a session's first and last call to the model read. Every step reads all of it
again, so a long session with a large context costs the most. "Fullest" is the largest share of what fits.</p>{contexts(found)}
<h2>Issues</h2><p class=quiet>Open one to see its sessions. Rework is everything after work was first
reviewed or sent back, new reviews included. "Other" is time with nothing running: the plan's limit, the queue, or
the Mac asleep.</p>{''.join(map(one_issue, found)) or '<p>Nothing yet.</p>'}
<h2>Reviewers</h2>{reviewers(found)}
</html>
"""
