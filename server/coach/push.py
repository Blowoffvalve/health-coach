"""Sends "there's an alert" to a caregiver's browser through its push service, Google's or Apple's (RFC 8030). The message has no
content at all: the page's own script (`web.PUSH_SCRIPT`) knows the words. So nothing about anyone passes through, and there is
nothing to encrypt; only the sender is signed (VAPID, RFC 8292)."""
import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

# The approved push services (docs/agents/external-services.md): Chrome's and Samsung Internet's, and Safari's. Firefox's isn't one.
SERVICES = ("fcm.googleapis.com", "web.push.apple.com")
# The push service keeps an alert this long for a phone that is off, in seconds, the latest only; a signature lasts as long.
KEEP = SIGNED_FOR = 12 * 60 * 60


class PushError(Exception):
    """The push service didn't take it; it can be tried again. The message never holds the browser's address."""


class Gone(PushError):
    """The browser doesn't want messages any more."""


def is_allowed(endpoint: str) -> bool:
    """Whether a browser's address is an approved push service's: the server sends a request to it."""
    try:
        url = urlsplit(endpoint)
        return url.scheme == "https" and url.netloc in SERVICES and len(endpoint) <= 1000 and endpoint.isascii() and endpoint.isprintable()
    except ValueError:
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class WebPush:
    def __init__(self, key_file: Path, site: str, timeout: float = 10):
        """`key_file`: this server's signing key, made if it isn't there. A new key would silence every browser signed up so far.
        `site`: the web pages' address, which tells the push service who sends. ImportError without `cryptography`."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self._site, self._timeout = site, timeout
        if not key_file.exists():
            pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
            # Complete before it has its name, and never readable by anyone else.
            making = key_file.with_name(f"{key_file.name}.{os.getpid()}")
            with open(os.open(making, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(pem)
            os.replace(making, key_file)
        self._key = serialization.load_pem_private_key(key_file.read_bytes(), None)
        # What a browser signs up with.
        self.public_key = _b64(self._key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def _signature(self, endpoint: str) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, utils
        url = urlsplit(endpoint)
        claims = {"aud": f"{url.scheme}://{url.netloc}", "exp": int(time.time()) + SIGNED_FOR, "sub": self._site}
        text = ".".join(_b64(json.dumps(part).encode()) for part in ({"typ": "JWT", "alg": "ES256"}, claims))
        r, s = utils.decode_dss_signature(self._key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{text}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"

    def send(self, endpoint: str) -> None:
        """Gone if the browser signed off, PushError if it should be tried again."""
        request = urllib.request.Request(endpoint, data=b"", method="POST", headers={
            "TTL": str(KEEP), "Urgency": "high", "Topic": "alert", "Content-Length": "0", "User-Agent": "coach-server",
            "Authorization": f"vapid t={self._signature(endpoint)}, k={self.public_key}"})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout):
                pass
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                raise Gone(f"the push service said {e.code}") from None
            raise PushError(f"the push service said {e.code}") from None
        except OSError as e:
            raise PushError(f"the push service can't be reached ({type(e).__name__})") from None
