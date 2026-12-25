"""Story covers (since 14 Dec 2026 the same order as bijlinews), first that works:

  1. A new AI scene made for this story with FLUX.2 klein on Cloudflare Workers AI (free daily allowance,
     Apache-2.0 model): a wide, real Indian setting of the story's subject. Gemini rejects it if it sees any
     words, logos or close-up faces; an AI photo editor (Llama 4 Scout on Cloudflare, same prompt as bijlinews)
     must score it 6 or more. At most AI_COVERS_PER_DAY a day. Credit "AI illustration".
  2. A second, simpler AI scene when the first fails.
  3. An Unsplash photo, India-first search words, each candidate scored by the same photo editor (2 per search
     word, 6 at most); the best photo it accepts is used. Credit: photographer / Unsplash.
  4. The AI image library, only if the pick passes the same text check and photo editor (3 picks at most).

PIB and Wikimedia Commons photos (pib_photo, commons_photo) are no longer used since 14 Dec; the code is kept.
From 17 Dec 2026 every cover gets one small mark (add_mark): the ICC BizNews pill with iccbiznews.com in small
letters under it, lower right; no section chip (the theme shows the section) and no gold line. The badges of
14-16 Dec (add_badges), caption style B (add_caption, 10-13 Dec) and the key-words label (add_label) are kept in
the code but unused. The website crops the old badge strip off covers made before the switch. The labelled image
is hosted in the public media repository like other covers.
"""
import base64
import io
import json
import os
import re
from datetime import timedelta

import requests
from PIL import Image, ImageChops, ImageDraw, ImageStat

from . import config
from .util import log, load_json, save_json, now_ist, tokens

LEDGER = "state/cover_used.json"
W, H = 1200, 630
NAVY, GOLD, WHITE = (11, 31, 58), (201, 165, 92), (255, 255, 255)
AI_PER_DAY = int(os.getenv("AI_COVERS_PER_DAY") or "20")
UA = {"User-Agent": "ICCBizNewsDesk/1.0 (https://www.iccbiznews.com; manzinetworks@gmail.com)"}

# Main institutions -> Wikipedia article. Order matters: the first match in the headline wins.
INSTITUTIONS = [
    (r"\bsebi\b", "Securities and Exchange Board of India", "SEBI"),
    (r"\birdai\b", "Insurance Regulatory and Development Authority", "IRDAI"),
    (r"\bnpci\b", "National Payments Corporation of India", "NPCI"),
    (r"\bnabard\b", "National Bank for Agriculture and Rural Development", "NABARD"),
    (r"\bsbi\b|state bank of india", "State Bank of India", "SBI"),
    (r"\bhdfc bank\b", "HDFC Bank", "HDFC Bank"),
    (r"\bicici bank\b", "ICICI Bank", "ICICI Bank"),
    (r"\baxis bank\b", "Axis Bank", "Axis Bank"),
    (r"\bkotak\b", "Kotak Mahindra Bank", "Kotak Mahindra Bank"),
    (r"\bpunjab national bank\b|\bpnb\b", "Punjab National Bank", "Punjab National Bank"),
    (r"\bbank of baroda\b", "Bank of Baroda", "Bank of Baroda"),
    (r"\bcanara bank\b", "Canara Bank", "Canara Bank"),
    (r"\bunion bank\b", "Union Bank of India", "Union Bank of India"),
    (r"(?<!reserve )(?<!state )(?<!union )(?<!central )\bbank of india\b", "Bank of India", "Bank of India"),
    (r"(?-i:\bIndian Bank\b)", "Indian Bank", "Indian Bank"),
    (r"\bindusind\b", "IndusInd Bank", "IndusInd Bank"),
    (r"\byes bank\b", "Yes Bank", "Yes Bank"),
    (r"\bidbi\b", "IDBI Bank", "IDBI Bank"),
    (r"\bfederal bank\b", "Federal Bank", "Federal Bank"),
    (r"\blic\b|life insurance corporation", "Life Insurance Corporation", "LIC"),
    (r"\bbse\b|bombay stock exchange", "Bombay Stock Exchange", "BSE"),
    (r"\bnse\b|national stock exchange", "National Stock Exchange of India", "NSE"),
    (r"\brbi\b|reserve bank", "Reserve Bank of India", "RBI"),
]
OK_LICENCES = ("cc0", "public domain", "pd-", "cc by 4.0", "cc by 3.0", "cc by 2.5", "cc by 2.0",
               "cc by-sa 4.0", "cc by-sa 3.0", "cc by-sa 2.5", "cc by-sa 2.0")
NOT_A_PHOTO = re.compile(r"logo|seal|emblem|signature|map|chart|graph|flag|icon|crest|coat[_ ]of|wordmark|symbol|"
                         r"stamp|banknote|\bnote\b|coin|cheque|card|portrait|headshot|\.svg|\.png|\.gif|\.tif", re.I)
SAFE_WORDS = {"exit", "open", "closed", "push", "pull", "entry"}


# ---------- ledger ----------
def _ledger():
    return load_json(LEDGER, {"uses": []})


def _used_since(days, kind=None, inst=None):
    since = (now_ist() - timedelta(days=days)).isoformat()
    return [u for u in _ledger()["uses"] if u.get("time", "") >= since and (kind is None or u.get("kind") == kind)
            and (inst is None or u.get("inst") == inst)]


def remember(kind, key, inst="", post_id=""):
    d = _ledger()
    d["uses"] = [u for u in d["uses"] if u.get("time", "") >= (now_ist() - timedelta(days=60)).isoformat()]
    d["uses"].append({"kind": kind, "key": key, "inst": inst, "post": str(post_id or ""),
                      "time": now_ist().isoformat()})
    save_json(LEDGER, d)


# ---------- helpers ----------
def _fit(img):
    """Fill 1200x630, keeping the upper-middle part (faces and building tops)."""
    img = img.convert("RGB")
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x0 = (img.width - W) // 2
    y0 = int((img.height - H) * 0.35)
    return img.crop((x0, y0, x0 + W, y0 + H))


def _jpeg(img, limit=200_000):
    out, q = io.BytesIO(), 88
    while True:
        out.seek(0)
        out.truncate()
        img.convert("RGB").save(out, "JPEG", quality=q, optimize=True, progressive=True)
        if out.tell() <= limit or q <= 62:
            return out.getvalue()
        q -= 6


def _get_image(url, min_w=800):
    r = requests.get(url, headers=UA, timeout=40)
    r.raise_for_status()
    img = Image.open(io.BytesIO(r.content))
    if img.width < min_w:
        raise ValueError(f"too small ({img.width}px)")
    return img


def vision(img, question):
    """Gemini (free tier) looks at an image. Returns a dict, {} when unavailable."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return {}
    buf = io.BytesIO()
    img.convert("RGB").resize((768, round(768 * img.height / img.width))).save(buf, "JPEG", quality=85)
    body = {"contents": [{"parts": [{"text": question},
                                    {"inline_data": {"mime_type": "image/jpeg",
                                                     "data": base64.b64encode(buf.getvalue()).decode()}}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    for model in ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest"]:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              params={"key": key}, json=body, timeout=60)
            if r.status_code == 200:
                return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        except Exception:
            continue
    return {}


# ---------- the key-words label ----------
def _font(size):
    for f in ("Inter.ttf", "PlayfairDisplay.ttf"):
        p = os.path.join(os.getenv("FONT_DIR", "fonts"), f)
        if os.path.exists(p):
            try:
                from PIL import ImageFont
                ft = ImageFont.truetype(p, size)
                try:
                    ft.set_variation_by_name("Bold")
                except Exception:
                    pass
                return ft
            except Exception:
                pass
    from PIL import ImageFont
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except Exception:
        return ImageFont.load_default()


def clean_label(label, title):
    """Keep only words that are in the headline (so nothing is misspelt or invented). 'CR' allowed for crore."""
    tw = {t.lower() for t in re.findall(r"[\w₹.,%]+", title or "")}
    tw |= {w.strip(".,").lower() for w in tw}
    parts = []
    for part in re.split(r"\s*[·|•]\s*", label or ""):
        words = [w for w in part.split() if w.strip(".,").lower() in tw
                 or (w.lower() in ("cr", "cr.") and re.search(r"crore", title or "", re.I))]
        if words:
            parts.append(" ".join(words))
    out = " · ".join(parts).upper()
    return out if 2 <= len(out) <= 48 else ""


def add_label(img, label):
    """Navy strip, gold bar, white bold capitals, lower left (clear of the edges phones crop)."""
    if not label:
        return img
    img = img.convert("RGBA")
    size = 34
    font = _font(size)
    d0 = ImageDraw.Draw(img)
    while d0.textlength(label, font=font) > W - 170 and size > 22:
        size -= 2
        font = _font(size)
    tw = d0.textlength(label, font=font)
    pad_x, pad_y, bar = 22, 14, 8
    x, y = 48, H - 64 - size - 2 * pad_y
    box = [x, y, x + bar + pad_x * 2 + tw, y + size + 2 * pad_y]
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    od.rounded_rectangle(box, radius=6, fill=NAVY + (225,))
    od.rectangle([box[0], box[1], box[0] + bar, box[3]], fill=GOLD + (255,))
    od.text((box[0] + bar + pad_x, box[1] + pad_y + size / 2), label, font=font, fill=WHITE + (255,), anchor="lm")
    return Image.alpha_composite(img, over).convert("RGB")


# ---------- caption style B (from 10 Dec 2026) ----------
SHADE = (8, 14, 28)
KICKER_GOLD = (212, 168, 67)
KICKERS = {"rbi": "RBI", "indian stock market": "MARKETS", "fintech": "FINTECH", "indian economy": "ECONOMY",
           "nbfc": "NBFC", "insurance": "INSURANCE", "banking": "BANKING", "mutual funds": "MUTUAL FUNDS",
           "regulatory compliance": "REGULATION", "cybersecurity": "CYBERSECURITY", "bond market": "BONDS",
           "home loan": "HOME LOANS", "commodities": "COMMODITIES", "foreign exchange": "FOREX",
           "foreign investment": "FOREIGN INVESTMENT"}
_DANGLING = {"to", "in", "as", "at", "for", "of", "by", "and", "may", "the", "a", "an", "on", "with", "from",
             "-", "\u2013", "\u2014", "after", "amid", "over"}


def kicker_for(section):
    s = (section or "").strip()
    return KICKERS.get(s.lower(), s.upper()[:22] or "NEWS")


def clean_hook(hook, title):
    """The caption line: the AI's hook if short and every number in it is in the headline; else a clean
    cut of the headline (whole words, no dangling 'to'/'as' at the end)."""
    title = title or ""
    hook = re.sub(r"\s+", " ", str(hook or "")).strip().strip('"\'')
    nums = re.findall(r"\d[\d,.]*", hook)
    if 8 <= len(hook) <= 44 and all(n.rstrip(".,") in title for n in nums):
        return hook
    out = ""
    for w in title.split():
        if len(out) + len(w) + 1 > 40:
            break
        out = (out + " " + w).strip()
    while out and out.split()[-1].lower().strip(",:;") in _DANGLING:
        out = " ".join(out.split()[:-1])
    return out.rstrip(",:;")


def _font_w(size, weight):
    """Inter at a given weight (variable font from FONT_DIR), else the house fallbacks."""
    from PIL import ImageFont
    p = os.path.join(os.getenv("FONT_DIR", "fonts"), "Inter.ttf")
    if os.path.exists(p):
        try:
            ft = ImageFont.truetype(p, size)
            try:
                names = [n.decode() if isinstance(n, bytes) else str(n) for n in ft.get_variation_names()]
                want = [n for n in names if n.replace(" ", "").lower() == weight.lower()]
                if want:
                    ft.set_variation_by_name(want[0])
                else:
                    axes = ft.get_variation_axes()
                    vals = []
                    for a in axes:
                        nm = a.get("name", b"")
                        nm = nm.decode() if isinstance(nm, bytes) else str(nm)
                        vals.append({"extrabold": 800, "bold": 700}.get(weight.lower(), 700)
                                    if "weight" in nm.lower() else a.get("default", a.get("minimum")))
                    ft.set_variation_by_axes(vals)
            except Exception:
                pass
            return ft
        except Exception:
            pass
    return _font(size)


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


def add_caption(img, kicker, hook):
    """Caption style B, centred inside the crop-safe middle of the picture: the site shows covers cut to
    about 4:3 (only the middle ~68% of the width) on phones and in section blocks, so all text stays between
    x = 200 and x = 1000. Dark fade at the bottom, small gold kicker with a short gold rule, then one or two
    large white lines."""
    if not hook:
        return img
    img = img.convert("RGBA")
    w_, h_ = img.size
    d0 = ImageDraw.Draw(img)
    safe = int(w_ * 0.635)                       # 762 px of 1200
    size, lines = 52, []
    for size in (52, 46, 40):
        font = _font_w(size, "ExtraBold")
        lines = _wrap(d0, hook, font, safe)
        if len(lines) <= (1 if size == 52 else 2):
            break
    lines = lines[:2]
    kf = _font_w(23, "Bold")
    lh = round(size * 1.22)
    bottom = h_ - 30
    top = bottom - (23 + 18 + lh * len(lines))
    fade = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fade)
    start = max(0, top - 110)
    for y in range(start, h_):
        a = min(1.0, (y - start) / max(1, top - start + 20))
        fd.line([(0, y), (w_, y)], fill=SHADE + (int(205 * a),))
    img = Image.alpha_composite(img, fade)
    d = ImageDraw.Draw(img)
    cx = w_ // 2
    kw = d.textlength(kicker, font=kf)
    d.text((cx - kw / 2, top), kicker, font=kf, fill=KICKER_GOLD + (255,))
    d.rectangle([cx - 28, top + 31, cx + 28, top + 34], fill=KICKER_GOLD + (255,))
    y = top + 23 + 18
    for ln in lines:
        tw = d.textlength(ln, font=font)
        d.text((cx - tw / 2, y), ln, font=font, fill=WHITE + (255,))
        y += lh
    return img.convert("RGB")


# ---------- badges (from 14 Dec 2026, same look as bijlinews) ----------
def add_badges(img, kicker):
    """The picture stays clean: a soft fade at the bottom, the section chip top-left, the ICC BizNews pill
    bottom-left, iccbiznews.com bottom-right and a thin gold line along the bottom. All badges sit inside the
    crop-safe middle (x from 18% to 82% of the width): the homepage, section blocks and phones show covers cut
    to about 4:3, so anything nearer the edges is cut off."""
    img = img.convert("RGB")
    w_, h_ = img.size
    left, right = int(w_ * 0.18) + 12, w_ - int(w_ * 0.18) - 12
    fade = Image.new("L", (1, h_))
    for y in range(h_):
        fade.putpixel((0, y), int(170 * max(0.0, (y - h_ * 0.62) / (h_ * 0.38)) ** 1.5))
    img = Image.composite(Image.new("RGB", (w_, h_), (0, 0, 0)), img, fade.resize((w_, h_)))
    d = ImageDraw.Draw(img)
    f = _font_w(30, "ExtraBold")
    x, y = left, h_ - 24 - 58
    tw = d.textlength("ICC BizNews", font=f)
    d.rounded_rectangle((x, y, x + 58 + 14 + tw + 22, y + 58), radius=29, fill=NAVY)
    d.ellipse((x + 4, y + 4, x + 54, y + 54), fill=GOLD)
    fm = _font_w(17, "ExtraBold")
    d.text((x + 29, y + 29), "ICC", font=fm, fill=NAVY, anchor="mm")
    d.text((x + 64, y + 29), "ICC ", font=f, fill=WHITE, anchor="lm")
    d.text((x + 64 + d.textlength("ICC ", font=f), y + 29), "BizNews", font=f, fill=KICKER_GOLD, anchor="lm")
    if kicker:
        fc = _font_w(24, "Bold")
        cw = d.textlength(kicker, font=fc)
        d.rounded_rectangle((left, 24, left + cw + 30, 68), radius=8, fill=KICKER_GOLD)
        d.text((left + 15, 46), kicker, font=fc, fill=NAVY, anchor="lm")
    fs = _font_w(24, "Bold")
    sw = d.textlength("iccbiznews.com", font=fs)
    d.text((right - sw, y + 29), "iccbiznews.com", font=fs, fill=WHITE, anchor="lm")
    d.rectangle((0, h_ - 6, w_, h_), fill=KICKER_GOLD)
    return img


# ---------- logo mark (from 17 Dec 2026): one small signature, no section chip ----------
def add_mark(img, kicker=None, at=None):
    """The picture stays clean. One small mark in the lower right: the ICC BizNews pill with iccbiznews.com in
    small letters under it, on a soft shadow. It sits inside the crop-safe middle (x up to 82% of the width),
    so the homepage and phone crops keep it. No section chip (the theme shows the section), no gold line.
    kicker is accepted and ignored so callers of add_badges can switch without other changes.
    at: (left, top) of the mark when it must stand somewhere else (own_mark)."""
    img = img.convert("RGB")
    w_, h_ = img.size
    right = w_ - int(w_ * 0.18) - 12
    f = _font_w(21, "ExtraBold")
    fm = _font_w(12, "ExtraBold")
    fs = _font_w(15, "Bold")
    d0 = ImageDraw.Draw(img)
    ph, tw = 40, d0.textlength("ICC BizNews", font=f)
    pw = ph + 10 + tw + 16
    sw = d0.textlength("iccbiznews.com", font=fs)
    x, y = right - pw, h_ - 22 - 20 - ph            # pill; the address line sits under it
    if at:
        x, y = at
        right = x + pw
    # soft round shadow behind the mark, so it reads on bright and dark photos
    sh = Image.new("L", (w_, h_), 0)
    ImageDraw.Draw(sh).rounded_rectangle((x - 26, y - 22, right + 26, y + ph + 34), radius=40, fill=120)
    from PIL import ImageFilter
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    img = Image.composite(Image.new("RGB", (w_, h_), (0, 0, 0)), img, sh)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((x, y, x + pw, y + ph), radius=ph // 2, fill=NAVY)
    d.ellipse((x + 3, y + 3, x + ph - 3, y + ph - 3), fill=GOLD)
    d.text((x + ph / 2, y + ph / 2), "ICC", font=fm, fill=NAVY, anchor="mm")
    d.text((x + ph + 6, y + ph / 2), "ICC ", font=f, fill=WHITE, anchor="lm")
    d.text((x + ph + 6 + d.textlength("ICC ", font=f), y + ph / 2), "BizNews", font=f, fill=KICKER_GOLD, anchor="lm")
    d.text((x + pw / 2, y + ph + 13), "iccbiznews.com", font=fs, fill=WHITE, anchor="mm")
    return img


MARK_W, MARK_H = 200, 62                       # room the mark needs on a 1200x630 cover


def quiet_spot(img):
    """(left, top) of an empty place for the mark on the owner's own cover, which often has words on it: the usual
    lower right first, then the other corners and edges of the crop-safe middle. None when every place is busy."""
    from PIL import ImageFilter
    g = img.convert("L")
    # small and thin strokes (letters, lines) stand out against a blurred copy; soft photo backgrounds do not
    diff = ImageChops.difference(g, g.filter(ImageFilter.GaussianBlur(6))).point(lambda v: 255 if v > 22 else 0)
    lo, hi = 216 + 12, 984 - 12 - 190
    mid = (lo + hi) // 2
    low, top = 630 - 82, 22
    for x, y in ((hi, low), (lo, low), (mid, low), (hi, top), (lo, top), (mid, top)):
        box = diff.crop((x - 14, y - 12, x + MARK_W + 4, y + MARK_H + 10))
        if ImageStat.Stat(box).mean[0] / 255 < 0.02:
            return x, y
    return None


def own_mark(img):
    """The owner's cover with the logo in an empty place, or without a logo when there is none."""
    spot = quiet_spot(img)
    log(f"cover: logo on the owner's picture at {spot or 'no empty place, left off'}")
    return add_mark(img, at=spot) if spot else img.convert("RGB")


SEE_OWN = """Describe this cover picture for a blind reader of an Indian business news site. One plain sentence, at most
120 characters, saying what is really in the picture: people by what they do and wear (never guess a name), objects,
and any large words or figures on it, copied exactly. No opinion, no "image of".
Return ONLY JSON: {"alt": ""}"""


def describe_own(img):
    """Alt text from the picture itself. "" when no model answers (the article's own text is used then)."""
    try:
        t = re.sub(r"\s+", " ", str((vision(img, SEE_OWN) or {}).get("alt") or "")).strip()
        return t[:140].rsplit(" ", 1)[0] if len(t) > 140 else t
    except Exception as e:
        log(f"cover: the owner's picture was not described ({e})")
        return ""


def _own(own):
    pic = _fit(own)
    return {"img": pic, "kind": "own", "key": "owner photo", "own": True, "caption": "", "alt": describe_own(pic)}


def _marked(pic, c):
    """A chart has the logo in its footer; the owner's cover gets it in an empty place; other pictures lower right."""
    return pic if c.get("chart") or c.get("card") else own_mark(pic) if c.get("own") else add_mark(pic)


# ---------- 1. PIB ----------
def _pib_releases(sources, title):
    urls = [s.get("url") for s in sources or [] if "pib.gov.in" in (s.get("url") or "")]
    try:  # a PIB release on the same event in the last 2 days
        from .topics import collect_items
        from .gates import COMMON
        tt = set(tokens(title)) - COMMON
        for i in collect_items(max_age=48):
            if i.get("outlet", "").startswith("PIB") and len(tt & (set(tokens(i["title"])) - COMMON)) >= 3:
                urls.append(i["link"])
    except Exception:
        pass
    return list(dict.fromkeys(u for u in urls if u))


def pib_photo(sources, title):
    for url in _pib_releases(sources, title)[:3]:
        try:
            page = requests.get(url, headers=UA, timeout=30).text
        except Exception:
            continue
        for m in re.finditer(r'<img[^>]+src="([^"]*static\.pib\.gov\.in/WriteReadData/[^"]+\.(?:jpe?g|JPE?G))"'
                             r'[^>]*?(?:alt="([^"]*)")?', page):
            src, alt = m.group(1), (m.group(2) or "").strip()
            if re.search(r"logo|emblem|banner|g20|icon", src + alt, re.I):
                continue
            try:
                img = _get_image(src, min_w=700)
            except Exception:
                continue
            if img.height > img.width * 1.2:
                continue  # documents and posters are portrait
            cap = alt if len(alt) > 25 and not re.search(r"image|photo|\.jpe?g", alt, re.I) else ""
            log(f"cover: PIB photo from {url}")
            return {"img": _fit(img), "kind": "pib", "key": src, "by": "Press Information Bureau",
                    "site": "PIB", "credit_url": url, "site_url": "https://pib.gov.in", "licence": "",
                    "caption": cap}
    return None


# ---------- 2. Wikimedia Commons ----------
def institution(title):
    for rx, page, short in INSTITUTIONS:
        if re.search(rx, title or "", re.I):
            return page, short
    return None, None


def _commons_candidates(page):
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=30,
                     params={"action": "query", "format": "json", "titles": page, "prop": "images",
                             "imlimit": 50, "redirects": 1})
    files = []
    for pg in (r.json().get("query", {}).get("pages", {}) or {}).values():
        files += [i["title"] for i in pg.get("images", [])]
    files = [f for f in files if not NOT_A_PHOTO.search(f)][:40]
    if not files:
        return []
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=30,
                     params={"action": "query", "format": "json", "titles": "|".join(files),
                             "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1600})
    out = []
    for pg in (r.json().get("query", {}).get("pages", {}) or {}).values():
        if "missing" in pg or not pg.get("imageinfo"):
            continue  # not on Commons: a local, possibly non-free file -> never used
        ii = pg["imageinfo"][0]
        meta = ii.get("extmetadata", {})
        lic = (meta.get("LicenseShortName", {}).get("value") or "").strip()
        if ii.get("mime") != "image/jpeg" or ii.get("width", 0) < 1200:
            continue
        low = lic.lower()
        if "nc" in low.split("-") or "-nd" in low or not any(l in low for l in OK_LICENCES):
            continue
        artist = re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "") or "").strip() or "Unknown"
        out.append({"file": pg["title"], "url": ii.get("thumburl") or ii.get("url"),
                    "page": ii.get("descriptionurl"), "licence": lic, "by": artist[:60]})
    return out


PHOTO_CHECK = """Look at this image. Answer ONLY JSON:
{"photo": true/false (a real photograph, not a logo, drawing, map, chart or document scan),
 "place": true/false (it mainly shows a building, office, branch, street or place),
 "face": true/false (a human face is shown close up and large)}"""


def commons_photo(title):
    page, short = institution(title)
    if not page:
        return None
    if _used_since(2, "commons", short):
        log(f"cover: {short} had a Commons photo in the last 2 days; making a fresh scene instead")
        return None
    recent = {u["key"] for u in _used_since(7, "commons")}
    try:
        cands = _commons_candidates(page)
    except Exception as e:
        log(f"cover: Commons lookup failed ({e})")
        return None
    for c in cands:
        if c["file"] in recent:
            continue
        try:
            img = _get_image(c["url"], min_w=1200)
        except Exception:
            continue
        v = vision(img, PHOTO_CHECK)
        if v and (not v.get("photo") or not v.get("place") or v.get("face")):
            log(f"cover: skipped {c['file']} ({v})")
            continue
        if not v:
            continue  # cannot check it: do not use it
        log(f"cover: Commons photo {c['file']} ({c['licence']})")
        return {"img": _fit(img), "kind": "commons", "key": c["file"], "inst": short, "by": c["by"],
                "site": "Wikimedia Commons", "credit_url": c["page"], "site_url": c["page"],
                "licence": f"{c['licence']}, adapted", "caption": f"File photo: {short}."}
    return None


# ---------- 3. a new AI scene ----------
LOOKS = ["bright morning daylight, natural colours", "soft overcast daylight, street level",
         "warm late-afternoon sun, long soft shadows", "daylight from a shop or home window, natural colours",
         "clear midday light, crisp colours"]  # 23 Dec 2026: real Indian moments in daylight

PLAN = """You plan the cover picture for a news story on ICC BizNews, an Indian banking and finance site.
Headline: "{title}"
Summary: "{summary}"
Main objects used in recent covers (do not repeat them): {recent}

1. label: 2-4 key words FROM THE HEADLINE that tell a reader what the story is about, separated by " · ",
   e.g. "SEBI · AVADHUT SATHE ACADEMY · ₹100 CR", "RBI CURBS · NAGAR SAHAKARI BANK". Use the headline's own
   spelling. Max 40 characters.
2. prompt: an image prompt (45-75 words) for a REAL NEWS PHOTO that a photographer of an Indian newspaper could take
   today: ONE ordinary Indian person (or two) in the middle of doing something that belongs to THIS story, in a real
   Indian place, in daylight. A reader must understand the picture WITHOUT reading the headline. Medium shot, the
   person fills about half the height of the frame, seen FROM BEHIND or over the shoulder, head turned away so the
   face is not visible. Say this in the prompt. Never describe a facial expression or a mood (frown, worried, smile).
   Never describe what a screen, app, paper or board shows. One device at most, never a phone AND a laptop.
   Ask: who is affected by this story, and what are they doing at that moment? Examples:
   - app or bank outage: a man outside a bank branch in the morning, looking at his phone, others waiting beside him
   - loans, NBFC, gold loan: a woman handing gold bangles across a jeweller's counter; a shopkeeper signing a form
   - UPI, payments, fintech: a customer holding a phone out over a vegetable stall to pay
   - savings, FD, pension, insurance: an elderly couple at their dining table going through papers with a daughter
   - mutual funds, SIP, income: a young professional on a flat's balcony in daylight, looking at a phone
   - markets, IPO, shares: an investor on a local train or at a tea stall checking a phone; people looking up at an
     exchange building's entrance
   - rules, circulars, penalties on banks: a customer at a bank counter seen from behind, a clerk helping
   - market or bank holiday: a closed shutter on a sunny festive street with marigold garlands, people walking past
   - technology, AI, data: a person at a tidy desk by a bright window using a laptop, plain screen turned away
   - trade, oil, farming, jobs: workers at a container port, a fuel pump attendant, a farmer in a field
   An OBJECT instead of a person ONLY when its meaning is obvious to anybody at one glance (gold jewellery on a scale
   for gold prices). No clever symbols: no keys, levers, marbles, chess, hourglasses, justice scales, tickets, ropes,
   dominoes; nobody holding or pointing at a strange object.
   Light: {looks}. Dark or night scenes ONLY for fraud, cybercrime or a crash.
   NEVER: an empty office, desks in rows, a corridor, a lobby, a meeting room, a glass tower or a skyline alone.
   Coins, if any, are plain Indian rupee coins, small in the picture. Name a city only if the story names it.
   Person and action first, then the place, then the light.
   NO text, signs, letters or numbers anywhere in the picture. Never mention banknotes, cards, logos, seals,
   emblems, flags, posters, newspapers, crypto.
   prompt_alt: a second photo for the same story: a DIFFERENT person, action and place (30-50 words), same rules,
   and with NO phone, laptop or screen in it: show the money, work, shop, travel or home side of the story instead
   (a counter, a queue, a purchase, a signature, a delivery, a festival street, a family).
3. object: the main object or setting in 2-4 words.
   unsplash: 2-4 English words for a GENERIC stock photo search of the same object or moment, e.g. "indian
   vegetable market", "gold bangles shop", "container port", "man phone balcony". No offices or skylines. Never a person's name,
   brand, bank, regulator or company.
4. hook: the caption printed on the cover: ONE short line of at most 38 characters in plain English, taken from
   the headline's facts (e.g. "IRDAI may raise commission caps to 10%", "Bonds flat at 6.94%"). Never a
   person's name. Any number in it written exactly as in the headline. Keep the headline's own action word
   (if it says "replaces", do not write "scraps"); never stronger or more dramatic than the headline. Not the
   full headline. At most 36 characters is best.
Return ONLY JSON: {{"label": "", "prompt": "", "prompt_alt": "", "object": "", "unsplash": "", "hook": ""}}"""

HOOK_RULE = PLAN.split("4. hook")[1].split("Return ONLY")[0].replace("{{", "{").replace("}}", "}")
HOOK_RULE = "2. hook" + HOOK_RULE

BANNED = re.compile(r"banknote|currency note|rupee note|\bnotes?\b|₹|\bcards?\b|logo|emblem|\bseal|flag|poster|"
                    r"bitcoin|crypto|newspaper|headline|signboard|nameplate", re.I)

TEXT_CHECK = """Read this image carefully. List EVERY word, letter group or number visible anywhere, in ANY language
or script, exactly as written. Also say if you see any logo, brand mark, emblem or crest, and whether a human
face is shown close up. Then look at the main person: follow each arm from the shoulder and count every hand that
belongs to them, also a hand resting on a wall, rail or table (0 if nobody is shown). Say if any paper money is visible.
Return ONLY JSON: {"words": [], "logo": true/false, "face": true/false, "hands": 0, "paper_money": true/false}"""


def _bad_body(v):
    """Faults the picture model makes: a third hand, or paper money (it draws foreign or made-up notes)."""
    try:
        extra = int(v.get("hands") or 0) > 2
    except (TypeError, ValueError):
        extra = False
    return "three hands" if extra else "paper money" if v.get("paper_money") is True else ""


# Ready-made scenes (25 Dec 2026) for when the planner gives nothing usable: the first line whose words are in the
# headline. Every one follows the PLAN rules: an ordinary person in the middle of something, seen from behind.
READY = [
    (r"cyber|hack|outage|glitch|fraud|scam|phish|(?:suspend|disrupt|restor).*(?:bank|service|\bapp|upi)|"
     r"(?:bank|service|\bapp|upi).*(?:disrupt|\bdown\b|restor)", "bank branch entrance",
     "A middle-aged Indian man in a checked shirt stands outside a neighbourhood bank branch in the morning, seen from "
     "behind, head bent over the phone in his hand, while a small queue of customers waits at the closed glass door. "
     "A parked scooter and a neem tree beside the steps. Soft overcast daylight, street level, medium shot.",
     "An elderly Indian woman in a cotton sari waits at a bank counter, seen from behind, a cloth bag on her shoulder, "
     "while a clerk leans over the counter to speak to her. Daylight from a side window.", "indian bank customers queue"),
    (r"\bupi\b|payment|merchant|fintech|wallet|\bqr\b|fastag|remittance", "shop payment",
     "A young Indian woman with a backpack pays at a small grocery shop, seen from behind, holding her phone out over "
     "the counter while the shopkeeper packs rice into a bag. Shelves of jars and sacks around them. Bright morning "
     "daylight from the street, medium shot.",
     "A tea seller hands a glass of tea to a customer at a busy street stall, both seen from the side and behind, steam "
     "rising from the kettle. Warm late-afternoon sun.", "indian shop customer"),
    (r"gold", "jewellery shop",
     "An Indian woman in a green sari hands gold bangles across a jeweller's counter, seen from behind over her shoulder, "
     "the jeweller placing them on a small scale. Daylight from the shop window, medium shot.",
     "Close view of gold bangles and a chain resting on a small brass weighing scale on a wooden shop counter, daylight.",
     "gold bangles shop"),
    (r"insur|irdai|health|claim|bima|policyholder", "family papers",
     "An elderly Indian couple sit at their dining table with their grown daughter, seen from behind the couple, going "
     "through a folder of papers together. Steel tumblers and a fruit bowl on the table. Daylight from a home window.",
     "A young Indian father walks with his small daughter along a hospital garden path, seen from behind, holding her "
     "hand. Clear midday light.", "indian family home"),
    (r"mutual fund|\bsip\b|\bamcs?\b|\bnfo\b|pension|\bnps\b|epfo|provident|deposit|savings", "home savings",
     "A young Indian professional stands on the balcony of a city flat in the morning, seen from behind, a cup of tea on "
     "the railing and a phone in one hand, apartment blocks and trees beyond. Clear daylight, medium shot.",
     "A retired Indian man walks out of a post office with a cloth bag, seen from behind, others climbing the steps. "
     "Soft overcast daylight.", "indian man balcony"),
    (r"sebi|\bipos?\b|\bstocks?\b|\bshares?\b|sensex|nifty|\bmarkets?\b|\bnse\b|\bbse\b|broker|demat|trading", "commuting investor",
     "An Indian office worker in a light blue shirt stands at the open door of a Mumbai local train, seen from behind, "
     "one hand on the pole and a phone in the other, the city passing in morning light. Medium shot.",
     "Two Indian men talk over tea at a roadside stall near old stone office buildings in Mumbai, seen from behind, "
     "commuters walking past. Warm late-afternoon sun.", "mumbai commuters"),
    (r"loan|nbfc|lend|credit|\bemis?\b|microfinance|\brepo\b|\brates?\b", "small shop owner",
     "An Indian shop owner signs a form on the counter of his hardware shop, seen from behind over his shoulder, a loan "
     "officer standing across from him. Tools and paint tins on the shelves. Daylight from the street, medium shot.",
     "A woman tailor works at a sewing machine in her small workshop, seen from behind, folded cloth beside her. "
     "Daylight from a window.", "indian shop owner"),
    (r"\bgdp\b|inflation|econom|export|\btrade\b|rupee|\boil\b|fiscal|budget|\bgst\b|\bjobs?\b", "market street",
     "Porters push a loaded handcart through a busy Indian wholesale market, seen from behind, sacks piled high and "
     "shopkeepers opening their stores. Bright morning daylight, street level, medium shot.",
     "Workers in helmets walk along stacked containers at an Indian port, seen from behind. Clear midday light.",
     "indian wholesale market"),
    (r"", "bank counter",
     "An Indian customer in a cotton kurta stands at the counter of a busy bank branch, seen from behind, handing over a "
     "form while a clerk helps, others waiting on a bench. Daylight from large windows, medium shot.",
     "People walk up the steps of an old stone office building in Mumbai in the morning, seen from behind, bags on their "
     "shoulders. Soft daylight.", "indian bank branch"),
]


def ready_plan(title):
    for pat, obj, prompt, alt, search in READY:
        if re.search(pat, title or "", re.I):
            return {"label": "", "hook": "", "prompt": prompt, "prompt_alt": alt, "object": obj, "unsplash": search}


def _usable(prompt):
    """The scene without its "no text, no logos" remarks (SCENE_RULES says that already) and without any sentence that
    asks for something banned. "" when too little is left. Until 25 Dec 2026 one such remark threw the whole plan away,
    and the story got an unrelated old picture."""
    s = whole = re.sub(r"\s+", " ", str(prompt or "")).strip()
    s = re.sub(r"[,;]?\s*\b(?:with(?:out)?\s+)?(?:no|without|never|avoid(?:ing)?|free of|devoid of)\b[^.;]*(?=[.;]|$)", "", s, flags=re.I)
    keep = [x for x in re.split(r"(?<=[.;])\s+", s) if x.strip(" .;") and not BANNED.search(x)]
    s = re.sub(r"([.;])(?:\s*[.;])+", r"\1", " ".join(keep)).strip()
    return s if len(s.split()) >= 20 or s == whole else ""


def plan(title, summary):
    from . import writer
    recent = [u.get("key", "") for u in _used_since(3, "ai")][-6:]
    good, said, p = None, "", {}
    for attempt in range(3):
        extra = f"\nYour last prompt was not usable{said}. Write a different scene." if attempt else ""
        p = writer.ask_json(PLAN.format(title=title, summary=(summary or "")[:400],
                                        recent=", ".join(recent) or "none", looks="; ".join(LOOKS)) + extra,
                            budget=40, room=3000)
        words = sorted({m.group(0).lower() for m in BANNED.finditer(str(p.get("prompt") or ""))})
        said = f": it mentioned {', '.join(words)}" if words else ""
        p["prompt"], p["prompt_alt"] = _usable(p.get("prompt")), _usable(p.get("prompt_alt"))
        if p["prompt"] and p["prompt_alt"]:
            return p
        if p["prompt"] or p["prompt_alt"]:       # one usable picture: keep it, ask again for two
            good = good or dict(p, prompt=p["prompt"] or p["prompt_alt"], prompt_alt="")
        log(f"cover: plan {attempt + 1} had {'one usable picture' if p['prompt'] or p['prompt_alt'] else 'no usable picture'}{said}")
    ready = ready_plan(title)
    if good:
        return dict(good, prompt_alt=ready["prompt_alt"])
    log(f"cover: ready-made scene used ({ready['object']})")
    return dict(ready, label=p.get("label", ""), hook=p.get("hook", ""), unsplash=p.get("unsplash") or ready["unsplash"])


# Fixed rules added in front of every scene (same as bijlinews): they keep scenes Indian and free of letters.
SCENE_RULES = ("Candid photojournalism, a real photograph from an Indian newspaper, natural daylight, true-to-life "
               "colours, wide 16:9 composition, everyday India: Indian people in ordinary clothes, Indian streets, "
               "shops, homes and vehicles. One clear person or subject near the centre. No text, no words, no letters, "
               "no signs, no number plates in focus, no logos, no flags, no emblems, no watermarks. People are seen "
               "from behind or over the shoulder with the head turned away, the face is not visible; each person has "
               "exactly two arms and two hands. No studio lighting, no "
               "black background. "
               "One single photograph of one scene: never a collage, split screen, diptych or several panels.")


def _klein(prompt):
    prompt = SCENE_RULES + " " + prompt
    acc, tok = os.getenv("CF_ACCOUNT_ID", "").strip(), os.getenv("CF_API_TOKEN", "").strip()
    if not acc or not tok:
        raise RuntimeError("no Cloudflare secrets")
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-2-klein-4b",
                      headers={"Authorization": f"Bearer {tok}"}, timeout=180,
                      files={"prompt": (None, prompt), "width": (None, "1200"), "height": (None, "640")})
    if r.status_code != 200:
        raise RuntimeError(f"Cloudflare {r.status_code}: {r.text[:200]}")
    return Image.open(io.BytesIO(base64.b64decode(r.json()["result"]["image"])))


EDITOR = """You are the photo editor of an Indian business news website. Judge this AI image as the cover image for this story:
"{title}"
Reject it (ok=false) if ANY of these is true:
- it shows a logo, flag, emblem, uniform badge text or agency name of another country (e.g. FEMA, NYPD, US police);
- it has prominent readable or garbled text, letters or signs;
- it shows a recognisable face in close-up, or people in sinister face masks;
- it looks clearly foreign when the story is about India (glass office towers and old stone buildings are normal in
  Indian cities like Mumbai; foreign means foreign signs, cars driving on the right, or no Indian people or vehicles);
- it has obvious AI defects (count the hands of the main person: more than two is a defect; extra fingers, melted or distorted objects, warped vehicles, impossible scenes);
- it is unrelated to the story's subject, misleading about what happened, graphic or disturbing;
- it shows sick patients, victims or injured people (for illness, death, crime or accident stories);
- it is a DULL filler picture: an empty or nearly empty office, desks in rows, a corridor, lobby or meeting room, or a
  glass tower or skyline with nothing else happening. Such a picture gets a score of 4 or less, whatever the story.
This is an illustration: the real people in the story are never shown. An ordinary Indian customer, investor, worker or
shopper who could be affected by the story is the RIGHT subject for it, also for company, market and technology stories.
Score like this: 9-10 a natural Indian news photo that tells this story without the headline; 7-8 a natural photo that
clearly fits the subject; 5-6 it fits only after reading the headline, or it is a stock-photo symbol (key, justice
scales, lever, chess, marble); 0-4 confusing, strange or dull. Take away 2 points if the picture is mostly dark and the
story is not about fraud, cybercrime, an outage or a crash. Coins that look American or European: score 3 or less.
A person holding or using an object that makes no sense for the story: score 3 or less.
A setting that matches the story's subject is a good fit: a cricket ground for a cricket story, a hospital for a
health story, police vehicles for a security story, a shopper paying by phone for a payments story. "Unrelated" means the subject does not match (e.g. a street market for a cricket story).
Return only JSON: {{"ok": true or false, "score": 0-10 for how well it fits the story, "reason": "short"}}"""
MIN_EDITOR_SCORE = 6      # stock and library photos
MIN_AI_SCORE = 7          # AI pictures (23 Dec 2026): below this the picture library is used instead


def editor_check(img, title):
    """AI photo editor on Cloudflare (Llama 4 Scout, as on bijlinews). Returns (ok, score, reason);
    (None, 0, why) when the checker cannot be reached."""
    acc, tok = os.getenv("CF_ACCOUNT_ID", "").strip(), os.getenv("CF_API_TOKEN", "").strip()
    if not acc or not tok:
        return None, 0, "no Cloudflare secrets"
    buf = io.BytesIO()
    im = img.convert("RGB")
    im.thumbnail((768, 768))
    im.save(buf, "JPEG", quality=80)
    body = {"messages": [{"role": "user", "content": [
                {"type": "text", "text": EDITOR.format(title=(title or "").replace('"', "'"))},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," +
                                                   base64.b64encode(buf.getvalue()).decode()}}]}],
            "max_tokens": 200, "temperature": 0}
    try:
        r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/"
                          "@cf/meta/llama-4-scout-17b-16e-instruct",
                          headers={"Authorization": f"Bearer {tok}"}, json=body, timeout=90)
        if r.status_code != 200:
            return None, 0, f"checker HTTP {r.status_code}"
        res = r.json().get("result") or {}
        text = res.get("response") or ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        m = re.search(r"\{.*\}", text if isinstance(text, str) else json.dumps(text), re.S)
        data = json.loads(m.group(0)) if m else {}
        return bool(data.get("ok")), int(data.get("score") or 0), str(data.get("reason", ""))[:160]
    except Exception as e:
        return None, 0, f"checker failed: {e}"


FACE_AWAY = " The person is photographed from directly behind: only the back of the head is visible."


def ai_scene(p):
    """A new AI scene: the main prompt, then the simpler second scene if the first fails a check."""
    prompts = [x for x in (p.get("prompt"), p.get("prompt_alt")) if x]
    if not prompts:
        return None
    for n, prompt in enumerate(prompts, 1):
        if len(_used_since(1, "ai")) >= AI_PER_DAY:
            log("cover: daily limit of new AI covers reached")
            return None
        try:
            img = _klein(prompt)
            v = vision(img, TEXT_CHECK)
            if v and (v.get("face") or _bad_body(v)):  # same picture idea once more, from behind
                img = _klein(prompt + FACE_AWAY)
                v = vision(img, TEXT_CHECK)
        except Exception as e:
            log(f"cover: AI scene {n} failed ({e})")
            return None              # Cloudflare down or out of allowance: a second try would fail too
        if not v:
            log("cover: could not check the AI scene; not used")
            return None
        words = [w for w in v.get("words", []) if str(w).strip() and str(w).strip().lower() not in SAFE_WORDS]
        if _bad_body(v):
            log(f"cover: AI scene {n} rejected ({_bad_body(v)})")
            continue
        if words or v.get("logo") or v.get("face"):
            log(f"cover: AI scene {n} rejected (words {words[:5]}, logo {v.get('logo')}, face {v.get('face')})")
            continue
        ok, score, why = editor_check(img, p.get("_title", ""))
        if ok is None:
            log(f"cover: photo editor unavailable ({why}); the text check passed, so the scene is used")
        elif score < MIN_AI_SCORE:     # the score decides: Gemini's text check above already guards text,
            log(f"cover: AI scene {n} rejected by the photo editor (score {score}: {why})")   # logos and faces
            continue
        else:
            log(f"cover: AI scene {n} passed (photo editor score {score}{'' if ok else ', flagged: ' + why[:60]})")
        return {"img": _fit(img), "kind": "ai", "key": p.get("object") or "scene", "ai": True, "caption": ""}
    return None


def _ai_one(prompt, title, key="scene"):
    """One AI scene for one prompt, with the same checks as ai_scene (tip line cover choices)."""
    if not prompt or len(_used_since(1, "ai")) >= AI_PER_DAY:
        return None
    for more in ("", FACE_AWAY):
        try:
            img = _klein(prompt + more)
        except Exception as e:
            log(f"cover: AI scene failed ({e})")
            return None
        v = vision(img, TEXT_CHECK)
        if not v:
            return None
        if not v.get("face") and not _bad_body(v):
            break
    if _bad_body(v):
        log(f"cover: AI choice rejected ({_bad_body(v)})")
        return None
    words = [w for w in v.get("words", []) if str(w).strip() and str(w).strip().lower() not in SAFE_WORDS]
    if words or v.get("logo") or v.get("face"):
        log(f"cover: AI choice rejected (words {words[:5]}, logo {v.get('logo')}, face {v.get('face')})")
        return None
    ok, score, why = editor_check(img, title)
    if ok is not None and score < MIN_AI_SCORE:
        log(f"cover: AI choice rejected by the photo editor (score {score}: {why})")
        return None
    return {"img": _fit(img), "kind": "ai", "key": key, "ai": True, "caption": "", "score": score}


def cover_options(title, summary, section, slug, ym, own=None, n=3, text=""):
    """Up to n hosted cover choices for the tip line's Telegram preview (23 Dec 2026): the owner's photo, two
    different AI pictures, a real Unsplash photo. The first is the default."""
    from .images import host
    p = {}
    try:
        p = plan(title, summary)
    except Exception as e:
        log(f"cover options: plan failed ({e})")
    raw = []
    if own is not None:
        raw.append(_own(own))                    # never judged
    if text and len(raw) < n:                    # a chart of the story's own figures, when its point is a number
        from . import chart_cover
        c = chart_cover.make(title, text)
        if c:
            raw.append(c)
    for pr in (p.get("prompt"), p.get("prompt_alt")):
        if len(raw) >= n - 1 and own is None or len(raw) >= n:
            break
        c = _ai_one(pr, title, p.get("object") or "scene")
        if c:
            raw.append(c)
    if len(raw) < n:
        try:
            u = unsplash_photo(dict(p, _title=title), title)
            if u:
                raw.append(u)
        except Exception as e:
            log(f"cover options: Unsplash failed ({e})")
    if not raw:
        try:
            raw.append(library_cover(title, summary, section, ()) or headline_cover(title, section))
        except Exception as e:
            log(f"cover options: library failed ({e})")
            raw.append(headline_cover(title, section))
    label, hook = clean_label(p.get("label", ""), title), clean_hook(p.get("hook", ""), title)
    out = []
    for i, c in enumerate(raw, 1):
        try:
            pic = c.pop("img")                   # a chart carries the logo in its own footer
            url = host(_jpeg(_marked(pic, c)), f"{ym}/{slug}-{i}.jpg")
        except Exception as e:
            log(f"cover options: hosting failed ({e})")
            continue
        if url:
            c.update(hosted_url=url, cover_label=label, cover_hook=hook, fallback=bool(c.get("card")),
                     query=f"{c['kind']}: {c.get('key', '')}")
            out.append(c)
    for c in out:
        if c["kind"] in ("ai", "unsplash"):
            remember(c["kind"], c.get("key", ""), c.get("inst", ""))
    log(f"cover options: {[c['kind'] for c in out]}")
    return out


# ---------- 3. Unsplash ----------
FOREIGN = re.compile(r"\b(fema|nypd|lapd|fbi|cia|homeland|u\.?s\.?a?|united states|america|american|uk|british|"
                     r"london|new york|washington|wall street|china|chinese|europe|european|canada|australia|logo|"
                     r"sign|signage|flag|text|letter|words?|poster|banner)\b", re.I)


def _clean_query(q):
    q = re.sub(r"[^A-Za-z ]+", " ", str(q or "")).strip().lower()
    return " ".join(q.split()[:4])


def unsplash_photo(p, title):
    """A real photo from Unsplash, scored by the photo editor: 2 candidates per search word, 6 at most."""
    from .images import search_unsplash
    base = [_clean_query(p.get("unsplash")), _clean_query(p.get("object"))]
    queries = []
    for q in base:
        if q:
            for qq in ((q if "india" in q else q + " india"), q):
                if qq not in queries:
                    queries.append(qq)
    if not queries:
        return None
    recent = {u["key"] for u in _used_since(30, "unsplash")}
    best, checked, seen = None, 0, set()
    for q in queries:
        tried = 0
        for cand in search_unsplash(q):
            if checked >= 6 or tried >= 2:
                break
            key = cand["url"].split("?")[0]
            if key in recent or key in seen or FOREIGN.search(cand.get("desc") or ""):
                continue
            seen.add(key)
            try:
                img = _get_image(cand["url"], min_w=1200)
            except Exception:
                continue
            tried += 1
            checked += 1
            ok, score, why = editor_check(img, title)
            if ok is None:
                log(f"cover: photo editor unavailable ({why}); Unsplash photo not used")
                return None
            log(f"cover: Unsplash '{q}' photo scored {score} ({why[:60]})")
            if score >= MIN_EDITOR_SCORE and (best is None or score > best[0]):
                best = (score, img, cand, key, q)
            if best and best[0] >= 8:
                break
        if checked >= 6 or (best and best[0] >= 8):
            break
    if not best:
        return None
    score, img, cand, key, q = best
    if cand.get("download_location"):  # Unsplash API rule: register the download
        try:
            requests.get(cand["download_location"], timeout=10,
                         headers={"Authorization": f"Client-ID {os.getenv('UNSPLASH_ACCESS_KEY', '')}"})
        except Exception:
            pass
    log(f"cover: Unsplash photo by {cand['by']} for '{q}' (score {score})")
    return {"img": _fit(img), "kind": "unsplash", "key": key, "by": cand["by"], "site": "Unsplash",
            "credit_url": cand["credit_url"], "site_url": cand["site_url"], "licence": "", "caption": ""}


# ---------- 4. library ----------
def library_cover(title, summary, section, avoid):
    """A library image, only if it passes the same text check and photo editor (3 picks at most)."""
    from . import library
    avoid = list(avoid or ())
    for _ in range(3):
        lib = library.image_for(title, summary, section, avoid)
        if not lib:
            return None
        avoid.append(lib.get("library"))
        try:
            img = _get_image(lib["hosted_url"], min_w=600)
        except Exception as e:
            log(f"cover: could not load library image {lib.get('library')} ({e})")
            continue
        v = vision(img, TEXT_CHECK)
        words = [w for w in (v or {}).get("words", []) if str(w).strip() and str(w).strip().lower() not in SAFE_WORDS]
        if words or (v or {}).get("logo"):
            log(f"cover: library image {lib.get('library')} skipped (words {words[:4]}, logo {(v or {}).get('logo')})")
            continue
        ok, score, why = editor_check(img, title)
        if ok is None:                            # nobody can look at it: an old picture is never used unseen
            log(f"cover: library not used, photo editor unavailable ({why})")
            return None
        if score < MIN_EDITOR_SCORE:
            log(f"cover: library image {lib.get('library')} skipped by the photo editor (score {score}: {why[:60]})")
            continue
        lib["img"] = _fit(img)
        lib["kind"] = "library"
        return lib
    return None


# ---------- 5. headline cover: the last resort, never a wrong picture (25 Dec 2026) ----------
def headline_cover(title, section=""):
    """The headline itself on the site's navy, inside the crop-safe middle, with the logo. No picture to get wrong."""
    x0, x1 = 222, 978
    img = Image.new("RGB", (W, H), (11, 31, 58))
    d = ImageDraw.Draw(img)
    lines, size = [], 66
    while size >= 40:
        f = _font_w(size, "ExtraBold")
        lines = _wrap(d, title, f, x1 - x0)
        if len(lines) * size * 1.16 <= 330 and all(d.textlength(l, font=f) <= x1 - x0 for l in lines):
            break
        size -= 2
    fk = _font_w(22, "Bold")
    d.rectangle((x0, 78, x0 + 56, 84), fill=GOLD)
    d.text((x0, 104), str(section or "").upper() or "ICC BIZNEWS", font=fk, fill=KICKER_GOLD, anchor="lt")
    y = 156
    for l in lines:
        d.text((x0, y + size * 0.78), l, font=f, fill=WHITE, anchor="ls")   # on a baseline: even gaps
        y += size * 1.16
    return {"img": add_mark(img), "kind": "headline", "key": "headline", "ai": False, "card": True, "caption": "",
            "alt": f"Headline card: {title}"[:140], "fallback": True}


# ---------- main ----------
def make_cover(title, summary, section, sources, slug, ym, allow_ai=True, avoid=(), own=None, text=""):
    """Returns the image dict for builder.build_html, or None. own: the owner's photo from the tip line (PIL image),
    used first when the photo editor passes it."""
    from .images import host
    p = {}
    try:
        p = plan(title, summary) if allow_ai else {"label": ""}
    except Exception as e:
        log(f"cover: plan failed ({e})")
    p["_title"] = title
    label = clean_label(p.get("label", ""), title)
    if not label and not allow_ai:
        try:
            from . import writer
            q = writer.ask_json(PLAN.split("2. prompt")[0].format(title=title, summary=(summary or "")[:300],
                                                                  recent="none", looks="") +
                                HOOK_RULE +
                                'Return ONLY JSON: {"label": "", "hook": ""}', budget=20, room=2000)
            label = clean_label(q.get("label", ""), title)
            p["hook"] = q.get("hook", "")
        except Exception:
            pass
    chosen = None
    if own is not None:
        ok, score, why = editor_check(own, title)
        if ok is None or score >= MIN_EDITOR_SCORE - 1:
            log(f"cover: the owner's photo is used (photo editor score {score or 'n/a'})")
            chosen = _own(own)
        else:
            log(f"cover: the owner's photo was rejected by the photo editor (score {score}: {why}); using the usual cover")
    if not chosen and text and allow_ai:
        from . import chart_cover
        if chart_cover.ON_SCHEDULED:
            chosen = chart_cover.make(title, text)
    for step in ("ai", "unsplash", "library"):     # same order as bijlinews (PIB and Commons no longer used)
        if chosen:
            break
        try:
            if step == "ai" and allow_ai:
                chosen = ai_scene(p)
            elif step == "unsplash" and allow_ai:
                chosen = unsplash_photo(p, title)
            elif step == "library":
                chosen = library_cover(title, summary, section, avoid)
        except Exception as e:
            log(f"cover: {step} step failed ({e})")
            chosen = None
        if chosen:
            break
    if not chosen:
        log("cover: no picture passed the checks, so the headline cover is used")
        chosen = headline_cover(title, section)
    if chosen.get("img") is not None:
        try:
            hook = clean_hook(p.get("hook", ""), title)
            chosen["cover_hook"] = hook
            pic = chosen.pop("img")
            data = _jpeg(_marked(pic, chosen))   # small logo + iccbiznews.com (from 17 Dec)
            url = host(data, f"{ym}/{slug}.jpg")
            if url:
                chosen["hosted_url"] = url
        except Exception as e:
            log(f"cover: labelling/hosting failed ({e})")
            chosen.pop("img", None)
    if not chosen.get("hosted_url"):
        return None if chosen["kind"] != "library" else chosen
    chosen["cover_label"] = label
    chosen.setdefault("fallback", False)
    chosen.setdefault("query", f"{chosen['kind']}: {chosen.get('key', '')}")
    if chosen["kind"] in ("pib", "commons", "ai", "unsplash"):
        remember(chosen["kind"], chosen.get("key", ""), chosen.get("inst", ""))
    log(f"cover: {chosen['kind']} with label '{label}'")
    return chosen
