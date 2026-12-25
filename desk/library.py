"""ICC BizNews AI image library: cover images made in Google Flow, hosted on Blogger.

The library is the unpublished Blogger post "AI image library - do not publish". Every image in it is a
cover the robot may use; the file name is the image's topic (rate-hike.jpg, gold-loan.jpg ...). To add
images, upload them to that draft and save it: the robot reads the draft at the start of every run.
desk/image_library.json is a backup copy used when the draft cannot be read.
"""
import json
import os
import re
from datetime import timedelta

import requests

from . import config
from .util import log, load_json, save_json, now_ist, tokens

BACKUP_FILE = os.path.join(os.path.dirname(__file__), "image_library.json")
USED_FILE = os.getenv("LIBRARY_USED_FILE") or "state/library_used.json"
ALL_USED_FILES = ["state/library_used.json", "state/library_used_archive.json"]  # robot stories + archive rewrites
CREDIT = "AI illustration · ICC BizNews"

# Extra search words for the first set, whose file names are general (banking-01 ...).
HINTS = {
    "banking": "bank branch banking deposits accounts", "economy": "economy gdp growth inflation fiscal",
    "fintech": "fintech upi digital payments app wallet", "insurance": "insurance policy insurer irdai premium",
    "leadership": "appointment ceo md chairman board director", "legal": "court order sebi penalty legal ruling",
    "loans": "loan lending credit borrowers nbfc", "markets": "sensex nifty stock market shares investors",
    "rbi-rates": "rbi repo rate monetary policy mpc interest rates", "results": "quarterly results profit earnings",
    "savings": "savings deposits interest small savings",
}

_lib = None
CATALOG_FILE = os.path.join(os.path.dirname(__file__), "image_catalog.json")
_cat = None


def catalog():
    global _cat
    if _cat is None:
        _cat = load_json(CATALOG_FILE, {}).get("images", {})
    return _cat


def describe(name):
    """What the image shows, for choosing: its printed label and scene."""
    c = catalog().get(name)
    if c is None:
        base = re.sub(r"-\d+$", "", name)
        if base in HINTS:  # a general image we have not described: its label is unknown
            return f"{base} image (printed text unknown)"
        return f"label '{base.replace('-', ' ').upper()}'"
    label = f"label '{c['label']}'" if c.get("label") else "no printed text"
    return f"{label}; {c.get('shows', '')}".strip("; ")


def _known_free(name):
    """A fallback must be an image we have checked: no printed text and no direction."""
    return bool(catalog().get(name, {}).get("neutral"))


def _clean_url(src):
    src = src.replace("http://", "https://")
    return re.sub(r"/(s\d+(-[a-z]+)?|w\d+-h\d+(-[a-z0-9-]+)?)/([^/]+)$", r"/s1200/\4", src)


def _from_draft():
    from . import google
    pid = config.LIBRARY_POST_ID
    if not pid:
        return {}
    r = requests.get(f"{google.BLOG}/posts/{pid}", headers=google._h(), timeout=60,
                     params={"view": "AUTHOR", "fields": "content,status"})
    r.raise_for_status()
    out = {}
    for src in re.findall(r'<img[^>]*src="([^"]+)"', r.json().get("content", "")):
        m = re.search(r"/([^/]+?)\.(?:jpe?g|png|webp)$", src, re.I)
        if m:
            out[m.group(1).lower()] = _clean_url(src)
    return out


def load():
    """{name: url} for every usable library image."""
    global _lib
    if _lib is not None:
        return _lib
    lib = load_json(BACKUP_FILE, {})
    try:
        found = _from_draft()
        log(f"image library: {len(found)} images in the Blogger draft")
        lib.update(found)
        if found and len(found) >= len(load_json(BACKUP_FILE, {})):
            try:
                save_json(BACKUP_FILE, dict(sorted(lib.items())))  # keep the backup copy up to date
            except Exception:
                pass
    except Exception as e:
        log(f"image library: could not read the Blogger draft ({e}); using the backup list")
    skip = {s.strip().lower() for s in config.LIBRARY_SKIP if s.strip()}
    _lib = {k: v for k, v in lib.items() if k not in skip}
    log(f"image library: {len(_lib)} usable images")
    return _lib


def _words(name):
    base = re.sub(r"-\d+$", "", name)
    return f"{base.replace('-', ' ')} {HINTS.get(base, '')}".strip()


# ---------- what was used when ----------
def _uses():
    out = []
    for f in ALL_USED_FILES:
        out += load_json(f, {"uses": []}).get("uses", [])
    return out


def recently_used(days=None):
    days = config.LIBRARY_REPEAT_DAYS if days is None else days
    since = (now_ist() - timedelta(days=days)).strftime("%Y-%m-%d")
    return {u["name"] for u in _uses() if u.get("date", "") >= since}


def ever_used():
    return {u["name"] for u in _uses()}


def remember(name, post_id=None, date=None):
    d = load_json(USED_FILE, {"uses": []})
    d.setdefault("uses", []).append({"name": name, "post": str(post_id or ""),
                                     "date": date or now_ist().strftime("%Y-%m-%d")})
    save_json(USED_FILE, d)


# ---------- choosing ----------
PICK_PROMPT = """You choose the cover image for a story on ICC BizNews, an Indian banking and finance news site.
Each image is an AI still-life; most carry one printed label. The list says what is printed on it and what it shows.

Story headline: "{title}"
Story summary: "{summary}"

Images (name: what it shows):
{names}

Pick the 3 best images for this story, best first.
- The label must match the story's main subject (a repo-rate decision -> rates images; a gold loan story ->
  gold-loan; an insurance claims story -> claim images).
- Never pick an image that contradicts the story: no "markets-up"/"sensex-up" for a fall, no "rate-hike"
  for a cut or a pause, no "rupee-gains" when the rupee falls, no "loan-approved" for a rejection.
- NEVER pick an image whose printed label names a different subject from the story (e.g. "IPO PROSPECTUS" for
  a court case, "FRAUD ALERT" for a product launch). An image with no printed text is better than a wrong label.
- If nothing fits closely, pick an image with "no printed text" whose scene suits the story's sector.
Return ONLY JSON: {{"picks": ["name", "name", "name"]}}"""


def _ai_picks(title, summary, lib):
    from . import writer
    names = "\n".join(f"{n}: {describe(n)}" for n in sorted(lib))
    out = writer.ask_json(PICK_PROMPT.format(title=title, summary=(summary or "")[:400], names=names), budget=60, room=2000)
    return [p.strip().lower() for p in out.get("picks", []) if isinstance(p, str) and p.strip().lower() in lib]


def _word_picks(title, summary, lib, section=""):
    """Backup when the AI is down: an image whose whole label appears in the headline ("gold loan" ->
    gold-loan), longest label first; then general sector images whose topic words appear in the headline."""
    tw = set(tokens(title))
    full, general = [], []
    kw = _key_words(title)
    df = {}  # how many scene images share each word: rare words ("ipo") count more than common ones ("fintech")
    for n in lib:
        if n in catalog() and not catalog()[n].get("label"):
            for w in _key_words(catalog()[n].get("shows", "")):
                df[w] = df.get(w, 0) + 1
    for n in lib:
        base = re.sub(r"-\d+$", "", n)
        core = set(tokens(base.replace("-", " "))) - {"and", "vs", "2"}
        if n in catalog() and not catalog()[n].get("label"):
            s = sum(1.0 / df[w] for w in kw & _key_words(catalog()[n].get("shows", "")))
            if s and base == SECTION_BASE.get(section, ""):
                s += 1  # a matching image from the story's own section wins
                general.append((s, n))
        elif base in HINTS and n not in catalog():
            continue  # printed text unknown: never chosen by word matching
        elif core and core <= tw:
            full.append((len(core), n))
    full.sort(key=lambda x: -x[0])
    general.sort(key=lambda x: -x[0])
    return [n for _, n in full[:4]] + [n for _, n in general[:4]]


STOP = set("the and for with from into over that this its are was has have not new after before amid about more "
           "than gets get says said will can may india indian rs crore lakh per cent".split())
SECTION_BASE = {"insurance": "insurance", "IRDAI": "insurance", "fintech": "fintech", "Indian stock market": "markets",
                "mutual funds": "markets", "Indian economy": "economy", "RBI": "rbi-rates", "NBFC": "loans",
                "banking": "banking", "Regulatory Compliance": "legal"}


def _key_words(text):
    return {w for w in tokens(text) if len(w) >= 3 and w not in STOP and not w[0].isdigit()}


def fits(name, title, section=""):
    """A scene image (no printed text) suits a story only when its topic words share a word with the headline,
    or it belongs to the story's own section. Labelled images are judged by their label in the AI prompt.
    Added 7 Dec 2026: an IPO story got 'economy-29' (a highway through fields) from a weak AI pick."""
    c = catalog().get(name)
    if not c or c.get("label"):
        return True
    shows = c.get("shows", "")
    m = re.search(r"\(([^)]*)\)", shows)
    if _key_words(m.group(1) if m else shows) & _key_words(title):
        return True
    return re.sub(r"-\d+$", "", name) == SECTION_BASE.get(section, "")


def pick(title, summary="", avoid=(), section=""):
    """Best library image for a story: {name, url} or None. Skips images used in the last N days and
    anything in `avoid`; falls back to word matching when the AI is not available."""
    lib = load()
    if not lib:
        return None
    blocked = recently_used() | set(avoid) | {n for n, c in catalog().items() if c.get("avoid")}
    picks = []
    try:
        picks = _ai_picks(title, summary, lib)
        log(f"image library: AI picks {picks}")
        off = [p for p in picks if not fits(p, title, section)]
        if off:
            log(f"image library: AI picks that do not fit the story, skipped: {off}")
            picks = [p for p in picks if p not in off]
    except Exception as e:
        log(f"image library: AI pick failed ({e}); matching words instead")
    picks += [p for p in _word_picks(title, summary, lib, section) if p not in picks]
    for p in picks:
        if p not in blocked:
            return {"name": p, "url": lib[p]}
    # nothing that fits is free: take the least recently used checked image with no printed text and no
    # direction, from the story's sector if possible (never a random labelled image)
    base = {"insurance": "insurance", "IRDAI": "insurance", "fintech": "fintech", "Indian stock market": "markets",
            "mutual funds": "markets", "Indian economy": "economy", "RBI": "rbi-rates", "NBFC": "banking",
            "Regulatory Compliance": "legal"}.get(section, "banking")
    free = [n for n in lib if _known_free(n) and n not in set(avoid)]
    general = [n for n in free if re.sub(r"-\d+$", "", n) == base]
    pool = general or free
    if not pool:
        return None
    last = {}
    for u in _uses():
        last[u["name"]] = max(last.get(u["name"], ""), u.get("date", ""))
    p = min(pool, key=lambda n: last.get(n, ""))
    return {"name": p, "url": lib[p]}


def image_for(title, summary="", section="", avoid=()):
    """The image dict make_image() returns, for a library image."""
    p = pick(title, summary, avoid, section)
    if not p:
        return None
    return {"hosted_url": p["url"], "library": p["name"], "by": "AI illustration", "site": "ICC BizNews",
            "credit_url": "", "site_url": "", "fallback": False, "query": f"library: {p['name']}",
            "credit_text": CREDIT, "licence": ""}
