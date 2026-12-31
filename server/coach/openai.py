"""The client for OpenAI's transcription endpoint, which writes down what someone said (#158).

OpenAI neither trains on nor keeps what this endpoint gets: https://developers.openai.com/api/docs/guides/your-data. That holds for this
path only, so nothing else is asked of OpenAI. The key lives only on the server (OPENAI_API_KEY)."""
import http.client
import json
import secrets
import urllib.error
import urllib.request

from coach.model import ModelError

# The models before it shut down on 2027-02-26. Its price is `speech.USD_A_MINUTE`: change them together.
MODEL = "gpt-transcribe"
BASE_URL = "https://api.openai.com/v1"


class OpenAI:
    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: float = 25):
        self.api_key, self.base_url, self.timeout = api_key, base_url.rstrip("/"), timeout

    def write_down(self, recording: bytes) -> str:
        # No `prompt` or `keywords`: a model given an example reading could answer that one to a silent recording.
        fields = (("model", MODEL), ("response_format", "json"), ("languages[]", "en"))
        edge = secrets.token_hex(16)
        body = b"".join((*(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields),
                         f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="said.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode(),
                         recording, f"\r\n--{edge}--\r\n".encode()))
        asked = urllib.request.Request(f"{self.base_url}/audio/transcriptions", data=body, headers={
            "Authorization": f"Bearer {self.api_key}", "Content-Type": f"multipart/form-data; boundary={edge}"})
        # The errors never quote an answer: it may hold what was said.
        try:
            with urllib.request.urlopen(asked, timeout=self.timeout) as answer:
                text = json.loads(answer.read())["text"]
        except urllib.error.HTTPError as e:
            raise ModelError(f"OpenAI said {e.code}") from None
        except (OSError, http.client.HTTPException) as e:
            raise ModelError(f"OpenAI unreachable: {getattr(e, 'reason', e)}") from None
        except (ValueError, KeyError, TypeError):
            raise ModelError("OpenAI's answer was malformed") from None
        if not isinstance(text, str):
            raise ModelError("OpenAI's answer was malformed")
        return text
