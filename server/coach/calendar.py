"""Busy blocks from an iCalendar (ICS) feed, stdlib only.

A feed is the private "secret address" Google gives a calendar, or the link Outlook's "Publish calendar" makes. Only
when the user is busy is kept: no titles, attendees or locations leave this module.
"""
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class CalendarError(Exception):
    """The text isn't a calendar (an HTML sign-in page, an empty answer): the poll failed, keep the last window."""


@dataclass
class Prop:
    """One content line: `DTSTART;TZID=America/Chicago:20261208T090000` is name DTSTART, params {TZID: ...}."""
    name: str
    params: dict
    value: str


@dataclass
class Component:
    name: str
    props: list = field(default_factory=list)
    children: list = field(default_factory=list)

    def get(self, name: str) -> Prop | None:
        return next((p for p in self.props if p.name == name), None)

    def all(self, name: str) -> list:
        return [p for p in self.props if p.name == name]


def _lines(text: str) -> list[str]:
    """Content lines, unfolded: a line starting with a space or tab continues the one before (RFC 5545 3.1)."""
    out = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        elif raw:
            out.append(raw)
    return out


def _prop(line: str) -> Prop:
    """Splits a content line into name, parameters and value, minding quoted parameter values."""
    i, quoted = 0, False
    while i < len(line):
        ch = line[i]
        if ch == '"':
            quoted = not quoted
        elif ch == ":" and not quoted:
            break
        i += 1
    head, value = line[:i], line[i + 1:]
    parts, buf, quoted = [], "", False
    for ch in head:
        if ch == '"':
            quoted = not quoted
        if ch == ";" and not quoted:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.upper()] = v.strip('"')
    return Prop(parts[0].upper(), params, value)


def parse(text: str) -> Component:
    """The VCALENDAR component of a feed."""
    stack = [Component("ROOT")]
    for line in _lines(text):
        p = _prop(line)
        if p.name == "BEGIN":
            c = Component(p.value.upper())
            stack[-1].children.append(c)
            stack.append(c)
        elif p.name == "END":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].props.append(p)
    cal = next((c for c in stack[0].children if c.name == "VCALENDAR"), None)
    if cal is None:
        raise CalendarError("not an iCalendar feed")
    return cal


def _zone(tzid: str | None, zones: dict, default: tzinfo) -> tzinfo:
    """The zone a TZID names: an IANA name (Google), else the feed's own VTIMEZONE (Outlook's Windows names)."""
    if not tzid:
        return default
    if tzid in zones:
        return zones[tzid]
    try:
        return ZoneInfo(tzid)
    except (ZoneInfoNotFoundError, ValueError):
        return default


def _value(p: Prop, zones: dict, default: tzinfo) -> datetime | date:
    """A DATE (all-day) or DATE-TIME value: UTC with a trailing Z, in its TZID, or floating (local: `default`)."""
    v = p.value.strip()
    if p.params.get("VALUE") == "DATE" or len(v) == 8:
        return date(int(v[:4]), int(v[4:6]), int(v[6:8]))
    naive = datetime.strptime(v.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if v.endswith("Z"):
        return naive.replace(tzinfo=timezone.utc)
    return naive.replace(tzinfo=_zone(p.params.get("TZID"), zones, default))


def _duration(text: str) -> timedelta:
    """An RFC 5545 duration: P1W, P1DT2H, PT45M, -PT15M."""
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("+-").removeprefix("P")
    days, _, clock = text.partition("T")
    total, num = timedelta(), ""
    for part, units in ((days, {"W": timedelta(weeks=1), "D": timedelta(days=1)}),
                        (clock, {"H": timedelta(hours=1), "M": timedelta(minutes=1), "S": timedelta(seconds=1)})):
        for ch in part:
            if ch.isdigit():
                num += ch
            else:
                total += int(num or 0) * units[ch]
                num = ""
    return sign * total


WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
# Periods an RRULE is followed through before giving up: a daily rule from decades ago, read from its start (COUNT
# needs that), stays well inside this. A rule that picks nothing in EMPTY_PERIODS periods in a row (Feb 31) never will.
MAX_PERIODS = 50_000
EMPTY_PERIODS = 400


def _rule(text: str) -> dict:
    return {k.upper(): v for k, _, v in (part.partition("=") for part in text.split(";") if part)}


def _byday(text: str) -> list[tuple[int | None, int]]:
    """BYDAY=2TU,-1FR,MO as [(2, 1), (-1, 4), (None, 0)]."""
    out = []
    for item in filter(None, text.split(",")):
        n = item[:-2]
        out.append((int(n) if n not in ("", "+", "-") else None, WEEKDAYS.index(item[-2:].upper())))
    return out


def _month_days(year: int, month: int, byday, bymonthday, default: int) -> list[date]:
    """The days of a month a MONTHLY (or YEARLY with BYMONTH) rule picks."""
    length = monthrange(year, month)[1]
    days = [date(year, month, d) for d in range(1, length + 1)]
    picked = None
    if bymonthday:
        wanted = {d if d > 0 else length + 1 + d for d in bymonthday}
        picked = {d for d in days if d.day in wanted}
    if byday:
        matched = set()
        for n, wd in byday:
            same = [d for d in days if d.weekday() == wd]
            if n is None:
                matched.update(same)
            elif -len(same) <= n <= len(same) and n != 0:
                matched.add(same[n - 1 if n > 0 else n])
        picked = matched if picked is None else picked & matched
    if picked is None:
        picked = {date(year, month, default)} if default <= length else set()
    return sorted(picked)


def _occurrences(rule: dict, first: datetime):
    """The starts an RRULE gives, as naive local datetimes from `first` (DTSTART, which counts as the first), in
    order, without COUNT or UNTIL: the caller stops. FREQ DAILY, WEEKLY, MONTHLY and YEARLY with INTERVAL, BYDAY,
    BYMONTHDAY, BYMONTH, BYSETPOS and WKST; the time of day is DTSTART's. Other frequencies (HOURLY and finer, which
    calendar apps don't offer for events) give nothing past DTSTART."""
    freq = rule.get("FREQ", "").upper()
    interval = max(1, int(rule.get("INTERVAL") or 1))
    byday = _byday(rule.get("BYDAY", ""))
    bymonthday = [int(d) for d in rule.get("BYMONTHDAY", "").split(",") if d]
    bymonth = [int(m) for m in rule.get("BYMONTH", "").split(",") if m]
    bysetpos = [int(p) for p in rule.get("BYSETPOS", "").split(",") if p]
    wkst = WEEKDAYS.index(rule.get("WKST", "MO").upper())
    d0 = first.date()

    def keep(d: date) -> bool:
        """BYMONTH and BYMONTHDAY as filters (DAILY and WEEKLY rules); a negative month day counts from the end."""
        if bymonth and d.month not in bymonth:
            return False
        length = monthrange(d.year, d.month)[1]
        return not bymonthday or d.day in bymonthday or d.day - length - 1 in bymonthday

    empty = 0
    for k in range(MAX_PERIODS):
        if freq == "DAILY":
            d = d0 + timedelta(days=k * interval)
            days = [d] if keep(d) and (not byday or d.weekday() in {wd for _, wd in byday}) else []
        elif freq == "WEEKLY":
            week = d0 - timedelta(days=(d0.weekday() - wkst) % 7) + timedelta(weeks=k * interval)
            weekdays = {wd for _, wd in byday} or {d0.weekday()}
            days = [d for d in (week + timedelta(days=i) for i in range(7)) if d.weekday() in weekdays and keep(d)]
        elif freq == "MONTHLY":
            m = d0.month - 1 + k * interval
            year, month = d0.year + m // 12, m % 12 + 1
            days = [] if bymonth and month not in bymonth else _month_days(year, month, byday, bymonthday, d0.day)
        elif freq == "YEARLY":
            year = d0.year + k * interval
            days = []
            for month in bymonth or [d0.month]:
                days += _month_days(year, month, byday, bymonthday, d0.day)
        else:
            return
        if bysetpos:
            days = sorted({days[p - 1 if p > 0 else p] for p in bysetpos if -len(days) <= p <= len(days) and p})
        empty = 0 if days else empty + 1
        if empty >= EMPTY_PERIODS:
            return
        for d in days:
            at = datetime.combine(d, first.time())
            if at >= first:
                yield at


class _Tz(tzinfo):
    """A zone from a feed's VTIMEZONE: its STANDARD and DAYLIGHT parts, each an offset from a yearly (or single)
    change. Outlook names zones the Windows way ("Central Standard Time"), which zoneinfo doesn't know."""

    def __init__(self, component: Component):
        self.parts = []
        for part in component.children:
            if part.name not in ("STANDARD", "DAYLIGHT") or not part.get("DTSTART"):
                continue
            first = datetime.strptime(part.get("DTSTART").value[:15], "%Y%m%dT%H%M%S")
            rrule = part.get("RRULE")
            rdates = [datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
                      for p in part.all("RDATE") for v in p.value.split(",") if len(v) >= 15]
            self.parts.append((first, _rule(rrule.value) if rrule else None, rdates,
                               _offset(part.get("TZOFFSETFROM").value), _offset(part.get("TZOFFSETTO").value)))
        self._cache = {}

    def _changes(self, year: int) -> list[tuple[datetime, timedelta, timedelta]]:
        """The changes in and around `year`, as (local wall time it happens, offset before, offset after), sorted."""
        if year not in self._cache:
            out = []
            for first, rule, rdates, before, after in self.parts:
                starts = [first] + rdates
                if rule:
                    until = rule.get("UNTIL")
                    for at in _occurrences(rule, first):
                        if at.year > year + 1 or (until and at > datetime.strptime(until[:8], "%Y%m%d")
                                                   + timedelta(days=1)):
                            break
                        if at.year >= year - 1:
                            starts.append(at)
                out += [(at, before, after) for at in starts if at.year <= year + 1]
            self._cache[year] = sorted(set(out))
        return self._cache[year]

    def utcoffset(self, dt):
        if not self.parts:
            return timedelta(0)
        naive = dt.replace(tzinfo=None)
        current = None
        for at, before, after in self._changes(naive.year):
            if at <= naive:
                current = after
            elif current is None:
                current = before
        if current is None:
            # Before any change in range: the latest part's offset.
            current = self.parts[-1][4]
        return current

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return None


def _offset(text: str) -> timedelta:
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("+-")
    return sign * timedelta(hours=int(text[:2]), minutes=int(text[2:4]), seconds=int(text[4:6] or 0))


def _uid(ev: Component) -> str | None:
    uid = ev.get("UID")
    return uid.value if uid else None


def _values(ev: Component, name: str, zones: dict, local: tzinfo) -> list:
    """Every value of a multi-valued property (EXDATE, RDATE: comma-separated, possibly repeated)."""
    return [_value(Prop(p.name, p.params, v), zones, local) for p in ev.all(name) for v in p.value.split(",") if v]


def _starts(ev: Component, first: datetime, zones: dict, local: tzinfo, end: datetime) -> list[datetime]:
    """Every start of a timed event before `end`, as aware datetimes: DTSTART (always the first, COUNT included, even
    when its rule wouldn't pick it), its RRULE's and its RDATEs, less EXDATEs. A date-only EXDATE skips that day."""
    excluded = _values(ev, "EXDATE", zones, first.tzinfo)
    skipped_times = {v for v in excluded if isinstance(v, datetime)}
    skipped_days = {v for v in excluded if not isinstance(v, datetime)}
    starts = [first] + [v for v in _values(ev, "RDATE", zones, first.tzinfo) if isinstance(v, datetime)]
    rrule = ev.get("RRULE")
    if rrule:
        rule = _rule(rrule.value)
        count = int(rule["COUNT"]) if rule.get("COUNT") else None
        until = _value(Prop("UNTIL", {}, rule["UNTIL"]), zones, first.tzinfo) if rule.get("UNTIL") else None
        if until is not None and not isinstance(until, datetime):
            until = datetime.combine(until, datetime.max.time(), first.tzinfo)
        naive, counted = first.replace(tzinfo=None), 1
        for at in _occurrences(rule, naive):
            if at == naive:
                continue
            value = at.replace(tzinfo=first.tzinfo)
            if (count is not None and counted >= count) or (until is not None and value > until) or value >= end:
                break
            counted += 1
            starts.append(value)
    return [s for s in starts if s not in skipped_times and s.date() not in skipped_days]


def busy_blocks(text: str, start: datetime, end: datetime, local: tzinfo) -> list[tuple[datetime, datetime]]:
    """The times the feed says the user is busy, overlapping [start, end), as aware UTC (start, end) pairs, sorted.
    Recurring events are expanded, with their skipped (EXDATE), moved and cancelled instances. Events shown as free
    (TRANSP:TRANSPARENT, or Outlook's busy status FREE) and cancelled ones aren't busy; tentative ones are. All-day
    events aren't either: they say what the day is (a trip, a day off, a birthday), not when the user is in a meeting,
    and busy all day they would silence every walk for a whole trip. `local` is the zone for floating times: the
    phone's."""
    cal = parse(text)
    zones = {c.get("TZID").value: _Tz(c) for c in cal.children if c.name == "VTIMEZONE" and c.get("TZID")}
    events = [c for c in cal.children if c.name == "VEVENT" and c.get("DTSTART")
              and isinstance(_value(c.get("DTSTART"), zones, local), datetime)]
    # Instances changed or cancelled one at a time: (UID, the original start) -> replaced by their own VEVENT.
    moved = set()
    for ev in events:
        if ev.get("RECURRENCE-ID"):
            original = _value(ev.get("RECURRENCE-ID"), zones, local)
            if isinstance(original, datetime):
                moved.add((_uid(ev), original.astimezone(timezone.utc)))
    out = []
    for ev in events:
        status = ev.get("STATUS")
        transp = ev.get("TRANSP")
        busy_status = ev.get("X-MICROSOFT-CDO-BUSYSTATUS")
        if ((status and status.value.upper() == "CANCELLED") or (transp and transp.value.upper() == "TRANSPARENT")
                or (busy_status and busy_status.value.upper() == "FREE")):
            continue
        first = _value(ev.get("DTSTART"), zones, local)
        if ev.get("DTEND"):
            last = _value(ev.get("DTEND"), zones, local)
            length = last - first if isinstance(last, datetime) else timedelta(0)
        elif ev.get("DURATION"):
            length = _duration(ev.get("DURATION").value)
        else:
            length = timedelta(0)
        if ev.get("RECURRENCE-ID"):
            starts = [first]
        else:
            starts = [s for s in _starts(ev, first, zones, local, end)
                      if (_uid(ev), s.astimezone(timezone.utc)) not in moved]
        for s in starts:
            a, b = s.astimezone(timezone.utc), (s + length).astimezone(timezone.utc)
            if a < end and b > start and b > a:
                out.append((a, b))
    return sorted(out)


# A feed bigger than this isn't a calendar we want to parse.
MAX_FEED = 20 * 1024 * 1024


def fetch(url: str, timeout: float = 30) -> str:
    """The feed's text. Raises on a network error, an HTTP error or an oversized answer."""
    req = urllib.request.Request(url, headers={"User-Agent": "coach-calendar/1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read(MAX_FEED + 1)
    if len(body) > MAX_FEED:
        raise CalendarError("feed too large")
    return body.decode("utf-8", errors="replace")


def describe(e: Exception) -> str:
    """Why a poll failed, in words safe to store and log: never the feed's URL, which urllib can put in a message."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, CalendarError):
        return str(e)
    if isinstance(e, urllib.error.URLError):
        return f"network error ({type(e.reason).__name__})"
    if isinstance(e, TimeoutError):
        return "timed out"
    if isinstance(e, OSError):
        return f"network error ({type(e).__name__})"
    return f"unreadable feed ({type(e).__name__})"
