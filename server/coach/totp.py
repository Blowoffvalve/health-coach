"""The codes an authenticator app shows (RFC 6238: HMAC-SHA1, 6 digits, a new one every 30 seconds)."""
import base64
import hashlib
import hmac
import secrets
from datetime import datetime
from urllib.parse import quote, urlencode

STEP = 30
# A phone's clock may be a little off: the code before and the one after count too.
DRIFT = 1


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def step(at: datetime) -> int:
    """Which 30-second step a time is in."""
    return int(at.timestamp()) // STEP


def code(secret: str, at: datetime) -> str:
    return _code(secret, step(at))


def step_of(secret: str, given: str, at: datetime) -> int | None:
    """Which 30-second step `given` is the code of, around `at`; None if none. A caller that remembers the step can
    refuse a code used before."""
    now = step(at)
    given = "".join(given.split()).encode()
    return next((n for n in range(now - DRIFT, now + DRIFT + 1)
                 if hmac.compare_digest(_code(secret, n).encode(), given)), None)


def setup_link(secret: str, account: str, issuer: str) -> str:
    """The link that adds the secret to an authenticator app on the same phone."""
    return f"otpauth://totp/{quote(f'{issuer}:{account}')}?{urlencode({'secret': secret, 'issuer': issuer}, quote_via=quote)}"


def _code(secret: str, step: int) -> str:
    digest = hmac.digest(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1)
    start = digest[-1] & 15
    return f"{(int.from_bytes(digest[start:start + 4], 'big') & 0x7FFFFFFF) % 10**6:06d}"
