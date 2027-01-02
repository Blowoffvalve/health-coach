"""What time it is for someone else, and the time zones to choose from (#93).

Whether two people have the same time goes by their clocks now, not the names of their zones: Lagos and Paris are the same in winter, but
not in summer. Nobody is told how many hours apart they are, or where the other one is."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from coach.changes import clock

REGIONS = ("Africa/", "America/", "Antarctica/", "Asia/", "Atlantic/", "Australia/", "Europe/", "Indian/", "Pacific/")
# Names the time zone database has replaced. Browsers still use some of them, so they are read as the new ones.
OLD = {old: new for new, olds in {
    "Africa/Asmara": "Africa/Asmera", "Africa/Bamako": "Africa/Timbuktu", "America/Adak": "America/Atka",
    "America/Argentina/Buenos_Aires": "America/Buenos_Aires", "America/Argentina/Catamarca": "America/Catamarca America/Argentina/ComodRivadavia",
    "America/Argentina/Cordoba": "America/Cordoba America/Rosario", "America/Argentina/Jujuy": "America/Jujuy",
    "America/Argentina/Mendoza": "America/Mendoza", "America/Atikokan": "America/Coral_Harbour", "America/Denver": "America/Shiprock",
    "America/Edmonton": "America/Yellowknife", "America/Indiana/Indianapolis": "America/Indianapolis America/Fort_Wayne",
    "America/Indiana/Knox": "America/Knox_IN", "America/Iqaluit": "America/Pangnirtung", "America/Kentucky/Louisville": "America/Louisville",
    "America/Nuuk": "America/Godthab", "America/Rio_Branco": "America/Porto_Acre", "America/St_Thomas": "America/Virgin",
    "America/Tijuana": "America/Ensenada America/Santa_Isabel", "America/Toronto": "America/Montreal America/Nipigon America/Thunder_Bay",
    "America/Winnipeg": "America/Rainy_River", "Antarctica/McMurdo": "Antarctica/South_Pole", "Asia/Ashgabat": "Asia/Ashkhabad",
    "Asia/Dhaka": "Asia/Dacca", "Asia/Ho_Chi_Minh": "Asia/Saigon", "Asia/Jerusalem": "Asia/Tel_Aviv", "Asia/Kathmandu": "Asia/Katmandu",
    "Asia/Kolkata": "Asia/Calcutta", "Asia/Macau": "Asia/Macao", "Asia/Makassar": "Asia/Ujung_Pandang", "Asia/Nicosia": "Europe/Nicosia",
    "Asia/Shanghai": "Asia/Chongqing Asia/Chungking Asia/Harbin", "Asia/Thimphu": "Asia/Thimbu", "Asia/Ulaanbaatar": "Asia/Ulan_Bator Asia/Choibalsan",
    "Asia/Urumqi": "Asia/Kashgar", "Asia/Yangon": "Asia/Rangoon", "Atlantic/Faroe": "Atlantic/Faeroe", "Europe/Berlin": "Atlantic/Jan_Mayen",
    "Australia/Adelaide": "Australia/South", "Australia/Brisbane": "Australia/Queensland", "Australia/Broken_Hill": "Australia/Yancowinna",
    "Australia/Darwin": "Australia/North", "Australia/Hobart": "Australia/Tasmania Australia/Currie", "Australia/Lord_Howe": "Australia/LHI",
    "Australia/Melbourne": "Australia/Victoria", "Australia/Perth": "Australia/West",
    "Australia/Sydney": "Australia/ACT Australia/Canberra Australia/NSW", "Europe/Chisinau": "Europe/Tiraspol",
    "Europe/Istanbul": "Asia/Istanbul", "Europe/Kyiv": "Europe/Kiev Europe/Uzhgorod Europe/Zaporozhye", "Europe/London": "Europe/Belfast",
    "Pacific/Chuuk": "Pacific/Truk Pacific/Yap", "Pacific/Honolulu": "Pacific/Johnston", "Pacific/Kanton": "Pacific/Enderbury",
    "Pacific/Pago_Pago": "Pacific/Samoa", "Pacific/Pohnpei": "Pacific/Ponape"}.items() for old in olds.split()}
# Big cities that have no zone named after them, by the zone they are in.
ALSO = {"Africa/Johannesburg": ("Cape Town", "Durban"), "Africa/Lagos": ("Abuja",), "America/Chicago": ("Dallas", "Houston"),
        "America/Los_Angeles": ("San Francisco", "Seattle"), "America/New_York": ("Atlanta", "Boston", "Miami", "Washington"),
        "America/Sao_Paulo": ("Rio de Janeiro",), "America/Toronto": ("Montreal", "Ottawa"), "Asia/Dubai": ("Abu Dhabi",),
        "Asia/Karachi": ("Islamabad", "Lahore"), "Asia/Kolkata": ("Delhi", "Mumbai"), "Asia/Shanghai": ("Beijing",),
        "Europe/Berlin": ("Frankfurt", "Hamburg", "Munich"), "Europe/London": ("Birmingham", "Manchester")}
# Those shown before anything is typed.
COMMON = frozenset({"America/New_York", "Europe/London", "Africa/Lagos", "Asia/Kolkata", "Australia/Sydney"})


def known(name: str) -> str | None:
    """A time zone's name as this server uses it; None if there is no such zone."""
    try:
        ZoneInfo(new := OLD.get(name, name))
        return new
    except ZoneInfoNotFoundError:
        # A database too old for the new name.
        return name if new != name and name in available_timezones() else None
    except (ValueError, OSError):
        return None


def city(name: str) -> str:
    """What a zone is called on screens: "New York"."""
    return name.rsplit("/", 1)[-1].replace("_", " ")


@cache
def choices() -> tuple[str, ...]:
    """Every zone someone can choose, by city."""
    return tuple(sorted((z for z in available_timezones() if z.startswith(REGIONS) and z not in OLD), key=city))


def is_same_now(a: str, b: str, now: datetime) -> bool:
    """Whether clocks in both zones show the same time."""
    return a == b or now.astimezone(ZoneInfo(a)).utcoffset() == now.astimezone(ZoneInfo(b)).utcoffset()


def is_same_all_year(a: str, b: str, now: datetime) -> bool:
    """Whether they do on every day of the year to come: then it doesn't matter which of the two someone's hours go by."""
    return a == b or all(is_same_now(a, b, now + timedelta(days=n)) for n in range(366))


def days_apart(there: str, here: str, now: datetime) -> int:
    """1 if it is tomorrow there, -1 if it is yesterday, else 0."""
    return (now.astimezone(ZoneInfo(there)).date() - now.astimezone(ZoneInfo(here)).date()).days


def time_in(zone: str, now: datetime) -> str:
    """"2:10 am"."""
    return clock(f"{now.astimezone(ZoneInfo(zone)):%H:%M}")


def with_day(there: str, here: str, now: datetime, between: str = "") -> str:
    """"2:10 am", "2:10 am tomorrow". `between`: what stands before the day ("2:10 am there tomorrow")."""
    return time_in(there, now) + between + {1: " tomorrow", -1: " yesterday"}.get(days_apart(there, here, now), "")


@dataclass(frozen=True)
class OwnTime:
    """A caregiver's own time zone. `is_confirmed`: they said it is right. `is_on_phone`: their own phone, paired as an owner's, keeps it
    right. `is_shown`: the owners whose data they see may see their time. `declined`: the zone a browser was in when they chose to keep theirs."""
    zone: str
    is_confirmed: bool
    is_on_phone: bool
    is_shown: bool
    declined: str | None

    @property
    def is_known(self) -> bool:
        """Whether it can be relied on: the stored one may be a guess from before they were asked, or UTC because their phone hasn't said yet."""
        return self.is_confirmed or self.is_on_phone and self.zone != "UTC"

    def asks_about(self, browser: str, now: datetime) -> bool:
        """Whether to ask if they have moved to where their browser is now."""
        return self.is_confirmed and not self.is_on_phone and not any(
            zone and is_same_all_year(zone, browser, now) for zone in (self.zone, self.declined))


@dataclass(frozen=True)
class Apart:
    """The owner's clock next to that of someone who reads about them. `is_same`: nothing needs to be said about it. `is_other_day`: it
    is another day for the two of them, so "yesterday" would be unclear. `there`: now, where the owner is."""
    is_same: bool
    is_other_day: bool
    there: datetime

    def said(self, whose: str) -> str:
        """"It’s 2:10 am on Thursday where Mum is.", whether or not it is the same."""
        return f"It’s {clock(f'{self.there:%H:%M}')}{f' on {self.there:%A}' if self.is_other_day else ''} where {whose} is."

    def whose_times(self, whose: str) -> str | None:
        """That the days and times someone reads are the owner's; None if theirs are the same."""
        return None if self.is_same else f"Days and times are where {whose} is."
