"""Moving to a new phone without the admin (#75).

The old phone shows a code, the new one scans it and is given a number, and the old one picks that number out of three.
Only the right pick pairs the new phone, so a photo of the code is worth nothing. A wrong one cancels.

In memory: a move lasts minutes, and one that a restart forgets is started again. The new phone makes its own app token and
sends it with the code, so asking again after a lost answer gives the same number. The token opens nothing until the pick
stores it as a paired phone's."""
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
            return self._find(code) is not None

    def scan(self, code: str, token: str) -> int | None:
        """The number for the new phone that scanned the code to show, the same each time it asks with its `token`; None if the
        move has ended. ApiError(409) if another phone scanned it."""
        with self._lock:
            move = self._find(code)
            if move is None:
                return None
            if move.token is None:
                move.token, move.expires = hashed(token), self._coach.clock() + LASTS
                move.choices = secrets.SystemRandom().sample(NUMBERS, CHOICES)
                move.number = secrets.choice(move.choices)
            elif move.token != hashed(token):
                raise ApiError(409, "another phone has used this square")
            return move.number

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

    def _find(self, code: str) -> _Move | None:
        now, wanted = self._coach.clock(), hashed(code)
        return next((move for move in self._by_person.values() if move.code == wanted and move.expires > now), None)
