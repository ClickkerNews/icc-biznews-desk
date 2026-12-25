"""Find a real photo, crop it so faces stay in frame, add ICC BizNews branding, host it on GitHub."""
import base64
import hashlib
import json
import random
import io
import os
import re

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

from . import config
from .util import log

W, H = 1200, 630
NAVY = (11, 31, 58)
GOLD = (176, 138, 62)
GOLD_ON_DARK = (201, 165, 92)
IVORY = (247, 244, 238)
FONT_DIR = os.getenv("FONT_DIR", "fonts")
USED_FILE = "state/photos_used.json"


def _photo_key(url):
    return re.sub(r"[?&].*$", "", url or "")


def _ledger():
    try:
        with open(USED_FILE) as f:
            d = json.load(f)
    except Exception:
        d = {}
    if isinstance(d, list):
        d = {"photos": d}
    d.setdefault("photos", [])
    d.setdefault("people", [])
    if not d.get("seeded"):  # first run: learn which photographers our recent posts already credit
        try:
            from . import google
            r = requests.get(f"{google.BLOG}/posts", headers=google._h(), timeout=60,
                             params={"maxResults": 60, "fetchBodies": "true", "status": "live",
                                     "fields": "items(content)"})
            for it in r.json().get("items", []):
                for m in re.findall(r'href="(https://(?:unsplash\.com/@|pixabay\.com/users/)[^"?]+)',
                                    it.get("content", "")):
                    if m not in d["people"]:
                        d["people"].append(m)
            d["seeded"] = 1
        except Exception as e:
            log(f"photo ledger seeding failed: {e}")
    return d


def _save_ledger(d):
    os.makedirs(os.path.dirname(USED_FILE), exist_ok=True)
    with open(USED_FILE, "w") as f:
        json.dump(d, f)


def _person(cand):
    return _photo_key(cand.get("credit_url") or "")


def _used():
    return set(_ledger()["photos"])


def _remember(cand):
    d = _ledger()
    if _photo_key(cand["url"]) not in d["photos"]:
        d["photos"].append(_photo_key(cand["url"]))
    p = _person(cand)
    if p and p not in d["people"]:
        d["people"].append(p)
    d["people"] = d["people"][-60:]  # a photographer can return after about 60 other photos
    _save_ledger(d)


# ---------- search ----------
def search_unsplash(query):
    key = os.getenv("UNSPLASH_ACCESS_KEY", "")
    if not key:
        return []
    try:
        r = requests.get("https://api.unsplash.com/search/photos", timeout=20,
                         params={"query": query, "orientation": "landscape", "per_page": 30,
                                 "content_filter": "high"},
                         headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"})
        r.raise_for_status()
        out = []
        for p in r.json().get("results", []):
            if p.get("premium") or p.get("plus") or p.get("width", 0) < 1600:
                continue
            out.append({"url": p["urls"]["raw"] + "&w=1800&q=85&fm=jpg", "by": p["user"]["name"],
                        "credit_url": p["user"]["links"]["html"] + "?utm_source=icc_biznews&utm_medium=referral",
                        "site": "Unsplash", "site_url": "https://unsplash.com/?utm_source=icc_biznews&utm_medium=referral",
                        "download_location": p["links"].get("download_location"),
                        "desc": " ".join(filter(None, [p.get("alt_description"), p.get("description"), " ".join(t.get("title", "") for t in (p.get("tags") or []) if isinstance(t, dict))]))})
        return out
    except Exception as e:
        log(f"unsplash failed: {e}")
        return []


def search_pixabay(query):
    key = os.getenv("PIXABAY_API_KEY", "")
    if not key:
        return []
    try:
        r = requests.get("https://pixabay.com/api/", timeout=20,
                         params={"key": key, "q": query, "image_type": "photo", "orientation": "horizontal",
                                 "min_width": 1600, "safesearch": "true", "per_page": 30})
        r.raise_for_status()
        return [{"url": h.get("largeImageURL"), "by": h.get("user", "Pixabay"), "credit_url": h.get("pageURL"),
                 "site": "Pixabay", "site_url": "https://pixabay.com", "desc": h.get("tags", "")}
                for h in r.json().get("hits", [])]
    except Exception as e:
        log(f"pixabay failed: {e}")
        return []


def search_wikimedia(query):
    ok_licences = ("cc0", "public domain", "pd", "cc by 4.0", "cc by 3.0", "cc by 2.0",
                   "cc by-sa 4.0", "cc by-sa 3.0", "cc by-sa 2.0")
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", timeout=20, headers=config.HTTP_HEADERS,
                         params={"action": "query", "format": "json", "generator": "search",
                                 "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 10,
                                 "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1800})
        r.raise_for_status()
        out = []
        for pg in (r.json().get("query", {}).get("pages", {}) or {}).values():
            ii = (pg.get("imageinfo") or [{}])[0]
            meta = ii.get("extmetadata", {})
            lic = (meta.get("LicenseShortName", {}).get("value") or "").lower()
            if ii.get("width", 0) < 1600 or not any(l in lic for l in ok_licences):
                continue
            artist = re.sub("<[^>]+>", "", meta.get("Artist", {}).get("value", "Wikimedia Commons")).strip()
            out.append({"url": ii.get("thumburl") or ii.get("url"), "by": artist[:60],
                        "credit_url": ii.get("descriptionurl"), "site": "Wikimedia Commons",
                        "site_url": ii.get("descriptionurl"), "licence": meta.get("LicenseShortName", {}).get("value"),
                        "desc": pg.get("title", "")})
        return out
    except Exception as e:
        log(f"wikimedia failed: {e}")
        return []


def clean_query(q):
    """Stock photo search must stay generic: drop bank, company and regulator names."""
    low = " " + q.lower() + " "
    for b in config.BRAND_WORDS:
        low = low.replace(" " + b + " ", " ")
    return " ".join(low.split())


def branded(cand):
    text = (cand.get("desc") or "").lower()
    return any(re.search(r"\b" + re.escape(b) + r"\b", text) for b in config.BRAND_WORDS)


FOREIGN = ["new york", "nyse", "wall street", "manhattan", "nasdaq", "american flag", "us flag",
           "u.s. flag", "united states", "usa", "america", "london", "uk flag", "union jack", "frankfurt",
           "tokyo", "hong kong", "chicago", "times square", "capitol", "white house", "federal reserve"]


def foreign(cand):
    """True when the photo's own description shows a foreign landmark or flag (wrong for Indian BFSI news)."""
    text = (cand.get("desc") or "").lower()
    return any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in FOREIGN)


def find_photo(queries, title=""):
    qs = []
    for q in queries:
        c = clean_query(q or "")
        if len(c.split()) >= 1:
            # Indian context first, then the plain search
            for v in ([c] if "india" in c else [c + " India", c]):
                if v not in qs:
                    qs.append(v)
    led = _ledger()
    _save_ledger(led)
    used, people = set(led["photos"]), set(led["people"])
    rejected = 0
    for q in qs:
        for finder in (search_unsplash, search_pixabay, search_wikimedia):
            cands = [c for c in finder(q) if not branded(c) and not foreign(c) and _photo_key(c["url"]) not in used
                     and _person(c) not in people]  # no repeat photos, and no photographer used recently
            top, rest = cands[:8], cands[8:]
            random.shuffle(top)  # vary the pick so generic searches don't return the same photo every time
            for cand in (top + rest)[:6]:
                try:
                    r = requests.get(cand["url"], timeout=40, headers=config.HTTP_HEADERS)
                    r.raise_for_status()
                    img = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if img.width < 1200 or img.height < 600:
                        continue
                    if title:  # Gemini looks at the photo: wrong country, logos, unrelated subject
                        from . import vision
                        v = vision.check(img, title)
                        if v and not v["ok"]:
                            log(f"photo rejected by vision check: {v.get('seen')} - {'; '.join(v['problems'])}")
                            used.add(_photo_key(cand["url"]))
                            rejected += 1
                            if rejected >= 6:
                                log("6 photos rejected: using the branded card instead")
                                return None, None
                            continue
                        cand["vision"] = v
                    if cand.get("download_location"):  # Unsplash API rule: register the download
                        try:
                            requests.get(cand["download_location"], timeout=10, headers={
                                "Authorization": f"Client-ID {os.getenv('UNSPLASH_ACCESS_KEY', '')}"})
                        except Exception:
                            pass
                    cand["query"] = q
                    log(f"photo: {cand['site']} / {cand['by']} for '{q}'")
                    return img, cand
                except Exception as e:
                    log(f"photo download failed: {e}")
    return None, None


# ---------- crop & brand ----------
def _faces(img):
    try:
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        gray = cv2.cvtColor(np.array(img.resize((img.width // 2, img.height // 2))), cv2.COLOR_RGB2GRAY)
        found = cascade.detectMultiScale(gray, 1.1, 5, minSize=(30, 30))
        return [(x * 2, y * 2, w * 2, h * 2) for (x, y, w, h) in found]
    except Exception:
        return []


def smart_crop(img):
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    faces = _faces(img)
    if faces:
        top = min(y for _, y, _, _ in faces)
        bottom = max(y + h for _, y, _, h in faces)
        cx = sum(x + w / 2 for x, _, w, _ in faces) / len(faces)
        y0 = max(0, min(img.height - H, int(top - 0.25 * H)))
        if bottom > y0 + H * 0.8:  # keep chins above the branding strip
            y0 = max(0, min(img.height - H, int(bottom - 0.8 * H)))
        x0 = max(0, min(img.width - W, int(cx - W / 2)))
    else:
        x0 = (img.width - W) // 2
        y0 = int((img.height - H) * 0.4)
    return img.crop((x0, y0, x0 + W, y0 + H))


def _font(name, size, fallback_bold=False):
    for f in name:
        p = os.path.join(FONT_DIR, f)
        if os.path.exists(p):
            try:
                ft = ImageFont.truetype(p, size)
                try:
                    ft.set_variation_by_name("Bold" if fallback_bold else "Medium")
                except Exception:
                    pass
                return ft
            except Exception:
                pass
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if fallback_bold else "DejaVuSans.ttf", size)
    except Exception:
        return ImageFont.load_default()


def brand(img):
    img = smart_crop(img).convert("RGBA")
    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    start = int(H * 0.55)
    for y in range(start, H):
        a = int(0.82 * 255 * ((y - start) / (H - start)))
        gd.line([(0, y), (W, y)], fill=NAVY + (a,))
    img = Image.alpha_composite(img, grad)
    d = ImageDraw.Draw(img)
    d.rectangle([0, H - 6, W, H], fill=GOLD)
    # logo mark (100-unit viewBox scaled to 40 px)
    sc, lx, ly = 0.40, 40, H - 74
    def box(r):
        return [lx + (50 - r) * sc, ly + (50 - r) * sc, lx + (50 + r) * sc, ly + (50 + r) * sc]
    lw = max(2, round(6 * sc))
    d.arc(box(39), 45, 315, fill=IVORY, width=lw)
    d.arc(box(25), 45, 315, fill=GOLD_ON_DARK, width=lw)
    for (x, y, w, h) in [(47, 39.5, 6, 21), (43.5, 37, 13, 3), (43.5, 60, 13, 3)]:
        d.rectangle([lx + x * sc, ly + y * sc, lx + (x + w) * sc, ly + (y + h) * sc], fill=GOLD_ON_DARK)
    wordmark = _font(["PlayfairDisplay.ttf"], 25, True)
    d.text((lx + 48, ly + 20), "ICC BizNews", font=wordmark, fill=IVORY, anchor="lm")
    out = io.BytesIO()
    q = 86
    while True:
        out.seek(0); out.truncate()
        img.convert("RGB").save(out, "JPEG", quality=q, optimize=True, progressive=True)
        if out.tell() <= 180_000 or q <= 60:
            break
        q -= 6
    return out.getvalue()


# ---------- host in the public media repository (served by jsDelivr CDN) ----------
def host(jpeg_bytes, path):
    token = os.getenv("MEDIA_TOKEN", "")
    repo = config.MEDIA_REPO
    if not token:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(jpeg_bytes)
        log(f"no MEDIA_TOKEN, saved locally: {path}")
        return None
    r = requests.put(f"https://api.github.com/repos/{repo}/contents/{path}", timeout=60,
                     headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                     json={"message": f"image: {os.path.basename(path)}", "branch": config.MEDIA_BRANCH,
                           "content": base64.b64encode(jpeg_bytes).decode()})
    r.raise_for_status()
    sha = r.json()["commit"]["sha"]
    url = f"https://cdn.jsdelivr.net/gh/{repo}@{sha}/{path}"
    # warm the CDN so the first reader does not wait
    for _ in range(3):
        try:
            if requests.get(url, timeout=30).status_code == 200:
                break
        except Exception:
            pass
    return url


PALETTES = [((11, 31, 58), (201, 165, 92)), ((14, 59, 67), (214, 178, 102)), ((74, 21, 36), (222, 186, 120)),
            ((33, 41, 54), (126, 176, 214)), ((20, 52, 38), (205, 180, 110)), ((44, 30, 70), (212, 172, 98))]
SECTION_NAMES = {"RBI": "RBI & Policy", "NBFC": "NBFC", "fintech": "Fintech", "insurance": "Insurance",
                 "IRDAI": "Insurance", "Indian stock market": "Markets", "Indian economy": "Economy",
                 "mutual funds": "Mutual Funds", "banking": "Banking", "Regulatory Compliance": "Regulation"}


def fallback_card(section, slug=""):
    """Branded card when no suitable photo exists. Colours and pattern change with every story, so cards don't repeat."""
    seed = int(hashlib.md5((slug or section).encode()).hexdigest(), 16)
    rnd = random.Random(seed)
    bg, accent = PALETTES[seed % len(PALETTES)]
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img, "RGBA")
    style = (seed // 7) % 4
    if style == 0:      # rising bars, like a chart
        x = 620
        for i in range(9):
            h = rnd.randint(80, 420)
            d.rectangle([x, H - 60 - h, x + 44, H - 60], fill=accent + (40 + i * 6,))
            x += 62
    elif style == 1:    # arcs off the right edge
        cx, cy = W + rnd.randint(-80, 80), rnd.randint(150, 480)
        for r in range(100, 760, rnd.choice([50, 60, 70])):
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=accent + (40,), width=3)
    elif style == 2:    # diagonal lines
        step = rnd.choice([28, 36, 44])
        for x in range(500, W + H, step):
            d.line([(x, 0), (x - H, H)], fill=accent + (34,), width=2)
    else:               # dot grid with a line chart
        for gx in range(640, W - 30, 34):
            for gy in range(60, H - 60, 34):
                d.ellipse([gx - 2, gy - 2, gx + 2, gy + 2], fill=accent + (50,))
        pts, y = [], rnd.randint(380, 480)
        for gx in range(640, W - 30, 68):
            y = max(90, min(H - 90, y + rnd.randint(-90, 60)))
            pts.append((gx, y))
        d.line(pts, fill=accent + (200,), width=5)
    kicker = _font(["Inter.ttf"], 24)
    d.rectangle([64, 226, 112, 230], fill=accent)
    d.text((64, 246), SECTION_NAMES.get(section, section).upper(), font=kicker, fill=accent)
    big = _font(["PlayfairDisplay.ttf"], 66, True)
    d.text((64, 286), "ICC BizNews", font=big, fill=IVORY)
    small = _font(["Inter.ttf"], 24)
    d.text((64, 380), "Banking  \u00b7  NBFC  \u00b7  Fintech  \u00b7  Insurance", font=small, fill=IVORY + (190,))
    d.rectangle([0, H - 6, W, H], fill=accent)
    return img


def make_image(queries, slug, ym, section="banking", title="", summary="", avoid=()):
    """Cover image: an AI library image first; stock photos only when STOCK_PHOTOS is on; the branded
    card as the last resort."""
    try:
        from . import cover, library
        # with a headline, a stored picture must pass the photo editor (25 Dec 2026: milk cans on a cyberattack story)
        lib_img = (cover.library_cover(title, summary, section, avoid) if title
                   else library.image_for(title, summary, section, avoid))
        if lib_img:
            lib_img.pop("img", None)
            log(f"cover image from the library: {lib_img['library']}")
            return lib_img
    except Exception as e:
        log(f"image library failed: {e}")
    img, cand = (None, None)
    if config.STOCK_PHOTOS:
        img, cand = find_photo(queries, title)
    if img is None:
        log("no suitable photo: using the branded fallback card")
        card = fallback_card(section, slug)
        out = io.BytesIO()
        card.save(out, "JPEG", quality=88, optimize=True)
        url = host(out.getvalue(), f"{ym}/{slug}.jpg")
        return {"hosted_url": url, "by": "ICC BizNews", "site": "ICC BizNews", "credit_url": "", "site_url": "",
                "fallback": True, "query": "fallback card", "credit_text": ""}
    credit = f"Photo: {cand['by']} / {cand['site']}"
    if len(credit) > 60:
        credit = credit[:57] + "..."
    data = brand(img)
    url = host(data, f"{ym}/{slug}.jpg")
    if url:
        _remember(cand)
    cand["hosted_url"] = url
    cand["credit_text"] = credit
    cand["bytes"] = len(data)
    return cand
