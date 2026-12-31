"""What someone says to the app (#158): the recording, what writing it down costs, and the blood pressure in the words.

The words come from a model (`coach/openai.py`); what they mean is worked out here, by rules, so that nothing is guessed: whatever isn't
plainly two numbers is no reading, and the app asks again."""
import io
import math
import re
import wave
from typing import Protocol

from coach.blood_pressure import problem_with
from coach.errors import ApiError

# The longest recording taken, in seconds; the app stops sooner.
LONGEST = 30
# What a minute costs, in US dollars: https://developers.openai.com/api/docs/pricing, 2026-12-30.
USD_A_MINUTE = 0.0045


class SpeechClient(Protocol):
    """The one boundary to the service that writes speech down. Tests swap in a fake."""

    def write_down(self, recording: bytes) -> str:
        """The words in a WAV recording. ModelError if there is no answer."""


def cost(recording: bytes) -> float:
    """What writing down a WAV recording costs, by the second begun. ApiError(400) if it isn't one, or too long."""
    try:
        with wave.open(io.BytesIO(recording)) as w:
            # What is there, not what its header says.
            seconds = len(w.readframes(w.getnframes())) / (w.getframerate() * w.getsampwidth() * w.getnchannels())
    except (wave.Error, EOFError, ZeroDivisionError):
        raise ApiError(400, "audio must be a WAV recording") from None
    if not 0 < seconds <= LONGEST:
        raise ApiError(400, f"audio must be at most {LONGEST} seconds")
    return math.ceil(seconds) / 60 * USD_A_MINUTE


ONES = {word: n for n, word in enumerate("one two three four five six seven eight nine".split(), 1)}
TEENS = {word: n for n, word in enumerate("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 10)}
TENS = {word: n * 10 for n, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
NUMBERS = {**ONES, **TEENS, **TENS, "zero": 0, "fourty": 40}
ZERO = {"oh", "o"}  # only inside a number: "one oh five"
# What may stand between the two numbers.
BETWEEN = {"over", "by", "on", "upon", "and", "the", "is", "lower", "bottom", "number", "diastolic", ",", ".", "/"}
# Words that mean the numbers aren't sure, or not what was read.
UNSURE = {"about", "around", "roughly", "nearly", "almost", "maybe", "perhaps", "probably", "something", "or", "not", "no", "sorry", "wait", "actually", "between", "above",
          "below", "under", "plus", "minus", "point", "thousand", "than"}


def reading_in(said: str) -> tuple[int, int] | None:
    """The systolic and diastolic in what someone said, or None unless there are exactly two numbers and they can be a reading."""
    # "1:35" is how a model may write "one thirty-five".
    words = re.findall(r"\d+(?:[.:]\d+)+|[^\W_]+(?:['’][^\W_]+)*|[,./]", said.lower())
    if UNSURE & set(words):
        return None
    runs, between = [], []
    for i, word in enumerate(words):
        inside = i > 0 and bool(runs) and not between
        following = words[i + 1] if i + 1 < len(words) else ""
        if (word[0].isdigit() or word in NUMBERS or word in ZERO and inside or word == "hundred" or word == "a" and following == "hundred"
                or word == "and" and inside and words[i - 1] == "hundred" and (following[:1].isdigit() or following in NUMBERS)):
            if between or not runs:
                if len(runs) == 2 or runs and not BETWEEN.issuperset(between):
                    return None
                runs.append([])
                between = []
            runs[-1].append(word)
        elif runs:
            between.append(word)
    if len(runs) == 1 and [len(w) for w in runs[0]] in ([3, 2], [3, 3]) and all(w.isdecimal() for w in runs[0]):
        runs = [[w] for w in runs[0]]  # "135 82"
    if len(runs) != 2:
        return None
    upper, lower = map(_number, runs)
    return None if problem_with(upper, lower) else (upper, lower)


def _number(words: list[str]) -> int | None:
    """What a number's words say, up to 999: "one thirty five", "a hundred and thirty-five", "1 35", "one three five" and "135" alike."""
    if len(words) == 1 and (clock := re.fullmatch(r"([1-9]):([0-5]\d)", words[0])):
        return int(clock[1] + clock[2])
    if len(words) == 1 and re.fullmatch(r"[1-9]\d{1,2}", words[0], re.ASCII):
        return int(words[0])
    values = [_value(w) for w in words]
    if "hundred" in words:
        if words[1:2] != ["hundred"]:
            return None
        hundreds = 1 if words[0] == "a" else values[0]
        rest = values[3:] if words[2:3] == ["and"] else values[2:]
        below = _below_100(rest) if rest else 0
        return hundreds * 100 + below if hundreds in range(1, 10) and below is not None else None
    if None in values:
        return None
    if len(values) in (2, 3) and all(v < 10 for v in values) and values[0]:
        return int("".join(map(str, values)))
    if len(values) > 1 and 1 <= values[0] < 10:
        below = _below_100(values[1:])
        return values[0] * 100 + below if below is not None and below >= 10 else None
    return _below_100(values)


def _value(word: str) -> int | None:
    return 0 if word in ZERO else NUMBERS[word] if word in NUMBERS else int(word) if re.fullmatch(r"\d|[1-9]\d", word, re.ASCII) else None


def _below_100(values: list[int | None]) -> int | None:
    match values:
        case [int(n)]:
            return n
        case [int(tens), int(ones)] if tens in TENS.values() and 0 < ones < 10:
            return tens + ones
    return None
