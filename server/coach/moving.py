"""Moving to a new phone without the admin (#75).

The old phone shows a code, the new one scans it and is given a number, and the old one picks that number out of three.
Only the right pick pairs the new phone, so a photo of the code is worth nothing. A wrong one cancels.

In memory: a move lasts minutes, and one that a restart forgets is started again. The new phone gets its app token when it
scans, but it opens nothing until the pick stores it as a paired phone's."""
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from coach.errors import ApiError
from coach.store import hashed

# How long the code can be scanned, and then how long its number can be picked.
LASTS = timedelta(minutes=30)
NUMBERS = range(10, 100)
CHOICES = 3

# What a pick came to.
MOVED, WRONG, EXPIRED, NOT_SCANNED = "moved", "wrong", "expired", "not scanned"


@dataclass
class _Move:
    """`code` and `token` are hashes; no `token` until a phone has scanned the code."""
    code: str
    expires: datetime
    token: str | None = None
    number: int | None = None
    choices: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Scanned:
    token: str
    number: int


class Moves:
    def __init__(self, coach):
        self._coach = coach
        self._lock = threading.Lock()
        self._by_person: dict[int, _Move] = {}  # one each: starting again ends the last

    def start(self, person: int) -> tuple[str, datetime]:
        """A new code for the person's phone to show, and until when it works."""
        code, expires = secrets.token_urlsafe(32), self._coach.clock() + LASTS
        with self._lock:
            self._by_person[person] = _Move(hashed(code), expires)
        return code, expires

    def is_open(self, code: str) -> bool:
        """Whether the code belongs to a move under way, scanned or not."""
        with self._lock:
            return self._find(code=hashed(code)) is not None

    def scan(self, code: str) -> Scanned | None:
        """The new phone scanned the code; None if it has ended. ApiError(409) if a phone has scanned it already."""
        with self._lock:
            move = self._find(code=hashed(code))
            if move is None:
                return None
            if move.token is not None:
                raise ApiError(409, "a phone has already used this code; start again on your old phone")
            token = secrets.token_urlsafe(32)
            move.token, move.expires = hashed(token), self._coach.clock() + LASTS
            move.choices = secrets.SystemRandom().sample(NUMBERS, CHOICES)
            move.number = secrets.choice(move.choices)
            return Scanned(token, move.number)

    def number(self, token: str) -> int | None:
        """The number the new phone shows; None if no move of its is under way."""
        with self._lock:
            move = self._find(token=hashed(token))
            return move.number if move else None

    def choices(self, person: int) -> tuple[list[int] | None, datetime | None]:
        """The numbers for the old phone to pick from, None until a phone has scanned the code, and until when; (None, None)
        with no move under way."""
        with self._lock:
            move = self._live(person)
            return (move.choices or None, move.expires) if move else (None, None)

    def pick(self, person: int, number: int) -> str:
        """The old phone's pick: MOVED pairs the new phone in its place, and WRONG cancels."""
        with self._lock:
            move = self._live(person)
            if move is None:
                return EXPIRED
            if move.token is None:
                return NOT_SCANNED
            if number == move.number:
                self._coach.replace_phone(person, move.token)
            del self._by_person[person]
            return MOVED if number == move.number else WRONG

    def _live(self, person: int) -> _Move | None:
        now = self._coach.clock()
        self._by_person = {p: move for p, move in self._by_person.items() if move.expires > now}
        return self._by_person.get(person)

    def _find(self, **secret: str) -> _Move | None:
        """The live move with this hash of a `code` or `token`."""
        (kind, value), = secret.items()
        return next((move for person in list(self._by_person) if (move := self._live(person)) and getattr(move, kind) == value), None)
