"""Refuses to go on hearing guesses at a secret, such as a pairing code, before guessing becomes practical."""
import threading
from datetime import datetime, timedelta
from typing import Callable

# A pairing code is one of 10**8 and lives 10 minutes, so even OVERALL guesses at one are right once in a million.
WINDOW = timedelta(minutes=10)
PER_CALLER = 5
# Reached only from many addresses at once. Far above PER_CALLER, so one caller can't stop everyone else from pairing.
OVERALL = 100


class TooManyGuesses(Exception):
    def __init__(self, wait: timedelta):
        super().__init__(f"too many wrong guesses; wait {wait}")
        self.wait = wait


class GuessLimit:
    """Counts wrong guesses in the last WINDOW, by caller and overall. In memory: a restart forgets them."""

    def __init__(self, clock: Callable[[], datetime]):
        self._clock = clock
        self._lock = threading.Lock()
        self._wrong: list[tuple[datetime, str]] = []

    def guess(self, caller: str, right: Callable[[], bool]) -> bool:
        """Whether the guess is `right()`. At the limit raises TooManyGuesses without asking, so a right guess doesn't
        show either. One guess at a time: guesses sent together can't slip past the count."""
        with self._lock:
            now = self._clock()
            self._wrong = [(at, who) for at, who in self._wrong if at > now - WINDOW]
            theirs = [at for at, who in self._wrong if who == caller]
            for wrong, limit in ((theirs, PER_CALLER), ([at for at, _ in self._wrong], OVERALL)):
                if len(wrong) >= limit:
                    raise TooManyGuesses(wrong[-limit] + WINDOW - now)
            if right():
                return True
            self._wrong.append((now, caller))
            return False
