"""Look at a cover photo with Gemini (free tier) and say whether it suits an Indian BFSI news story."""
import base64
import io
import os
import time

import requests
from PIL import Image

from . import writer
from .util import log

PROMPT = """You check cover photos for ICC BizNews, an Indian banking, NBFC, fintech and insurance news site.
Story headline: "{headline}"

Look at the photo and FAIL it if any of these is true:
- foreign landmark, foreign flag or foreign street scene (for example New York Stock Exchange, Wall Street,
  US or UK flag, London, Dubai skyline) - unless the headline is about that country
- foreign currency notes or coins (US dollar, taka, euro...) - unless the headline is about that currency,
  forex or exchange rates
- a visible logo, brand name or app screen of a specific company, or a specific product that is not the
  story's subject
- a subject that clearly has nothing to do with the story (for example a food stall for a stock-market story)
- a person who could be mistaken for someone named in the headline
- prominent text in a language other than English or an Indian language, or the photo is blurry or mostly empty
Generic or Indian scenes are fine: charts, trading screens, documents, office, bank branch, rupee notes,
coins, calculator, phones without a brand, Indian city or people.

Return ONLY JSON: {{"ok": true, "seen": "what the photo shows, one short line", "problems": ["short reason"]}}"""

_disabled = False
_used = 0
MAX_CALLS = int(os.getenv("VISION_MAX_CALLS", "120"))


def _jpeg(img_or_bytes):
    if isinstance(img_or_bytes, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img_or_bytes)).convert("RGB")
    else:
        img = img_or_bytes.convert("RGB")
    img.thumbnail((768, 768))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return base64.b64encode(out.getvalue()).decode()


def check(img_or_bytes, headline):
    """{'ok': bool, 'seen': str, 'problems': [...]}, or None when the check could not run (never blocks)."""
    global _disabled, _used
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or _disabled or _used >= MAX_CALLS:
        return None
    try:
        data = _jpeg(img_or_bytes)
    except Exception as e:
        log(f"vision: cannot read image ({e})")
        return None
    models = []
    for m in ["gemini-flash-latest"] + writer.available_models(key)[:3]:
        if m not in models:
            models.append(m)
    body = {"contents": [{"role": "user", "parts": [
        {"text": PROMPT.format(headline=headline)},
        {"inline_data": {"mime_type": "image/jpeg", "data": data}}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json", "maxOutputTokens": 400}}
    for model in models:
        for attempt in range(2):
            try:
                _used += 1
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  params={"key": key}, json=body, timeout=60)
                if r.status_code == 429:
                    time.sleep(20)
                    continue
                if r.status_code == 404:
                    break
                r.raise_for_status()
                parts = r.json()["candidates"][0]["content"]["parts"]
                out = writer.parse_json("".join(p.get("text", "") for p in parts if not p.get("thought")))
                out["ok"] = bool(out.get("ok"))
                out["problems"] = [p for p in out.get("problems") or [] if p]
                if out["ok"]:
                    out["problems"] = []
                return out
            except Exception as e:
                log(f"vision {model} failed: {e}")
                time.sleep(3)
    log("vision check unavailable this run")
    _disabled = True
    return None
