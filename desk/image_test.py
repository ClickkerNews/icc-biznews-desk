"""Test 2: per-story AI covers from Cloudflare Workers AI, two models, better picture briefs, text check.

Publishes nothing. For the 5 most recent stories it writes one picture brief (varied look, positive wording,
exact short text only from the story), makes the image with FLUX.1 schnell and with FLUX.2 klein 4B (both
Apache-2.0, free daily allowance), then asks Gemini (free) to read every word on each image. The review page
is saved in review/image-test/ in the repo.
Needs repository secrets CF_ACCOUNT_ID, CF_API_TOKEN (and the robot's GEMINI_API_KEY / GROQ_API_KEY).
"""
import base64
import html as H
import io
import json
import os
import re

import requests
from PIL import Image

from . import config, writer
from .util import log, load_json, now_ist

OUT = "review/image-test"
MODELS = [("FLUX.2 klein 4B", "@cf/black-forest-labs/flux-2-klein-4b", "form")]

# One look per story, rotating, so the covers do not all look alike.
LOOKS = [
    "wide establishing shot, bright clear daylight, natural true-to-life colours",
    "top-down flat lay on a clean light surface, soft even studio light, fresh bright colours",
    "close-up macro detail with a blurred background, golden-hour warm side light",
    "street-level documentary shot in an Indian city, overcast monsoon light, cool blue-grey tones",
    "interior shot of a modern bright office or branch, cool white light, clean minimal colours",
    "low-angle shot looking up, blue sky, crisp contrast",
    "night scene with city lights and reflections, deep blues with warm highlights",
]

PROMPT = """You write the image prompt for the cover picture of a news story on an Indian banking and finance site.
The picture is made by an image AI (FLUX). Write it like a photo editor briefing a photographer.

Story headline: "{title}"
Story summary: "{desc}"
Look for this picture: {look}
Recent covers already used (do NOT repeat their main object or setting): {recent}

How to write it:
1. Choose the SETTING from what the story is about (pick the closest, or something equally concrete):
   - curbs, penalty or trouble at a bank: the bank branch seen from the street, a queue outside, a closed shutter
   - deposits, savings, loans for people: a family at a home table, a bank branch counter, a shop owner
   - rates, policy, liquidity, bonds, debt, FPI: a city financial district, a trading floor, a skyline at work
   - markets, shares, IPOs: a trading floor, a street outside a stock exchange-like building, a busy office
   - court cases, prosecution, regulator orders: a courtroom corridor, a court building with steps, case files
   - deals, licences, mergers, company news: a modern company office, a boardroom, a handshake in an office
   - payments, fintech, UPI: a busy market stall, a kirana shop, a commuter on a street
   - farm, rural, MSME: farmland, a small workshop, a village market
   - trade, exports, imports, oil: a container port, a cargo ship, a factory floor
2. One clear main subject, then setting, then camera and light (follow the Look). 45-75 words, plain words.
3. Describe only what IS in the picture. Objects plain and unbranded. Never mention banknotes, cards, logos,
   seals, emblems, crests, flags, posters, screens with words, crypto coins.
4. Envelopes and desk nameplates are overused: use them only if nothing else fits.
5. Text is optional: at most one short sign, written exactly in double quotes, using only an institution named
   in the headline (e.g. a building sign that reads "SEBI"). No other words or numbers anywhere.
6. People: welcome as small figures, from behind or far away, or hands. No faces in close-up.
7. Stay within the story's facts.

Return ONLY JSON: {{"prompt": "...", "text": "<the quoted words, or empty>", "idea": "<one short line>",
"object": "<main object or setting in 2-4 words>"}}"""

BANNED = re.compile(r"banknote|currency note|rupee note|\bnotes?\b|₹|\bcards?\b|logo|emblem|seal|flag|poster|"
                    r"bitcoin|crypto|smartphone screen|screen (show|display)|newspaper|headline", re.I)

CHECK = """Read this image carefully. List EVERY word, letter group or number visible anywhere in it, in ANY
language or script (English, Hindi/Devanagari, others), exactly as written, even if misspelt. Also say whether you see any logo, brand mark, emblem, crest or
coat of arms, and whether any human face is clearly visible.
Return ONLY JSON: {"words": ["..."], "logo": true/false, "face": true/false}"""


def _stories(n=5):
    hist = load_json(config.STATE_FILE, [])
    rows = [h for h in hist if h.get("kind", "story") == "story" and h.get("status") == "live" and h.get("url")
            and not h.get("radar")]
    rows.sort(key=lambda h: h.get("time", ""), reverse=True)
    return rows[:n]


def _brief(title, desc, look, recent):
    b = {}
    for attempt in range(3):
        extra = "" if not attempt else ("\nYour last prompt mentioned something banned (notes, cards, logos, seals, "
                                        "screens with words, crypto). Write it again without it.")
        b = writer.ask_json(PROMPT.format(title=title, desc=desc, look=look, recent=", ".join(recent) or "none")
                            + extra, budget=40)
        if b.get("prompt") and not BANNED.search(b["prompt"]):
            return b
        log(f"brief rejected: {b.get('prompt', '')[:120]}")
    return b


def _crop(raw):
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = img.size
    ch = int(w * 630 / 1200)
    if ch <= h:
        top = (h - ch) // 2
        img = img.crop((0, top, w, top + ch))
    return img.resize((1200, 630), Image.LANCZOS), (w, h)


def _generate(model_id, kind, prompt):
    acc, tok = os.environ["CF_ACCOUNT_ID"].strip(), os.environ["CF_API_TOKEN"].strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model_id}"
    hdr = {"Authorization": f"Bearer {tok}"}
    if kind == "json":
        r = requests.post(url, headers=hdr, json={"prompt": prompt, "steps": 8}, timeout=120)
    else:  # FLUX.2 models take multipart form data, even for a prompt only
        r = requests.post(url, headers=hdr, timeout=180,
                          files={"prompt": (None, prompt), "width": (None, "1200"), "height": (None, "640")})
    if r.status_code != 200:
        raise RuntimeError(f"Cloudflare {r.status_code}: {r.text[:300]}")
    return _crop(base64.b64decode(r.json()["result"]["image"]))


def _read_text(img):
    """Gemini (free) reads every word on the image. Returns dict or {} when unavailable."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return {}
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    body = {"contents": [{"parts": [{"text": CHECK},
                                    {"inline_data": {"mime_type": "image/jpeg",
                                                     "data": base64.b64encode(buf.getvalue()).decode()}}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    for model in ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest"]:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              params={"key": key}, json=body, timeout=60)
            if r.status_code != 200:
                continue
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(txt)
        except Exception:
            continue
    return {}


def _verdict(check, allowed):
    if not check:
        return "not checked", "#888"
    words = [w for w in check.get("words", []) if str(w).strip()]
    ok_words = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", allowed or "")}
    def fine(t):
        t = t.lower()
        return t in ok_words or any(len(t) >= 2 and o.startswith(t) for o in ok_words)  # "SEB" behind a gavel
    bad = [w for w in words if not re.findall(r"[A-Za-z0-9]+", str(w))
           or any(not fine(t) for t in re.findall(r"[A-Za-z0-9]+", str(w)))]
    probs = []
    if bad:
        probs.append("unexpected text: " + ", ".join(map(str, bad[:6])))
    if check.get("logo"):
        probs.append("logo/emblem seen")
    if check.get("face"):
        probs.append("face visible")
    return ("PASS" if not probs else "REJECT: " + "; ".join(probs)), ("#0a7a3a" if not probs else "#b00020")


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in os.listdir(OUT):
        if f.endswith(".jpg"):
            os.remove(os.path.join(OUT, f))
    sections, tally, recent = [], {m[0]: 0 for m in MODELS}, []
    for n, s in enumerate(_stories(), 1):
        title, desc = s.get("title", ""), s.get("description", "")
        look = LOOKS[(n - 1) % len(LOOKS)]
        b = _brief(title, desc, look, recent)
        recent.append(b.get("object", ""))
        figs = []
        for label, model_id, kind in MODELS:
            name = f"{n:02d}.jpg"
            try:
                try:
                    img, size = _generate(model_id, kind, b.get("prompt", title))
                except RuntimeError as e:
                    if "flagged" not in str(e):
                        raise
                    log("Cloudflare flagged the prompt; trying a plainer one")
                    img, size = _generate(model_id, kind, re.sub(r'"[^"]*"', "", b.get("prompt", title)))
                img.save(os.path.join(OUT, name), quality=88)
                verdict, colour = _verdict(_read_text(img), b.get("text", ""))
                tally[label] += verdict == "PASS"
                log(f"{n} {label}: {verdict}")
                figs.append(f'<figure><img src="{name}"><figcaption><b>{label}</b> · '
                            f'<span style="color:{colour}">{H.escape(verdict)}</span></figcaption></figure>')
            except Exception as e:
                log(f"{n} {label} failed: {e}")
                figs.append(f"<figure><p class=err>{label} failed: {H.escape(str(e)[:250])}</p></figure>")
        sections.append(f'<section><h2>{n}. <a href="{H.escape(s["url"])}">{H.escape(title)}</a></h2>'
                        f'<p class=idea><b>Idea:</b> {H.escape(b.get("idea", ""))} · <b>Look:</b> {H.escape(look)}'
                        f'</p><div class=pair>{"".join(figs)}</div><details><summary>Prompt sent</summary>'
                        f'<p>{H.escape(b.get("prompt", ""))}</p></details></section>')
    score = " · ".join(f"{k}: {v}/5 passed the text check" for k, v in tally.items())
    page = ("<!DOCTYPE html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Image test 3</title><style>body{font-family:system-ui,sans-serif;max-width:1150px;margin:auto;"
            "padding:16px;background:#f4f4f2}h2{font-size:17px}.pair{display:grid;grid-template-columns:1fr;max-width:760px;"
            "gap:10px}img{width:100%;border-radius:6px}figure{margin:0}figcaption{font-size:13px}.idea{font-size:13px;"
            "color:#444}.err{color:#b00}section{background:#fff;padding:14px;border-radius:8px;margin:0 0 16px}</style>"
            f"<h1>Cover image test 3, {now_ist():%d %b %Y %H:%M} IST</h1><p>{H.escape(score)}</p>" + "".join(sections))
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    log(score)


if __name__ == "__main__":
    main()
