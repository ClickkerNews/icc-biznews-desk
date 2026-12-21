"""Official-document explainers (from 17 Dec 2026).

The robot reads new RBI, SEBI and IRDAI documents straight from the regulators (RSS feeds and the IRDAI circulars
page), skips routine items, groups same-day sibling circulars (e.g. one change issued separately for seven bank
types) and offers each new document as an "explainer" topic. The story is written from the official text only
(the PDF or web page), in the explainer format (writer.EXPLAINER_PROMPT).

No duplicates:
  - every document is remembered in state/official_seen.json by its official address and group key;
  - a document already used as a source of a live post (history source_urls) is never offered again;
  - same-day siblings become one topic; the story checks against recent posts still run (gates.same_event).
"""
import io
import re
import html as H
from datetime import timedelta
from email.utils import parsedate_to_datetime

import feedparser
import requests

from . import config
from .research import fetch_text
from .topics import section_of
from .util import fix_mojibake, log, load_json, save_json, now_ist

STATE = "state/official_seen.json"
MAX_AGE_DAYS = 10          # older documents are not offered (the site covers what is new)
PER_RUN = 3                # topics offered per run (the run publishes at most its slot count)
FEEDS = [("RBI", "RBI notifications", "https://www.rbi.org.in/notifications_rss.xml"),
         ("RBI", "RBI press releases", "https://www.rbi.org.in/pressreleases_rss.xml"),
         ("SEBI", "SEBI", "https://www.sebi.gov.in/sebirss.xml")]
IRDAI_PAGE = "https://irdai.gov.in/circulars"

# Routine items that are not worth an explainer (same list as the Circular Tracker, plus market operations).
SKIP = re.compile(r"money market operations|variable rate (reverse )?repo|\bVRRR?\b|appeal no|auction|treasury bill|"
                  r"weekly statistical|reserve money|state government securities|underwriting|cut-off|result of|"
                  r"\bRC No|recovery|attachment|release order|certificate of completion|adjudication|settlement order|"
                  r"filed by|defaulter|exemption order|in the matter of|statement of position|redemption price|"
                  r"premature redemption|notice of demand|lending facility|liquidity adjustment|overnight|sale of|"
                  r"conversion|switch of|issuance calendar|g-sec|t-bill|cash management bill|final order|interim order|"
                  r"order in respect|list of properties|monetary penalty|imposes penalty|penalty on|"
                  r"awareness month|observance of|hindi|swachh|vigilance awareness", re.I)
# RBI press releases carry mostly operations and penalties; only these kinds become explainers.
RBI_PR_SKIP = re.compile(r"extension of|[-–]\s*extension|modification of directions|withdrawal of directions", re.I)
RBI_PR_KEEP = re.compile(r"draft|discussion paper|framework|directions under section 35a|cancel\w*.*licen[cs]e|"
                         r"licen[cs]e.*cancel|amalgamation|guidelines|master direction|scheme|review of|"
                         r"statement on developmental|monetary policy statement|consultation", re.I)
BANK_TYPES = {"commercial", "banks", "bank", "small", "finance", "payments", "local", "area", "regional", "rural",
              "urban", "co", "operative", "cooperative", "co-operative", "state", "central", "district", "the",
              "of", "and", "reserve", "india"}


def _get(url, **kw):
    return requests.get(url, headers=config.HTTP_HEADERS, timeout=kw.pop("timeout", 30), **kw)


def _date(entry):
    for k in ("published", "updated"):
        try:
            return parsedate_to_datetime(entry.get(k)).date()
        except Exception:
            pass
    m = re.search(r"(\d{1,2}) ([A-Za-z]{3})[a-z]*,? (\d{4})", entry.get("published", ""))
    if m:
        from datetime import datetime
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %b %Y").date()
        except ValueError:
            pass
    return None


def _wanted(reg, feed, title, link):
    if SKIP.search(title):
        return False
    if feed == "RBI press releases":
        return bool(RBI_PR_KEEP.search(title)) and not RBI_PR_SKIP.search(title)
    if reg == "SEBI":
        low = link.lower()
        return ("/legal/circulars/" in low or "/legal/master-circulars/" in low or "/legal/regulations/" in low
                or ("/reports-and-statistics/reports/" in low and "consultation" in title.lower()))
    return True


def group_key(reg, title):
    """Siblings share a key: 'RBI (Commercial Banks - Branch Authorisation) Amendment Directions, 2026' and the same
    title for Payments Banks both become 'RBI:authorisation amendment branch directions'."""
    t = title.lower()
    m = re.match(r"reserve bank of india\s*\((.*?)\s*[-–]\s*(.*?)\)\s*(.*)", t)
    if m:
        t = m.group(2) + " " + m.group(3)
    words = sorted(set(w for w in re.findall(r"[a-z]+", t) if w not in BANK_TYPES and len(w) > 2))
    return reg + ":" + " ".join(words)


def _irdai_items():
    out = []
    try:
        s = _get(IRDAI_PAGE, timeout=40).text
    except Exception as e:
        log(f"IRDAI circulars page failed: {e}")
        return out
    from datetime import datetime
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S)[1:40]:
        cells = [re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        links = [H.unescape(l) for l in re.findall(r'href="([^"]+)"', row) if "/documents/" in l]
        if len(cells) < 5 or not links:
            continue
        title = cells[2].split(" / ", 1)[-1].replace(".pdf", "").strip()
        try:
            d = datetime.strptime(cells[4], "%d-%m-%Y").date()
        except ValueError:
            continue
        out.append({"reg": "IRDAI", "feed": "IRDAI", "title": title, "url": links[0], "date": d})
    return out


def candidates():
    items = []
    for reg, feed, url in FEEDS:
        try:
            d = feedparser.parse(_get(url).content)
        except Exception as e:
            log(f"official feed failed: {feed} ({e})")
            continue
        for e in d.entries:
            title, link = fix_mojibake((e.get("title") or "").strip()), (e.get("link") or "").strip()
            if title and link and _wanted(reg, feed, title, link):
                items.append({"reg": reg, "feed": feed, "title": title, "url": link, "date": _date(e)})
    items += [i for i in _irdai_items() if not SKIP.search(i["title"])]
    cutoff = (now_ist() - timedelta(days=MAX_AGE_DAYS)).date()
    return [i for i in items if i["date"] and i["date"] >= cutoff]


def _pdf_text(url):
    from pypdf import PdfReader
    r = _get(url, timeout=60)
    r.raise_for_status()
    reader = PdfReader(io.BytesIO(r.content))
    return "\n".join((p.extract_text() or "") for p in reader.pages[:25])


def doc_text(item):
    """The official text: the SEBI circular PDF, the IRDAI PDF, or the RBI page itself."""
    url = item["url"]
    try:
        if url.lower().split("?")[0].endswith(".pdf") or item["reg"] == "IRDAI":
            return fix_mojibake(_pdf_text(url))
        if item["reg"] == "SEBI":
            page = _get(url).text
            pdfs = re.findall(r"(https?://www\.sebi\.gov\.in/sebi_data/attachdocs/[^\"'\s]+\.pdf)", page)
            if pdfs:
                t = _pdf_text(pdfs[0])
                if len(t) > 400:
                    item["pdf"] = pdfs[0]
                    return fix_mojibake(t)
        return fetch_text(url)
    except Exception as e:
        log(f"official document unreadable: {url} ({e})")
        return ""


def _norm(url):
    return re.sub(r"^https?://(www\.)?", "", str(url or "").strip().lower()).rstrip("/")


def _used_urls(history):
    used = set()
    for h in history:
        if h.get("status") == "live":
            used.update(_norm(u) for u in (h.get("source_urls") or []) if u)
            if h.get("source_url"):
                used.add(_norm(h["source_url"]))
    return used


GENERIC = {"directions", "direction", "amendment", "amendments", "framework", "guidelines", "circular", "review",
           "master", "reserve", "bank", "banks", "india", "indian", "sebi", "irdai", "rbi", "regulations", "under",
           "with", "from", "into", "that", "this", "their", "relating", "related", "standard", "procedures",
           "providing", "issued", "issue", "2025", "2026", "2027", "rules", "rule", "new", "finalises", "sets"}


def _key_words(text):
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if len(w) > 3 and w not in GENERIC}


def covered_by_recent(title, recent_titles):
    """True when a live post of the last 14 days already tells this document's story (title words overlap)."""
    a = _key_words(re.sub(r"reserve bank of india\s*\((.*?)\s*[-–]\s*", "(", title, flags=re.I))
    if not a:
        return False
    for t in recent_titles:
        b = _key_words(t)
        shared = a & b
        if len(shared) >= 3 or (len(shared) >= 2 and len(shared) >= 0.5 * min(len(a), len(b))):
            return t
    return False


AI_CHECK = """Below is a new official document and the headlines ICC BizNews published in the last 14 days.
Has any headline ALREADY reported this same document or decision (same regulator, same rule change), even in
different words (e.g. "pay" for "remuneration", "eases" for "rationalises")? Different documents on a similar
topic do not count.

NEW DOCUMENT: {title}
FIRST LINES: {text}

HEADLINES:
{headlines}

Return ONLY JSON: {{"covered": true or false, "headline": "the matching headline or empty"}}"""


def ai_covered(title, text, recent_titles):
    """Second duplicate check (after the word check): ask the AI whether a recent headline already told this
    document's story. Returns the matching headline or ''. On any error, '' (the word check still applies)."""
    if not recent_titles:
        return ""
    try:
        from .writer import ask_json
        heads = "\n".join(f"- {t}" for t in recent_titles[:120] if t)
        out = ask_json(AI_CHECK.format(title=title, text=re.sub(r"\s+", " ", text[:900]), headlines=heads),
                       budget=60)
        if out.get("covered") is True:
            return str(out.get("headline") or "a recent post")
    except Exception as e:
        log(f"official AI duplicate check failed: {e}")
    return ""


def topics(history, limit=PER_RUN):
    """New official documents as explainer topics, newest first, siblings grouped, never repeated."""
    seen = load_json(STATE, {})
    used = _used_urls(history)
    since = (now_ist() - timedelta(days=14)).isoformat()
    recent_titles = [h.get("title", "") for h in history if h.get("status") == "live" and h.get("time", "") >= since]
    recent = str((now_ist() - timedelta(days=30)).date())
    seen_keys = {v.get("key") for v in seen.values() if v.get("key") and v.get("date", "") >= recent
                 and not (v.get("status") == "unreadable" and v.get("tries", 1) < 3)}  # unreadable: retried
    groups = {}
    for it in sorted(candidates(), key=lambda i: i["date"], reverse=True):
        old = seen.get(it["url"])
        if (old and not (old.get("status") == "unreadable" and old.get("tries", 1) < 3)) or _norm(it["url"]) in used:
            continue
        key = group_key(it["reg"], it["title"])
        if key in seen_keys:
            continue
        groups.setdefault((key, it["date"]), []).append(it)
    out = []
    for (key, d), its in groups.items():
        if len(out) >= limit:
            break
        main = its[0]
        dup = covered_by_recent(main["title"], recent_titles)
        if dup:
            log(f"official item already covered by a recent post ('{dup}'): {main['title']}")
            for i in its:
                seen[i["url"]] = {"key": key, "date": str(d), "status": "covered"}
            continue
        text = doc_text(main)
        if len(text) < 400:
            tries = (seen.get(main["url"]) or {}).get("tries", 0) + 1  # PDF may not be up yet: retried 3 times
            seen[main["url"]] = {"key": key, "date": str(d), "status": "unreadable", "tries": tries}
            log(f"official document unreadable (try {tries} of 3): {main['title']}")
            continue
        dup = ai_covered(main["title"], text, recent_titles)
        if dup:
            log(f"official item already covered (AI check: '{dup}'): {main['title']}")
            for i in its:
                seen[i["url"]] = {"key": key, "date": str(d), "status": "covered"}
            continue
        src = [{"outlet": f"{main['reg']} (official document)", "title": main["title"],
                "url": main.get("pdf") or main["url"], "official": True, "text": text[:12000]}]
        headline = main["title"]
        if len(its) > 1:  # siblings: one explainer names all the bank types / entities covered
            names = "; ".join(i["title"] for i in its[:8])
            headline = (f"{main['title']} (issued the same day as {len(its)} near-identical documents: {names}. "
                        f"Write ONE explainer covering all of them)")
        section = {"RBI": "RBI", "IRDAI": "insurance"}.get(main["reg"]) or section_of(main["title"] + " " + text[:600])
        if main["reg"] == "SEBI" and section not in ("mutual funds", "Indian stock market"):
            section = "Indian stock market"
        out.append({"headline": headline, "format": "explainer", "preset_sources": src, "section": section,
                    "score": 7.0, "outlets": [main["reg"]], "official": True, "trend": False, "signals": [],
                    "level": 2, "official_key": key, "doc_urls": [i["url"] for i in its],
                    "source_url": main["url"]})
    save_json(STATE, seen)
    log(f"official explainer topics: {len(out)}")
    return out


def mark(topic, status, post_url=None):
    """Remember the documents of an explainer topic so they are never offered again."""
    seen = load_json(STATE, {})
    for u in topic.get("doc_urls") or []:
        seen[u] = {"key": topic.get("official_key"), "date": str(now_ist().date()), "status": status,
                   "post": post_url}
    save_json(STATE, seen)
