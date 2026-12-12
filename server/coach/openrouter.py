"""The model client for OpenRouter, routed only to zero-data-retention providers.

The API key lives only on the NAS (OPENROUTER_API_KEY); the app never sees it.
"""
import base64
import json
import re
import urllib.error
import urllib.request

from coach.model import MealItem, ModelError

# Must have zero-data-retention endpoints: check https://openrouter.ai/api/v1/endpoints/zdr before changing.
# Two ZDR providers (Amazon Bedrock, Google Vertex), so one being down doesn't stop meal logging.
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

# zdr: only endpoints that keep nothing. data_collection: never a provider that stores or trains on requests.
PROVIDER = {"zdr": True, "data_collection": "deny"}

MEAL_PROMPT = """You estimate the calories in a photo of a meal for someone trying to lose weight who never weighs food.

List each food you can see with your calorie estimate for the portion shown. Estimate on the HIGH side on purpose:
when unsure of a portion, oil or a hidden ingredient, choose the larger plausible amount. An overestimate keeps
them in a deficit; an underestimate quietly breaks it.

They often eat Nigerian dishes and quick meals. Recognise them by name:
- soups: egusi (melon seed, palm oil, often meat or fish), efo riro (spinach stew, palm oil, meat or fish)
- swallows: eba (garri), semo (semolina), fufu, pounded yam; count a "wrap" as a fist-to-two-fist ball
- jollof rice, fried plantain (dodo), moi moi, suya
- roasted frozen veg with meat or chicken from a sheet pan, often with oil

Use the caption, if any, as the user's own description: it overrides what you guess from the photo. Sometimes there
is no photo, only the description (the plate is long gone): estimate from it alone, on the high side all the more,
assuming a full plate and the usual oil when it doesn't say.

Reply with JSON only, no other text:
{"items": [{"name": "egusi soup with beef", "kcal": 650}, {"name": "eba, 2 wraps", "kcal": 720}]}
"kcal" is a whole number for that item's portion. If there is no food in the photo or the description, reply {"items": []}."""


class OpenRouter:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, base_url: str = DEFAULT_BASE_URL,
                 timeout: float = 25):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def estimate_meal(self, photo: bytes | None, mime: str | None, caption: str | None) -> list[MealItem]:
        if photo is None:
            content = [{"type": "text", "text": f"No photo, only the user's description of what they ate: {caption}"}]
        else:
            text = f"Caption from the user: {caption}" if caption else "No caption."
            image = f"data:{mime};base64,{base64.b64encode(photo).decode()}"
            content = [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": image}}]
        reply = self._chat([{"role": "system", "content": MEAL_PROMPT}, {"role": "user", "content": content}])
        return _meal_items(reply)

    def _chat(self, messages: list) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "provider": PROVIDER,
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                     "X-Title": "coach"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                answer = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise ModelError(f"OpenRouter said {e.code}: {_error_message(e)}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ModelError(f"OpenRouter unreachable: {getattr(e, 'reason', e)}") from None
        except ValueError:
            raise ModelError("OpenRouter replied with something other than JSON") from None
        try:
            return answer["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ModelError("OpenRouter replied without a message") from None


def _error_message(e: urllib.error.HTTPError) -> str:
    try:
        return json.loads(e.read())["error"]["message"]
    except Exception:
        return e.reason or "error"


def _meal_items(content: str) -> list[MealItem]:
    """Reads {"items": [{"name", "kcal"}]} from the reply, tolerating a code fence around it."""
    match = re.search(r"\{.*\}", content or "", re.DOTALL)
    try:
        items = json.loads(match.group(0))["items"] if match else None
    except (ValueError, KeyError, TypeError):
        items = None
    if not isinstance(items, list) or not items:
        raise ModelError("the model found no food in the photo or description")
    out = []
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        kcal = item.get("kcal") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip() or isinstance(kcal, bool) \
                or not isinstance(kcal, (int, float)) or not 0 <= kcal <= 10000:
            raise ModelError("the model's estimate was malformed")
        out.append(MealItem(name.strip(), round(kcal)))
    return out
