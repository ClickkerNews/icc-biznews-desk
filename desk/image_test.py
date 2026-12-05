"""One-off test: new AI images from Cloudflare Workers AI (FLUX.1 schnell) for 5 recent stories.

Publishes nothing. Saves the new images and a side-by-side review page (current cover vs new image) in
review/image-test/ in the repo. Needs repository secrets CF_ACCOUNT_ID and CF_API_TOKEN.
Run: Actions > Image test (Cloudflare) > Run workflow.
"""
import base64
import html as H
import io
import os

import requests
from PIL import Image

from . import config, writer
from .util import log, load_json, now_ist

OUT = "review/image-test"
MODEL = "@cf/black-forest-labs/flux-1-schnell"

PROMPT = """You write the picture brief for the cover image of an Indian banking and finance news story.
Headline: "{title}"
Summary: "{desc}"

Describe ONE photorealistic editorial scene that tells a reader at a glance what the story is about.
Rules:
- No real or recognisable people, no faces (hands or people seen from behind are fine).
- No logos, emblems, flags, brand names, institution names, and NO text, letters or numbers anywhere.
- Indian setting where it helps (Indian rupee notes and coins, Mumbai offices, Indian bank branch, kirana store).
- Concrete objects and setting, natural light, shallow depth of field, wide 16:9 composition, magazine quality.
- The scene must not contradict the story (no rising arrow for a fall, no celebration for a penalty).
Return ONLY JSON: {{"prompt": "<60-90 words>", "idea": "<one short line in plain English>"}}"""


def _stories(n=5):
    hist = load_json(config.STATE_FILE, [])
    rows = [h for h in hist if h.get("kind", "story") == "story" and h.get("status") == "live" and h.get("url")
            and not h.get("radar")]
    rows.sort(key=lambda h: h.get("time", ""), reverse=True)
    return rows[:n]


def _generate(prompt):
    acc, tok = os.environ["CF_ACCOUNT_ID"].strip(), os.environ["CF_API_TOKEN"].strip()
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{MODEL}",
                      headers={"Authorization": f"Bearer {tok}"}, json={"prompt": prompt, "steps": 8}, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Cloudflare {r.status_code}: {r.text[:300]}")
    img = Image.open(io.BytesIO(base64.b64decode(r.json()["result"]["image"]))).convert("RGB")
    w, h = img.size
    ch = int(w * 630 / 1200)  # crop to the 1200x630 cover shape, centred
    top = max(0, (h - ch) // 2)
    return img.crop((0, top, w, top + ch)).resize((1200, 630), Image.LANCZOS), (w, h)


def main():
    os.makedirs(OUT, exist_ok=True)
    cards = []
    for n, s in enumerate(_stories(), 1):
        title, desc = s.get("title", ""), s.get("description", "")
        try:
            brief = writer.ask_json(PROMPT.format(title=title, desc=desc), budget=40)
            img, size = _generate(brief["prompt"])
            name = f"{n:02d}.jpg"
            img.save(os.path.join(OUT, name), quality=88)
            log(f"image {n}: {title[:60]} ({size[0]}x{size[1]})")
            cards.append((s, brief, name, ""))
        except Exception as e:
            log(f"image {n} failed: {e}")
            cards.append((s, {}, "", str(e)[:300]))
    rows = []
    for s, b, name, err in cards:
        new = f'<img src="{name}" alt="new">' if name else f"<p class=err>Failed: {H.escape(err)}</p>"
        old = f'<img src="{H.escape(s.get("image") or "")}" alt="current">' if s.get("image") else "<p>(no cover)</p>"
        rows.append(f'<section><h2><a href="{H.escape(s["url"])}">{H.escape(s["title"])}</a></h2>'
                    f'<div class=pair><figure>{old}<figcaption>Current cover</figcaption></figure>'
                    f'<figure>{new}<figcaption>New (Cloudflare FLUX) - {H.escape(b.get("idea", ""))}</figcaption>'
                    f'</figure></div><details><summary>Picture brief</summary><p>{H.escape(b.get("prompt", ""))}</p>'
                    f'</details></section>')
    page = ("<!DOCTYPE html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Image test</title><style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:auto;"
            "padding:16px;background:#f7f4ee}h2{font-size:18px}.pair{display:grid;grid-template-columns:1fr 1fr;"
            "gap:12px}img{width:100%;border-radius:6px}figure{margin:0}figcaption{font-size:13px;color:#555}"
            ".err{color:#b00}section{background:#fff;padding:14px;border-radius:8px;margin:0 0 18px}</style>"
            f"<h1>Cover image test, {now_ist():%d %b %Y %H:%M} IST</h1>" + "".join(rows))
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    log(f"review page: {OUT}/index.html")


if __name__ == "__main__":
    main()
