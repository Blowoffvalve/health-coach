"""What an owner's phone says about itself (#130): which settings the coach app needs are off, the version it runs and how its last update went.
The admin page shows it, with what to ask the owner to do. Settings, versions and times only, never a reading.

The app sends it when it is opened and before each health sync (`PhoneReport.kt`), so that a phone that may read nothing says so instead of
going quiet. Two can be on their way at once, so each has a number, and an older one never replaces a newer one (#226)."""
import json
from collections.abc import Callable
from dataclasses import dataclass, fields
from datetime import datetime, timedelta

from coach.changes import listed
from coach.errors import ApiError
from coach.schema import utc_text

# A phone that hasn't sent anything for this long is listed for the admin. It usually does every 15 minutes.
SILENT = timedelta(hours=24)

# What the admin page calls each type of health record (`server.TYPES`).
RECORD_NAMES = {
    "steps": "steps", "heart_rate": "heart rate", "resting_heart_rate": "resting heart rate", "hrv": "heart rate variability", "sleep": "sleep",
    "exercise": "exercise", "calories_burned": "calories burned", "blood_glucose": "glucose", "blood_pressure": "blood pressure",
    "weight": "weight", "spo2": "blood oxygen"}

INSTALLED = "installed"
# What became of an update that isn't installed yet: how it reads after "Version 34", and what to ask the owner to do, if anything.
WAITING = {
    "installing": ("was being installed", ""),
    "waits_for_exit": ("is ready", "It installs when their phone hasn’t been used for a while."),
    "not_allowed": ("isn’t allowed to install", "Ask them to open the app and tap “Allow updates”."),
    "needs_ok": ("is waiting for their OK", "Ask them to tap the “Update ready” notification."),
    "play_protect": ("is waiting for an answer", "Ask them to unlock the phone and answer Google Play Protect’s question about Coach."),
    "cancelled": ("was cancelled", "The phone tries again within a day. Ask them to accept it then."),
    "not_downloaded": ("couldn’t be downloaded", "The phone tries again by itself."),
    "damaged": ("arrived damaged", "The phone tries again within a day."),
    "failed": ("couldn’t be installed", "The phone tries again within a day."),
}
OUTCOMES = (INSTALLED, *WAITING)

ALLOW_HEALTH = "Ask them to open the app, tap “Allow health access” and allow everything."


@dataclass(frozen=True)
class Problem:
    """Something on the phone that keeps the app from working, and what to `ask` the owner to do."""
    title: str
    ask: str


@dataclass(frozen=True)
class PhoneReport:
    """A row of `phone_report`. `health_access`: which types the app asks for, and whether it may read each; None, with
    `reads_in_background`, when Health Connect didn't answer the app. `number`: it rises with each report of this phone, in the order they were
    made; 0 from an app that doesn't number them."""
    reported_at: str
    number: int
    health_access: dict[str, bool] | None
    reads_in_background: bool | None
    battery_exempt: bool
    can_notify: bool
    can_install: bool
    app_version: int
    update_version: int | None
    update_outcome: str | None
    update_at: str | None
    maker: str
    model: str
    android: str

    @classmethod
    def of_row(cls, row: tuple) -> "PhoneReport":
        values = dict(zip(COLUMNS, row, strict=True))
        if values["health_access"] is not None:
            values["health_access"] = json.loads(values["health_access"])
            values["reads_in_background"] = bool(values["reads_in_background"])
        return cls(**values | {name: bool(values[name]) for name in ("battery_exempt", "can_notify", "can_install")})

    def row(self) -> dict:
        values = {name: getattr(self, name) for name in COLUMNS}
        access = self.health_access
        return {**{k: int(v) if isinstance(v, bool) else v for k, v in values.items()},
                "health_access": None if access is None else json.dumps(access)}

    @property
    def phone(self) -> str:
        """The phone, as "Samsung SM-S921B, Android 16"."""
        # Some makers put their name in the model too.
        name = self.model if self.model.casefold().startswith(self.maker.casefold()) else f"{self.maker} {self.model}"
        return f"{name[:1].upper()}{name[1:]}, Android {self.android}"

    def problems(self) -> list[Problem]:
        """The settings that are off."""
        found = []
        if self.health_access is None:
            found.append(Problem("Health Connect doesn’t answer the app", "Ask them to restart the phone, then open the app."))
        else:
            refused = [RECORD_NAMES[t] for t, allowed in self.health_access.items() if not allowed]
            if refused and not any(self.health_access.values()):
                found.append(Problem("The app can’t read any health data", ALLOW_HEALTH))
            elif refused:
                found.append(Problem(f"The app can’t read {listed(refused)}", ALLOW_HEALTH))
            if not self.reads_in_background:
                found.append(Problem("The app can’t read health data in the background", ALLOW_HEALTH))
        if not self.battery_exempt:
            found.append(Problem("Battery setting is limiting the app", "Ask them to choose “Unrestricted” in the phone’s battery settings for"
                                 " the app, or to open the app and tap “Allow background sync”."))
        if not self.can_notify:
            found.append(Problem("Notifications are off", "Ask them to open the app and tap “Allow notifications”."))
        if not self.can_install:
            found.append(Problem("The app isn’t allowed to update itself", "Ask them to open the app, tap “Allow updates” and turn on “Allow from"
                                 " this source”."))
        return found

    def app(self, latest: int | None, ago: Callable[[str], str]) -> tuple[str, str]:
        """The app's version and its last update, as a heading and the rest. `latest`: the version published, if any; `ago`: says how long
        ago a time was."""
        behind = latest is not None and latest > self.app_version
        said = f"Version {self.app_version}"
        if self.update_outcome == INSTALLED and self.update_version == self.app_version:
            said += f", installed by itself {ago(self.update_at)}"
        elif self.update_outcome == INSTALLED:
            said += f". Last update: version {self.update_version}, installed {ago(self.update_at)}"
        elif self.update_outcome:
            state, ask = WAITING[self.update_outcome]
            said += f". Last update: version {self.update_version} {state}, {ago(self.update_at)}."
            # What came of an older one doesn't matter any more.
            if ask and self.update_version > self.app_version:
                said += f" {ask}"
        elif behind:
            said += ". It installs the new one by itself"
        return "A newer version of the app is waiting" if behind else "App is up to date" if latest is not None else "App", said


COLUMNS = tuple(f.name for f in fields(PhoneReport))


def read(payload: dict, now: datetime) -> PhoneReport:
    """What the app sent, checked; ApiError(400) for anything else."""
    health, update, phone = (payload.get(name) for name in ("health", "update", "phone"))
    if health is not None and not (isinstance(health, dict) and all(isinstance(v, bool) for v in health.values())):
        raise ApiError(400, "health must say true or false for each type, or be null")
    background = payload.get("background")
    if (health is None) != (background is None):
        raise ApiError(400, "health and background are null together")
    if not isinstance(phone, dict):
        raise ApiError(400, "phone must be {maker, model, android}")
    version = outcome = at = None
    if update is not None:
        if not isinstance(update, dict) or update.get("outcome") not in OUTCOMES:
            raise ApiError(400, f"update must be null or {{version, outcome, at}}, with outcome one of {', '.join(OUTCOMES)}")
        version, outcome, at = _version(update.get("version")), update["outcome"], _time(update.get("at"))
    return PhoneReport(
        reported_at=utc_text(now), number=_number(payload.get("number", 0)),
        # A newer app may ask for a type this server doesn't know.
        health_access=None if health is None else {t: health[t] for t in RECORD_NAMES if t in health},
        reads_in_background=None if health is None else _yes_no(payload, "background"),
        battery_exempt=_yes_no(payload, "battery_exempt"), can_notify=_yes_no(payload, "notifications"), can_install=_yes_no(payload, "installs"),
        app_version=_version(payload.get("version")), update_version=version, update_outcome=outcome, update_at=at,
        maker=_text(phone, "maker"), model=_text(phone, "model"), android=_text(phone, "android"))


def _yes_no(payload: dict, field: str) -> bool:
    if not isinstance(payload.get(field), bool):
        raise ApiError(400, f"{field} must be true or false")
    return payload[field]


def _number(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**63:
        raise ApiError(400, "number must be a whole number")
    return value


def _version(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2**31:
        raise ApiError(400, "version must be a build's number")
    return value


def _time(value) -> str:
    try:
        return utc_text(datetime.fromisoformat(value))
    except (TypeError, ValueError, OverflowError):
        raise ApiError(400, "at must be an ISO time")


def _text(phone: dict, field: str) -> str:
    value = phone.get(field)
    if not isinstance(value, str) or not 0 < len(value) <= 80:
        raise ApiError(400, f"{field} must be 1-80 characters")
    return " ".join(value.split())
