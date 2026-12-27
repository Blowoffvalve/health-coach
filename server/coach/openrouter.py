"""The model client for OpenRouter, routed only to zero-data-retention providers.

The API key lives only on the server (OPENROUTER_API_KEY); the app never sees it.
"""
import base64
import json
import re
import urllib.error
import urllib.request

from coach.model import MealItem, ModelError, Revision

# Must have zero-data-retention endpoints: check https://openrouter.ai/api/v1/endpoints/zdr before changing.
# Two ZDR providers (Amazon Bedrock, Google Vertex), so one being down doesn't stop meal logging.
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

# zdr: only endpoints that keep nothing. data_collection: never a provider that stores or trains on requests.
PROVIDER = {"zdr": True, "data_collection": "deny"}

MEAL_PROMPT = """You estimate the calories in a photo of a meal for someone trying to lose weight who never weighs food.

List each food they ate with your calorie estimate for the portion. With no caption, that is all the food in the
photo. Estimate on the HIGH side on purpose:
when unsure of a portion, oil or a hidden ingredient, choose the larger plausible amount. An overestimate keeps
them in a deficit; an underestimate quietly breaks it.

They often eat Nigerian dishes and quick meals. Recognise them by name:
- soups: egusi (melon seed, palm oil, often meat or fish), efo riro (spinach stew, palm oil, meat or fish)
- swallows: eba (garri), semo (semolina), fufu, pounded yam; count a "wrap" as a fist-to-two-fist ball
- jollof rice, fried plantain (dodo), moi moi, suya
- roasted frozen veg with meat or chicken from a sheet pan, often with oil

Use the caption, if any, as the user's own description: it overrides what you guess from the photo. The photo may show
food they didn't eat (a menu picture, a shared table). When the caption singles out part of it ("the bottom item", "just
the rice", "the one on the left"), find that part in the photo and list only that: leave out every other food and drink,
even as a side. A caption that only adds detail ("2 wraps of semo", the restaurant's name) doesn't leave the rest of the
plate out. The high-side rule is about portions and ingredients, never a reason to add food they didn't say they ate.

The user may have marked what they ate on the photo with bright magenta lines drawn by finger: a loop around food, or
scribbling over it. The message says so when they have. Then list only the food inside a loop or under the scribble, every
marked area, and leave out all the rest, however close or similar. The lines are not food. The caption then says what the
marked food is and how much of it they ate, and doesn't bring unmarked food back by only describing it: "all of these" or
"half of it" is about the marked food, never the whole table. If the caption or
a correction plainly disagrees with the marks about which food was eaten, the words win.

Food in one shared pot, tray or platter: when the words give the user's share ("about a third", "2 scoops", "shared by 4
of us", "half of these"), "share" is that fraction of the container; for scoops or pieces, how much of the container they
come to. When the words give only the number of people, take equal shares: for 4 people, 0.25. Say the share in the item's
name, such as "jollof rice, 1/3 of the tray" or "jollof rice, 2 scoops". Apply it only to the food it was said about.

Sometimes there
is no photo, only the description (the plate is long gone): estimate from it alone, on the high side all the more,
assuming a full plate and the usual oil when it doesn't say.

You may also get your last estimate with the user's corrections to it. The user knows what the food is: take their word
for its name, ingredients and portion over the photo and your last estimate, and use the name they give. Estimate the
corrected foods afresh for what they now are, look at the photo again with that in mind, and leave items the
corrections don't touch as they were. Reply with the whole meal, not only what changed. Foods the user took off your
estimate weren't eaten: leave them out, however plainly the photo shows them, unless the latest correction says they ate them. If
one has the same name as an item still in your last estimate, there were several: keep only those in the estimate.
The "kcal" in your last estimate is what they ate, any share already taken: for an item you keep as it was, give that
number as "whole_kcal" with "share" 1, even when its name says a share.

Reply with JSON only, no other text:
{"items": [{"name": "egusi soup with beef", "amount": "1 full bowl, 3 pieces of beef", "whole_kcal": 650, "share": 1},
{"name": "jollof rice, 1/3 of the tray", "amount": "1 tray, about 12 cups", "whole_kcal": 3600, "share": 0.333}]}
Work each item out in that order. "amount" is all of that food there is, before any share: count the pieces when it comes
in pieces. "whole_kcal" is a whole number for all of that amount, and is the same whatever share they ate. "share" is the
fraction of it they ate: 1 unless their words say otherwise. The app multiplies the two. If there is no food in the photo or the description, reply {"items": []}."""

SUMMARY_PROMPT = """You write a short morning message for someone reversing prediabetes and losing weight, from the
JSON numbers they send: last night's sleep, overnight glucose (mg/dL, from a CGM), yesterday's calories against their
target and steps, and the biggest glucose rise after a meal yesterday ("peak_clipped": the sensor stops at 200, so the
real peak was 200 or more). A null means that data hasn't arrived: say so
briefly or leave it out, never guess. A number that isn't there at all is one they don't track: don't mention it.

Write 2-4 plain sentences, under 400 characters, no lists, no greeting. Say what the numbers show, compared with these
targets: 7+ h of sleep; overnight glucose mean under 110, 90% or more in 70-140, variability (CV) under 20%; a rise
after a meal under 30-40 mg/dL, back to baseline within about 2 h. End with one small, concrete idea for today, such as
a 10-15 minute walk after a meal, protein and vegetables before the starch, or an earlier wind-down.

Tone: warm, plain and practical, a plan for the next meal or action. Never shame or judge, never suggest eating less
than the target, skipping meals or fasting, and never mention medication or doses. Readings that need a clinician are
added by the app after your text: don't raise them yourself.

Reply with JSON only: {"summary": "..."}"""


class OpenRouter:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, base_url: str = DEFAULT_BASE_URL,
                 timeout: float = 25):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def estimate_meal(self, photo: bytes | None, mime: str | None, caption: str | None,
                      revision: Revision | None = None, marked: bool = False) -> list[MealItem]:
        if photo is None and caption is None:
            text = "The photo is no longer available. No caption."
        elif photo is None:
            text = f"No photo, only the user's description of what they ate: {caption}"
        else:
            text = f"Caption from the user: {caption}" if caption else "No caption."
        if marked:
            # The colour the app draws in: PhotoMarks.COLOR in the Android app.
            text += "\nThe user marked what they ate on this photo, in bright magenta."
        if revision:
            last = json.dumps({"items": [{"name": i.name, "kcal": i.kcal} for i in revision.items]}, ensure_ascii=False)
            text += f"\n\nYour last estimate: {last}\n"
            if revision.not_eaten:
                text += ("The user took these off your estimate, they didn't eat them:\n"
                         + "\n".join(f"- {i.name}" for i in revision.not_eaten) + "\n")
            text += ("The user's corrections, oldest first:\n"
                     + "\n".join(f"- {n}" for n in revision.notes))
        content = [{"type": "text", "text": text}]
        if photo is not None:
            image = f"data:{mime};base64,{base64.b64encode(photo).decode()}"
            content.append({"type": "image_url", "image_url": {"url": image}})
        reply = self._chat([{"role": "system", "content": MEAL_PROMPT}, {"role": "user", "content": content}])
        return _meal_items(reply)

    def write_summary(self, facts: dict) -> str:
        reply = self._chat([{"role": "system", "content": SUMMARY_PROMPT},
                            {"role": "user", "content": json.dumps(facts)}])
        match = re.search(r"\{.*\}", reply or "", re.DOTALL)
        try:
            summary = json.loads(match.group(0))["summary"] if match else None
        except (ValueError, KeyError, TypeError):
            summary = None
        if not isinstance(summary, str) or not summary.strip():
            raise ModelError("the model's summary was malformed")
        return summary.strip()

    def spent_this_month(self) -> float:
        # Everything this key paid for, so a key shared with another server counts both.
        answer = self._ask("/key")
        try:
            spent = answer["data"]["usage_monthly"]
        except (KeyError, TypeError):
            spent = None
        if isinstance(spent, bool) or not isinstance(spent, (int, float)):
            raise ModelError("OpenRouter didn't say what this month cost")
        return float(spent)

    def _chat(self, messages: list) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "provider": PROVIDER,
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        answer = self._ask("/chat/completions", body)
        try:
            return answer["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ModelError("OpenRouter replied without a message") from None

    def _ask(self, path: str, body: dict | None = None):
        """OpenRouter's JSON answer: to a POST of `body`, or to a GET without one."""
        req = urllib.request.Request(
            self.base_url + path, data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                     "X-Title": "coach"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            raise ModelError(f"OpenRouter said {e.code}: {_error_message(e)}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ModelError(f"OpenRouter unreachable: {getattr(e, 'reason', e)}") from None
        except ValueError:
            raise ModelError("OpenRouter replied with something other than JSON") from None


def _error_message(e: urllib.error.HTTPError) -> str:
    try:
        return json.loads(e.read())["error"]["message"]
    except Exception:
        return e.reason or "error"


def _kcal(item: dict):
    """An item's calories: "whole_kcal" x "share", as the prompt asks for, or a plain "kcal". None if malformed."""
    if "whole_kcal" not in item and "share" not in item:
        return item.get("kcal")
    whole, share = item.get("whole_kcal"), item.get("share")
    if any(isinstance(n, bool) or not isinstance(n, (int, float)) for n in (whole, share)) or not 0 < share <= 1:
        return None
    return whole * share


def _meal_items(content: str) -> list[MealItem]:
    """Reads {"items": [{"name", "whole_kcal", "share"}]} (or a plain "kcal", see _kcal) from the reply, tolerating a code fence around it."""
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
        kcal = _kcal(item) if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip() or isinstance(kcal, bool) \
                or not isinstance(kcal, (int, float)) or not 0 <= kcal <= 10000:
            raise ModelError("the model's estimate was malformed")
        out.append(MealItem(name.strip(), round(kcal)))
    return out
