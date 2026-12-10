"""Cover test (bijlinews method): close-up objects + caption style B, for one day's stories.

Publishes nothing and changes no post. For each live story of the chosen day it writes a picture brief
(close-up objects, a short caption hook), makes the picture with Cloudflare FLUX.2 klein, has it judged by a
Cloudflare vision model (score 0-10, pass at 6), tries a second scene if the first fails, and draws caption
style B on the best one. Everything is saved in review/cover-test/ in this repo for the owner to look at.

Run:  python -m desk.cover_test          (env STORY_DATE=YYYY-MM-DD, default today in IST)
Needs CF_ACCOUNT_ID, CF_API_TOKEN and the robot's GROQ_API_KEY / GEMINI_API_KEY.
"""
import base64
import html as H
import io
import json
import os
import re

import requests
from PIL import Image, ImageDraw, ImageFont

from . import writer
from .util import log, load_json, now_ist

OUT = "review/cover-test"
CF = "https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
IMAGE_MODEL = os.getenv("CF_IMAGE_MODEL", "@cf/black-forest-labs/flux-2-klein-4b")
CHECK_MODEL = os.getenv("CF_CHECK_MODEL", "@cf/meta/llama-4-scout-17b-16e-instruct")
MIN_SCORE = int(os.getenv("MIN_IMAGE_SCORE") or "6")

W, HT = 1200, 675
NAVY, GOLD, WHITE, SHADE = (17, 32, 58), (212, 168, 67), (255, 255, 255), (8, 14, 28)
KICKERS = ["RBI", "BANKING", "MARKETS", "BONDS", "MUTUAL FUNDS", "INSURANCE", "ECONOMY", "GLOBAL",
           "FINTECH", "NBFC", "IPO", "GOLD", "PERSONAL FINANCE", "REGULATION"]

STYLE = ("Photorealistic editorial close-up photograph, shallow depth of field, soft natural light, wide 16:9, "
         "Indian setting and Indian objects (rupee coins, Indian office desk). Any paper, screen or sign is out "
         "of focus with no readable text, no words, no letters, no numbers, no logos, no flags, no watermarks. "
         "No faces; hands only if needed. No banknotes.")

BRIEF = """You choose the cover picture for a story on ICC BizNews, an Indian banking and finance news site.
Headline: "{title}"
Summary: "{desc}"
Site section: {section}

Return ONLY JSON with these keys:
- "kicker": one of {kickers} that best fits the story.
- "hook": the caption printed on the picture: a short hook of at most 40 characters, in plain English, taken from
  the headline's facts (e.g. "IRDAI may raise commission caps to 10%"). Never a person's name. Any number in
  it must be written exactly as in the headline. Not the full headline.
- "direction": "down" if the story is about something falling or cut, "up" if rising or hiked, else "none".
- "scene_en": ONE sentence for a close-up still-life photo of 2-4 concrete, plain, unbranded objects that stand
  for THIS story (insurance -> policy folder, pen, calculator; mutual funds -> passbook, rupee coins, phone with a
  chart; AI rules -> laptop with circuit patterns, rule book; gold -> gold coins on a jeweller's scale).
  No faces, no buildings, no wide office or trading-room scenes, no landmarks, no readable text, no logos,
  no banknotes (use rupee coins). If a chart is shown, say its direction: a falling red line for a fall, a
  rising green line for a rise.
- "scene2_en": a different, simpler close-up of OTHER objects, for a second try."""

CHECK = """You are the photo editor of an Indian banking and finance news website. Judge this AI image as the cover
for this story: "{title}"
Reject it (ok=false) if ANY of these is true:
- it shows a logo, flag, emblem or agency name, or anything that looks like another country's branding;
- it has prominent readable or garbled text, letters, numbers or signs (small blurred text is fine);
- it shows banknotes or paper currency of any country (coins are fine);
- it shows a chart whose direction contradicts the story ({direction});
- it shows a recognisable face, or people in masks;
- it looks clearly foreign when the story is about India;
- it has obvious AI defects (extra fingers, melted or warped objects, impossible shapes);
- it is unrelated to the story's subject or misleading.
This is a SYMBOLIC illustration: the real people and places are never shown, and that is correct. Objects that
match the story's subject are a GOOD fit (score 6-8; 9-10 only if also specific to this story).
Return only JSON: {{"ok": true or false, "score": 0-10 for how well it fits the story, "reason": "short"}}"""


def _cf(model, **kw):
    acc, tok = os.environ["CF_ACCOUNT_ID"].strip(), os.environ["CF_API_TOKEN"].strip()
    return requests.post(CF.format(acc=acc, model=model), headers={"Authorization": f"Bearer {tok}"},
                         timeout=180, **kw)


def generate(prompt):
    r = _cf(IMAGE_MODEL, files={"prompt": (None, prompt), "width": (None, "1200"), "height": (None, "672")})
    if r.status_code != 200:
        raise RuntimeError(f"Cloudflare {r.status_code}: {r.text[:200]}")
    return base64.b64decode(r.json()["result"]["image"])


def _small(raw):
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    im.thumbnail((768, 768))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def check(raw, title, direction):
    d = {"down": "the story is about a fall, so a rising chart is wrong",
         "up": "the story is about a rise, so a falling chart is wrong"}.get(direction, "no direction")
    body = {"messages": [{"role": "user", "content": [
        {"type": "text", "text": CHECK.format(title=title, direction=d)},
        {"type": "image_url", "image_url": {"url": _small(raw)}}]}], "max_tokens": 200, "temperature": 0}
    try:
        r = _cf(CHECK_MODEL, json=body)
        if r.status_code != 200:
            return None, 0, f"checker HTTP {r.status_code}"
        res = r.json().get("result") or {}
        text = res.get("response") or ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        m = re.search(r"\{.*\}", text if isinstance(text, str) else json.dumps(text), re.S)
        data = json.loads(m.group(0)) if m else {}
        return bool(data.get("ok")), int(data.get("score") or 0), str(data.get("reason", ""))[:160]
    except Exception as e:
        return None, 0, f"checker failed: {e}"


def _as_dict(x):
    while isinstance(x, list) and x:
        x = x[0]
    return x if isinstance(x, dict) else {}


def clean_hook(hook, title):
    """At most ~44 characters; every number must appear in the headline; else a cut of the headline."""
    hook = re.sub(r"\s+", " ", str(hook or "")).strip().strip('"')
    nums = re.findall(r"\d[\d,.]*", hook)
    if hook and len(hook) <= 46 and all(n.rstrip(".,") in title for n in nums):
        return hook
    words, out = (title or "").split(), ""
    for w in words:
        if len(out) + len(w) + 1 > 42:
            break
        out = (out + " " + w).strip()
    while out and out.split()[-1].lower().strip(",:") in ("to", "in", "as", "at", "for", "of", "by", "and", "may",
                                                          "the", "a", "on", "with", "from", "-", "\u2013"):
        out = " ".join(out.split()[:-1])
    return out


# ---------- caption style B ----------
def _font(size, weight):
    p = os.path.join(os.getenv("FONT_DIR", "fonts"), "Inter.ttf")
    try:
        f = ImageFont.truetype(p, size)
        try:
            f.set_variation_by_name(weight)
        except Exception:
            pass
        return f
    except Exception:
        try:
            return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
        except Exception:
            return ImageFont.load_default()


def _wrap(d, text, font, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def caption_b(raw, kicker, hook):
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    s = max(W / im.width, HT / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    l, t = (im.width - W) // 2, (im.height - HT) // 2
    im = im.crop((l, t, l + W, t + HT)).convert("RGBA")
    d0 = ImageDraw.Draw(im)
    width = W - 2 * 48 - 40
    size = 52
    font = _font(size, "ExtraBold")
    lines = _wrap(d0, hook, font, width)
    if len(lines) > 1:
        size = 46
        font = _font(size, "ExtraBold")
        lines = _wrap(d0, hook, font, width)[:2]
    kf = _font(23, "Bold")
    lh = round(size * 1.22)
    block = 23 + 12 + lh * len(lines)
    bottom = HT - 30
    top = bottom - block
    # dark fade: transparent above the block, ~78% dark behind the text
    fade = Image.new("RGBA", (W, HT), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fade)
    start = max(0, top - 110)
    for y in range(start, HT):
        a = min(1.0, (y - start) / max(1, top - start + 20))
        fd.line([(0, y), (W, y)], fill=SHADE + (int(200 * a),))
    im = Image.alpha_composite(im, fade)
    d = ImageDraw.Draw(im)
    d.rectangle([48, top, 58, bottom], fill=GOLD + (255,))
    d.text((76, top), kicker, font=kf, fill=GOLD + (255,))
    y = top + 23 + 12
    for ln in lines:
        d.text((76, y), ln, font=font, fill=WHITE + (255,))
        y += lh
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=86, optimize=True, progressive=True)
    return b.getvalue()


# ---------- run ----------
def _stories():
    day = os.getenv("STORY_DATE") or now_ist().strftime("%Y-%m-%d")
    hist = load_json("state/history.json", [])
    out = [h for h in hist if h.get("kind", "story") == "story" and h.get("status") == "live"
           and str(h.get("time", "")).startswith(day)]
    return day, out[:10]


def main():
    day, stories = _stories()
    os.makedirs(OUT, exist_ok=True)
    results = []
    for n, s in enumerate(stories, 1):
        title, slug = s.get("title", ""), f"{n:02d}"
        labels = s.get("labels") or []
        section = s.get("section") or (labels[0] if isinstance(labels, list) and labels else "")
        log(f"cover test {n}: {title}")
        try:
            b = _as_dict(writer.ask_json(BRIEF.format(title=title, desc=(s.get("description") or "")[:400],
                                                      section=section, kickers=", ".join(KICKERS)), budget=40))
        except Exception as e:
            log(f"  brief failed: {e}")
            b = {}
        kicker = str(b.get("kicker") or "").upper()
        kicker = kicker if kicker in KICKERS else (section or "NEWS").upper()[:20]
        hook = clean_hook(b.get("hook"), title)
        direction = str(b.get("direction") or "none").lower()
        tries, best = [], None
        for i, scene in enumerate([b.get("scene_en"), b.get("scene2_en")], 1):
            if not scene:
                continue
            extra = {"down": " Any chart shows a clearly falling red line.",
                     "up": " Any chart shows a clearly rising green line."}.get(direction, "")
            prompt = f"{scene}{extra} {STYLE}"
            try:
                raw = generate(prompt)
            except Exception as e:
                tries.append({"scene": scene, "error": str(e)[:200]})
                continue
            ok, score, why = check(raw, title, direction)
            name = f"{slug}-try{i}.jpg"
            with open(f"{OUT}/{name}", "wb") as f:
                f.write(raw)
            tries.append({"scene": scene, "file": name, "ok": ok, "score": score, "reason": why})
            log(f"  try {i}: ok={ok} score={score} {why}")
            if ok and score >= MIN_SCORE:
                best = raw
                break
        final = None
        if best is not None:
            final = f"{slug}-cover.jpg"
            with open(f"{OUT}/{final}", "wb") as f:
                f.write(caption_b(best, kicker, hook))
        # caption B also on the first try, so the look can be judged even when the check failed
        elif tries and tries[0].get("file"):
            final = f"{slug}-cover-failed-check.jpg"
            with open(f"{OUT}/{tries[0]['file']}", "rb") as f:
                raw0 = f.read()
            with open(f"{OUT}/{final}", "wb") as f:
                f.write(caption_b(raw0, kicker, hook))
        results.append({"n": n, "title": title, "url": s.get("url"), "post_id": s.get("post_id"),
                        "time": s.get("time"), "current_image": s.get("image"), "kicker": kicker, "hook": hook,
                        "direction": direction, "tries": tries, "cover": final, "passed": best is not None})
    with open(f"{OUT}/results.json", "w") as f:
        json.dump({"day": day, "made": now_ist().isoformat(), "stories": results}, f, indent=1,
                  ensure_ascii=False)
    rows = "".join(
        f"<h3>{r['n']}. {H.escape(r['title'])}</h3><p>{'PASSED' if r['passed'] else 'FAILED CHECK'} | "
        f"{H.escape(r['kicker'])} | {H.escape(r['hook'])}</p>"
        + (f'<img src="{r["cover"]}" width="600">' if r["cover"] else "")
        + "".join(f"<p>try: {H.escape(t.get('scene', ''))} - score {t.get('score')} {H.escape(str(t.get('reason', t.get('error', ''))))}</p>"
                  for t in r["tries"]) for r in results)
    with open(f"{OUT}/index.html", "w") as f:
        f.write(f"<!doctype html><meta charset=utf-8><title>Cover test {day}</title><h1>Cover test {day}</h1>{rows}")
    log(f"cover test: {sum(r['passed'] for r in results)} of {len(results)} passed")


if __name__ == "__main__":
    main()
