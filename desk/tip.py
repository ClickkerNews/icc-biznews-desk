"""Tip line (23 Dec 2026): a link the owner shares (X, LinkedIn, YouTube, a news site, a regulator's page) becomes a
story. Started by .github/workflows/tip.yml, from the Telegram bot (Cloudflare Worker) or the Chrome right-click.

Rules for a finance site:
  - the social post is only the TIP: the story is written from proper sources (the regulator, the company, news
    reports found in the robot's own feeds) and the post is quoted with credit, never copied;
  - published only when confirmed: one official source, or two independent non-social sources. Otherwise the story
    is saved as a DRAFT and the owner is told why (check it in Blogger, then press Publish);
  - (23 Dec 2026, after the Bengaluru SIP post) an OPINION post (someone's view, advice or complaint, no new event or
    data) is not written unless a news report or official source carries it, or the owner adds the word 'opinion';
    a story that rests ONLY on a social post can never go live from the preview: it stays a draft; thin sources make
    a short story (never padded);
  - (23 Dec 2026, after the NSE 2027 holidays draft) reports are found with AI search words, and NSE circulars and
    BSE notices count as official sources (their PDFs are read), so the story is written from the official document;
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
    return re.sub(r"\b(embed|draft|opinion)\b", "", note(), flags=re.I).strip(" ,.;:-")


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


ASSESS = """You check a tip for ICC BizNews, an Indian business and finance news site. Below is a post or page
someone shared. Return ONLY JSON:
{{"kind": "news", "claim": "", "keywords": [], "body": ""}}
kind: "news" if it reports an event, decision, announcement, result, rule, schedule or new data (even with a comment
added); "opinion" if it mainly gives someone's view, advice, complaint, prediction or joke with no new event or data;
"other" if it is not about money, business or finance.
claim: one plain line with the fact the post reports (empty for an opinion).
keywords: 6-10 short search words or phrases a NEWS REPORT or OFFICIAL NOTICE about it would use, with synonyms
(e.g. "trading holidays", "holiday calendar", "NSE", "BSE", "stock market"). No hashtags, no handles.
body: who would officially announce it: RBI, SEBI, NSE, BSE, IRDAI, NPCI, PFRDA, Government, company or none.

POST
{text}
"""

PICK = """A tip says: "{claim}"
Which of these headlines report the SAME news (the same event, decision, schedule or figures), not just the same
subject? Return ONLY JSON: {{"same": [numbers]}} (an empty list if none).

{lines}
"""

EXCHANGE_FEEDS = {"NSE circulars": "https://nsearchives.nseindia.com/content/RSS/Circulars.xml",
                  "BSE notices": "https://www.bseindia.com/data/xml/notices.xml"}


def assess(text):
    """The AI's reading of the tip: kind (news/opinion/other), the claim, search words, the announcing body.
    {} when the AI is unavailable (the old word matching is used then)."""
    try:
        from .writer import ask_json
        out = ask_json(ASSESS.format(text=text[:2500]), budget=60, room=3000)
        kw = [str(k).strip() for k in (out.get("keywords") or []) if str(k).strip()][:10]
        res = {"kind": str(out.get("kind") or "").lower().strip(), "claim": str(out.get("claim") or "").strip()[:250],
               "keywords": kw, "body": str(out.get("body") or "").strip()}
        log(f"tip: assessed as {res['kind']}: {res['claim'][:120]} | {kw}")
        return res
    except Exception as e:
        log(f"tip: assessment skipped ({e})")
        return {}


def exchange_items():
    """NSE circulars and BSE notices (official), last 3 days. They are not in the desk's own feeds: most are
    routine listings, but a tip about an exchange decision is confirmed by them."""
    from .topics import _age_hours, _fetch_feed
    out = []
    for outlet, url in EXCHANGE_FEEDS.items():
        for e in _fetch_feed(url).entries[:60]:
            title = re.sub(r"\s+", " ", e.get("title", "")).strip()
            if title and e.get("link"):
                out.append({"outlet": outlet, "title": title, "link": e["link"].strip(), "summary": "",
                            "age": _age_hours(e), "official": True})
    return [i for i in out if i["age"] <= 72]


def _pick(claim, cands):
    """The AI keeps only the candidates that report the same news. None when the AI is unavailable."""
    try:
        from .writer import ask_json
        lines = "\n".join(f"{n}. {c['outlet']}: {c['title']}" for n, c in enumerate(cands, 1))
        out = ask_json(PICK.format(claim=claim[:300], lines=lines), budget=60, room=2000)
        same = {int(x) for x in (out.get("same") or []) if str(x).strip().isdigit()}
        return [c for n, c in enumerate(cands, 1) if n in same]
    except Exception as e:
        log(f"tip: report check skipped ({e})")
        return None


def corroboration(text, skip_url, limit=4, info=None):
    """News and official items about the same thing: the robot's own feeds (last 3 days) plus NSE circulars and
    BSE notices. With the AI's search words, likely matches are found widely and the AI keeps the real ones;
    without them, only close word matches count (the old rule)."""
    info = info or {}
    words = " ".join([text] + list(info.get("keywords") or []))
    key = _key_tokens(words)
    if len(key) < 3:
        return []
    pool = [it for it in collect_items(max_age=72) if not it.get("gn") and it.get("link") and it["link"] != skip_url]
    try:
        pool += exchange_items()
    except Exception as e:
        log(f"tip: exchange feeds skipped ({e})")
    base, scored = _key_tokens(text), []
    for it in pool:
        tt = _key_tokens(it["title"] + " " + (it.get("summary") or "")[:200])
        shared = key & tt
        strict = len(base & tt) >= 3 and len(base & tt) >= 0.4 * len(_key_tokens(it["title"]) or {1})
        if strict or (info.get("keywords") and len(shared) >= 2):
            scored.append((len(shared) + (2 if it["official"] else 0) + (5 if strict else 0), strict, it))
    scored.sort(key=lambda x: -x[0])
    chosen = None
    if info.get("claim") and scored:
        chosen = _pick(info["claim"], [it for _, _, it in scored[:15]])
    if chosen is None:
        chosen = [it for _, strict, it in scored if strict]
    out, outlets = [], set()
    for it in chosen:
        if it["outlet"] in outlets:
            continue
        outlets.add(it["outlet"])
        out.append(it)
        if len(out) >= limit:
            break
    log(f"tip: {len(out)} matching reports: {[i['outlet'] + ': ' + i['title'][:60] for i in out]}")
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
        if not title and url.lower().split("?")[0].endswith(".pdf"):  # a circular: its subject line is the title
            txt = fetch_text(url)
            m = re.search(r"\bSub(?:ject)?\s*[:\-]\s*(.{10,160})", txt)
            title = re.sub(r"\s+", " ", (m.group(1) if m else txt[:160])).strip()
        names = {"rbi.org.in": "RBI", "sebi.gov.in": "SEBI", "nseindia": "NSE", "bseindia": "BSE", "irdai.gov.in": "IRDAI"}
        items.append({"outlet": next((v for k, v in names.items() if k in host), host),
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
    info = assess(" ".join(x for x in (lead, the_note) if x)) if lead else {}
    found = corroboration(about, url, info=info)
    items += found
    headline = (info.get("claim") if info.get("kind") == "news" and info.get("claim") else lead or the_note)[:220]
    if the_note and lead:
        headline += f" (editor's angle: {the_note})"
    official = official_site or any(s["official"] for s in preset) or any(i["official"] for i in items)
    if info.get("kind") == "opinion" and not found and not official_site and not wants("opinion"):
        return {"opinion": True, "claim": lead[:200]}
    return {"headline": headline, "score": 99.0, "outlets": sorted({i["outlet"] for i in items} | {s["outlet"] for s in preset}),
            "official": official, "trend": False, "items": items, "preset_sources": preset,
            "relevance": relevance(about), "freshest_hours": 0.5, "demand": 0, "signals": [],
            "section": section_of(about), "level": level_of(lead or the_note, official), "crowded": False,
            "source_url": url, "trigger": "tip", "unread": not lead}


def social_only(sources):
    """Nothing but a social media post backs the story (no official source, no news report)."""
    return not any(s.get("official") or (s.get("url") and not is_social(s["url"])) for s in sources)


def thin(sources):
    """Little to write from (a post and maybe a short notice): the story must be short, never padded."""
    return sum(len(s.get("text", "")) for s in sources if not is_social(s.get("url"))) < 2500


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


# ---------- preview on Telegram, then publish by itself (23 Dec 2026) ----------
WAIT_MIN = int(os.getenv("TIP_WAIT_MIN") or "5")        # a confirmed story goes live after this many minutes
ASK_MIN = int(os.getenv("TIP_ASK_MIN") or "30")         # an unconfirmed one waits this long for a tap, then stays a draft
WORKER = os.getenv("TIP_WORKER_URL", "https://icc-tip.iccbiznews.workers.dev").rstrip("/")


def _tg(method, payload):
    token = os.getenv("TIP_BOT_TOKEN", "").strip()
    if not token:
        return {}
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=40)
        j = r.json()
        if not j.get("ok"):
            log(f"telegram {method} failed: {str(j)[:200]}")
        return j
    except Exception as e:
        log(f"telegram {method} failed: {e}")
        return {}


def _chat():
    return os.getenv("TIP_CHAT", "").strip() or os.getenv("TIP_CHAT_ID", "").strip()


def _key():
    import hashlib
    return hashlib.sha256(("icc-tip:" + os.getenv("TIP_BOT_TOKEN", "").strip()).encode()).hexdigest()[:48]


def decisions(post_id):
    """Taps the owner made on the preview's buttons (kept by the Cloudflare relay)."""
    try:
        r = requests.get(f"{WORKER}/decision", params={"post": post_id}, headers={"X-Key": _key()}, timeout=20)
        return r.json() if r.ok else []
    except Exception:
        return []


def preview(post_id, title, synopsis, options, chosen, confirmed_by, member, words, auto, reasons, edit_url, status=None):
    """Cover choices as an album, then the story card with buttons."""
    chat = _chat()
    if not chat:
        return
    if len(options) > 1:
        _tg("sendMediaGroup", {"chat_id": chat, "media": [
            {"type": "photo", "media": o["hosted_url"],
             "caption": f"Cover {i}" + (" (your photo)" if o.get("own") else " (AI picture)" if o.get("ai") else " (chart)" if o.get("chart") else
                                        " (real photo)" if o["kind"] == "unsplash" else "")}
            for i, o in enumerate(options[:10], 1)]})
    elif options:
        _tg("sendPhoto", {"chat_id": chat, "photo": options[0]["hosted_url"], "caption": "Cover"})
    status = H.escape(status) if status else (f"✅ Confirmed by: {H.escape(', '.join(confirmed_by))}" if confirmed_by else
                                              "⚠️ Not confirmed: no official source or second report found yet")
    when = (f"⏱ Goes live by itself in {WAIT_MIN} minutes. Tap a cover to change it, ✋ Hold to stop it."
            if auto else f"⏸ Waiting for you ({'; '.join(reasons)}). Tap ✅ Publish now to put it live "
                         f"(I wait {ASK_MIN} minutes, then keep it as a draft).")
    text = (f"📰 <b>{H.escape(title)}</b>\n\n{H.escape(synopsis)}\n\n{status}\n"
            f"✍️ {H.escape(member)} · about {words} words · cover {chosen}\n\n{when}\n"
            f"<a href=\"{edit_url}\">Open the draft in Blogger</a>")
    kb = [[{"text": f"🖼 {i}", "callback_data": f"{post_id}:img{i}"} for i in range(1, len(options) + 1)]] \
        if len(options) > 1 else []
    kb.append([{"text": "✅ Publish now", "callback_data": f"{post_id}:pub"},
               {"text": "✋ Hold", "callback_data": f"{post_id}:hold"}])
    _tg("sendMessage", {"chat_id": chat, "text": text, "parse_mode": "HTML",
                        "link_preview_options": {"is_disabled": True}, "reply_markup": {"inline_keyboard": kb}})


def review(post_id, auto, options, on_cover):
    """Wait for the owner's taps. Returns 'publish' or 'hold'. on_cover(i) switches to cover i (1-based)."""
    import time
    deadline = time.time() + 60 * (WAIT_MIN if auto else ASK_MIN)
    while time.time() < deadline:
        time.sleep(15)
        for act in decisions(post_id):
            if act == "pub":
                return "publish"
            if act == "hold":
                return "hold"
            m = re.match(r"img(\d+)$", str(act))
            if m and 1 <= int(m.group(1)) <= len(options):
                on_cover(int(m.group(1)))
                reply(f"🖼 Cover {m.group(1)} chosen.")
    return "publish" if auto else "hold"
