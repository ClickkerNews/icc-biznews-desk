"""Look at a cover photo with a free vision model and say whether it suits an Indian BFSI news story.
Order: Groq's free vision models first (fast, generous limits), then free Gemini as the backup."""
import base64
import io
import os
import re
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

_dead = set()          # providers/models that failed hard in this run
_gem_models = None
_groq_ids = None
_used = 0
MAX_CALLS = int(os.getenv("VISION_MAX_CALLS", "300"))


def _jpeg(img_or_bytes):
    if isinstance(img_or_bytes, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img_or_bytes)).convert("RGB")
    else:
        img = img_or_bytes.convert("RGB")
    img.thumbnail((768, 768))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return base64.b64encode(out.getvalue()).decode()


def _norm(out):
    out["ok"] = bool(out.get("ok"))
    out["problems"] = [] if out["ok"] else [p for p in out.get("problems") or [] if p]
    return out


def _gemini_models(key):
    """Older stable flash models first: the newest ones are the busiest on the free tier."""
    global _gem_models
    if _gem_models is None:
        try:
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": key,
                             "pageSize": 200}, timeout=30)
            r.raise_for_status()
            names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
        except Exception as e:
            log(f"vision: gemini model list failed: {e}")
            names = []
        bad = ("image", "tts", "live", "audio", "embedding", "exp", "learnlm", "gemma", "nano", "preview")
        flash = [n for n in names if "flash" in n and not any(b in n for b in bad)]

        def ver(n):
            v = re.findall(r"(\d+(?:\.\d+)?)", n)
            return float(v[0]) if v else 0.0
        flash.sort(key=lambda n: (ver(n), "lite" in n))  # oldest first, full before lite
        _gem_models = flash + ["gemini-flash-latest", "gemini-flash-lite-latest"]
        log(f"vision: gemini models to try: {_gem_models[:8]}")
    return [m for m in _gem_models if m not in _dead]


def _gemini(data, headline, key):
    global _used
    body = {"contents": [{"role": "user", "parts": [
        {"text": PROMPT.format(headline=headline)},
        {"inline_data": {"mime_type": "image/jpeg", "data": data}}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json", "maxOutputTokens": 400}}
    for model in _gemini_models(key)[:6]:
        for wait in (0, 8, 25):  # 503 = busy, 429 = per-minute limit: wait and retry the same model
            if wait:
                time.sleep(wait)
            _used += 1
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  params={"key": key}, json=body, timeout=60)
            except Exception as e:
                log(f"vision {model}: {e}")
                continue
            if r.status_code in (503, 500, 429):
                log(f"vision {model}: busy ({r.status_code})")
                continue
            if r.status_code in (400, 403, 404):
                _dead.add(model)
                break
            try:
                parts = r.json()["candidates"][0]["content"]["parts"]
                return _norm(writer.parse_json("".join(p.get("text", "") for p in parts if not p.get("thought"))))
            except Exception as e:
                log(f"vision {model}: unreadable answer ({e})")
                break
    return None


def _groq(data, headline, key):
    """Groq's free multimodal models (names change; pick any that says vision / scout / maverick)."""
    global _used, _groq_ids
    if _groq_ids is None:
        try:
            r = requests.get("https://api.groq.com/openai/v1/models", timeout=20,
                             headers={"Authorization": f"Bearer {key}"})
            r.raise_for_status()
            ids = [m["id"] for m in r.json().get("data", []) if m.get("active", True)]
            # named vision models first (Groq's docs list them), then anything whose name suggests vision
            named = [m.strip() for m in os.getenv("GROQ_VISION_MODELS", "qwen/qwen3.8-27b").split(",") if m.strip()]
            _groq_ids = [m for m in named if m in ids] + \
                [i for i in ids if re.search(r"vision|scout|maverick|llava|qwen.*vl|-vl\b", i, re.I) and i not in named]
            log(f"vision: groq vision models: {_groq_ids}")
        except Exception as e:
            log(f"vision: groq model list failed: {e}")
            _groq_ids = []
    models = [i for i in _groq_ids if i not in _dead]
    for model in models[:3]:
        for wait in (0, 10):
            if wait:
                time.sleep(wait)
            _used += 1
            payload = {"model": model, "temperature": 0.1, "max_tokens": 1200,
                       "response_format": {"type": "json_object"},
                       "reasoning_format": "hidden",  # reasoning models: return only the answer
                       "messages": [{"role": "user", "content": [
                           {"type": "text", "text": PROMPT.format(headline=headline)},
                           {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}]}]}
            try:
                r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=60,
                                  headers={"Authorization": f"Bearer {key}"}, json=payload)
                if r.status_code == 400 and "reasoning" in r.text.lower():  # model has no reasoning switch
                    payload.pop("reasoning_format")
                    r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=60,
                                      headers={"Authorization": f"Bearer {key}"}, json=payload)
            except Exception as e:
                log(f"vision groq {model}: {e}")
                continue
            if r.status_code in (429, 500, 503):
                continue
            if r.status_code >= 300:
                log(f"vision groq {model}: {r.status_code} {r.text[:150]}")
                _dead.add(model)
                break
            try:
                return _norm(writer.parse_json(r.json()["choices"][0]["message"]["content"]))
            except Exception as e:
                log(f"vision groq {model}: unreadable answer ({e})")
                break
    return None


def check(img_or_bytes, headline):
    """{'ok': bool, 'seen': str, 'problems': [...]}, or None when no model could answer (never blocks)."""
    if _used >= MAX_CALLS:
        return None
    try:
        data = _jpeg(img_or_bytes)
    except Exception as e:
        log(f"vision: cannot read image ({e})")
        return None
    gkey, qkey = os.getenv("GEMINI_API_KEY", "").strip(), os.getenv("GROQ_API_KEY", "").strip()
    out = _groq(data, headline, qkey) if qkey else None
    if out is not None:
        out["by"] = "groq"
    elif gkey:
        out = _gemini(data, headline, gkey)
        if out is not None:
            out["by"] = "gemini"
    if out is None:
        log("vision check: no model answered for this photo")
    return out
