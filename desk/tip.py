"""Tip line (23 Dec 2026): a link the owner shares (X, LinkedIn, YouTube, a news site, a regulator's page) becomes a
story. Started by .github/workflows/tip.yml, from the Telegram bot (Cloudflare Worker) or the Chrome right-click.

Rules for a finance site:
  - the social post is only the TIP: the story is written from proper sources (the regulator, the company, news
    reports found in the robot's own feeds) and the post is quoted with credit, never copied;
  - published only when confirmed: one official source, or two independent non-social sources. Otherwise the story
    is saved as a DRAFT and the owner is told why (check it in Blogger, then press Publish);
  - the owner's photo (sent with the tip) becomes the cover after the photo-editor check; images from the post are
    never used;
  - 'embed' in the note shows the original X post in the article (X's official embed); 'draft' keeps it as a draft.
"""
import html as H
import io
import os
import re
from urllib.parse import urlparse

import requests

from . import config
from .research import fetch_text
from .topics import _key_tokens, collect_items, level_of, relevance, section_of
from .util import log

SOCIAL = re.compile(r"(^|\.)(x\.com|twitter\.com|linkedin\.com|facebook\.com|fb\.watch|instagram\.com|threads\.net|"
                    r"youtube\.com|youtu\.be|t\.me|reddit\.com|whatsapp\.com)$", re.I)
OFFICIAL_SITES = ("rbi.org.in", "sebi.gov.in", "irdai.gov.in", "npci.org.in", "pib.gov.in", "pfrda.org.in",
                  "ibbi.gov.in", "finmin.nic.in", "mca.gov.in", "incometaxindia.gov.in", "nseindia.com", "bseindia.com")
OFFICIAL_HANDLES = {"rbi", "sebi_india", "irdai_india", "finminindia", "pib_india", "npci_npci", "pfrda_official",
                    "nseindia", "bseindia", "incometaxindia", "nsitharaman", "dfs_india", "mcagov"}
PER_DAY = int(os.getenv("TIP_PER_DAY") or "5")


def host_of(url):
    return urlparse(url or "").netloc.lower().replace("www.", "")


def is_social(url):
    return bool(SOCIAL.search(host_of(url)))


def is_x(url):
    return host_of(url) in ("x.com", "twitter.com", "mobile.twitter.com")


def note():
    return os.getenv("TIP_NOTE", "").strip()


def wants(word):
    return bool(re.search(rf"\b{word}\b", note(), re.I))


def clean_note():
    """The owner's note without the control words."""
    return re.sub(r"\b(embed|draft)\b", "", note(), flags=re.I).strip(" ,.;:-")


# ---------- replies to the owner ----------
def reply(text):
    """Telegram message to the owner (the chat the tip came from, else the TIP_CHAT_ID variable). Never raises."""
    token = os.getenv("TIP_BOT_TOKEN", "").strip()
    chat = os.getenv("TIP_CHAT", "").strip() or os.getenv("TIP_CHAT_ID", "").strip()
    if not token or not chat:
        try:
            from . import social
            social.desk("ICC Tip line", re.sub(r"<[^>]+>", "", text))
        except Exception:
            pass
        return
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30,
                          json={"chat_id": chat, "text": text, "parse_mode": "HTML",
                                "link_preview_options": {"is_disabled": True}})
        if not r.ok:
            log(f"tip reply failed: {r.text[:200]}")
    except Exception as e:
        log(f"tip reply failed: {e}")


# ---------- reading the tip ----------
def x_post(url):
    """Text of an X post through the public fxtwitter API (no login). None if it cannot be read."""
    m = re.search(r"/status(?:es)?/(\d+)", url)
    if not m:
        return None
    try:
        r = requests.get(f"https://api.fxtwitter.com/status/{m.group(1)}", timeout=20,
                         headers={"User-Agent": "ICCBizNewsDesk/1.0 (+https://www.iccbiznews.com)"})
        t = (r.json() or {}).get("tweet") if r.ok else None
        if not t or not t.get("text"):
            return None
        a = t.get("author") or {}
        return {"text": t["text"].strip(), "name": a.get("name", ""), "handle": a.get("screen_name", ""),
                "date": t.get("created_at", ""), "quote": ((t.get("quote") or {}).get("text") or "").strip()}
    except Exception as e:
        log(f"tip: X post unreadable ({e})")
        return None


def page_title(url):
    try:
        r = requests.get(url, headers=config.HTTP_HEADERS, timeout=25)
        m = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
        return H.unescape(re.sub(r"\s+", " ", m.group(1)).strip()) if m else ""
    except Exception:
        return ""


def corroboration(text, skip_url, limit=4):
    """News and official items from the robot's own feeds (last 3 days) about the same thing."""
    key = _key_tokens(text)
    if len(key) < 3:
        return []
    scored = []
    for it in collect_items(max_age=72):
        if it.get("gn") or not it.get("link") or it["link"] == skip_url:
            continue
        tt = _key_tokens(it["title"] + " " + (it.get("summary") or "")[:200])
        shared = key & tt
        if len(shared) >= 3 and len(shared) >= 0.4 * len(_key_tokens(it["title"]) or {1}):
            scored.append((len(shared) + (2 if it["official"] else 0), it))
    out, outlets = [], set()
    for _, it in sorted(scored, key=lambda x: -x[0]):
        if it["outlet"] in outlets:
            continue
        outlets.add(it["outlet"])
        out.append(it)
        if len(out) >= limit:
            break
    log(f"tip: {len(out)} matching reports in the feeds: {[i['outlet'] for i in out]}")
    return out


def build_topic(url):
    """The topic for make_story, or None when there is nothing to write from."""
    host = host_of(url)
    official_site = any(d in host for d in OFFICIAL_SITES)
    the_note = clean_note()
    preset, items, lead = [], [], ""
    if is_x(url):
        p = x_post(url)
        if p:
            who = f"{p['name']} (@{p['handle']})" if p["handle"] else p["name"]
            text = p["text"] + (f"\n\nQuoted post: {p['quote']}" if p["quote"] else "")
            preset.append({"outlet": f"Post on X by {who}", "title": p["text"][:120], "url": url,
                           "official": p["handle"].lower() in OFFICIAL_HANDLES,
                           "text": f"Post on X by {who}, {p['date']}:\n{text}"})
            lead = p["text"]
    elif not is_social(url):
        title = page_title(url)
        items.append({"outlet": "RBI" if "rbi.org.in" in host else ("SEBI" if "sebi.gov.in" in host else host),
                      "title": title or url, "link": url, "summary": "", "age": 0.5, "official": official_site})
        lead = title
    else:  # LinkedIn, YouTube, Instagram...: usually not readable without login; the note carries it
        text = fetch_text(url)
        if len(text) >= 200:
            preset.append({"outlet": f"Post on {host}", "title": text[:120], "url": url, "official": False,
                           "text": text[:4000]})
            lead = text[:300]
    about = " ".join(x for x in (the_note, lead) if x)
    if not about:
        return None
    items += corroboration(about, url)
    headline = (lead or the_note)[:220]
    if the_note and lead:
        headline += f" (editor's angle: {the_note})"
    official = official_site or any(s["official"] for s in preset) or any(i["official"] for i in items)
    return {"headline": headline, "score": 99.0, "outlets": sorted({i["outlet"] for i in items} | {s["outlet"] for s in preset}),
            "official": official, "trend": False, "items": items, "preset_sources": preset,
            "relevance": relevance(about), "freshest_hours": 0.5, "demand": 0, "signals": [],
            "section": section_of(about), "level": level_of(lead or the_note, official), "crowded": False,
            "source_url": url, "trigger": "tip"}


def confirmed(sources):
    """Published only with one official source or two independent non-social sources."""
    if any(s.get("official") for s in sources):
        return True
    return len({host_of(s.get("url")) for s in sources if s.get("url") and not is_social(s["url"])}) >= 2


# ---------- the owner's photo ----------
def owner_photo():
    """The photo sent with the tip (Telegram file id in TIP_PHOTO), as a PIL image, or None."""
    fid, token = os.getenv("TIP_PHOTO", "").strip(), os.getenv("TIP_BOT_TOKEN", "").strip()
    if not fid or not token:
        return None
    try:
        from PIL import Image
        r = requests.get(f"https://api.telegram.org/bot{token}/getFile", params={"file_id": fid}, timeout=30)
        path = r.json()["result"]["file_path"]
        data = requests.get(f"https://api.telegram.org/file/bot{token}/{path}", timeout=60).content
        img = Image.open(io.BytesIO(data))
        if img.width < 600:
            log(f"tip: photo too small ({img.width}px), not used")
            return None
        return img
    except Exception as e:
        log(f"tip: photo not readable ({e})")
        return None


def embed_html(url):
    """X's official embed of the original post (shown only when the owner asks with 'embed')."""
    if not is_x(url):
        return ""
    u = re.sub(r"^https?://(www\.|mobile\.)?(x|twitter)\.com", "https://twitter.com", url.split("?")[0])
    return (f'<blockquote class="twitter-tweet" data-dnt="true" style="margin:1.2em auto"><a href="{H.escape(u)}">'
            f'View the original post on X</a></blockquote>'
            f'<script async src="https://platform.twitter.com/widgets.js" charset="utf-8"></script>')
