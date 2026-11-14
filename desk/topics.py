"""Find the BFSI stories with the most momentum right now."""
import math
import re
import time
import urllib.parse
from datetime import datetime, timezone

import feedparser
import requests

from . import config, signals
from .util import log, tokens, jaccard

STOP = set("""a an the of to in on for and or with by at from as is are was were be been its it this that
after over amid into up down new says said say will may could india indian s rs crore lakh per cent percent
how why what when who top latest today news report reports amp""".split())


def _fetch_feed(url):
    try:
        r = requests.get(url, headers=config.HTTP_HEADERS, timeout=20)
        r.raise_for_status()
        return feedparser.parse(r.content)
    except Exception as e:  # one bad feed must never stop the run
        log(f"feed failed: {url} ({e})")
        return feedparser.parse(b"")


def _age_hours(entry):
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return 12.0
    return max(0.0, (time.time() - time.mktime(t)) / 3600)


def _key_tokens(title):
    return {t for t in tokens(title) if t not in STOP and len(t) > 2}


def relevance(text):
    low = text.lower()
    if any(n in low for n in config.NEGATIVE_TERMS):
        return 0.0
    score = 0.0
    for term, w in config.BFSI_TERMS.items():
        if re.search(r"\b" + re.escape(term) + r"\b", low):
            score += w
    return score


def collect_items():
    items = []
    for outlet, url in config.NEWS_FEEDS.items():
        for e in _fetch_feed(url).entries[:40]:
            items.append({"outlet": outlet, "title": e.get("title", ""), "link": e.get("link", ""),
                          "summary": re.sub("<[^>]+>", " ", e.get("summary", ""))[:600],
                          "age": _age_hours(e), "official": False})
    for outlet, url in config.OFFICIAL_FEEDS.items():
        for e in _fetch_feed(url).entries[:25]:
            items.append({"outlet": outlet, "title": e.get("title", ""), "link": e.get("link", ""),
                          "summary": re.sub("<[^>]+>", " ", e.get("summary", ""))[:600],
                          "age": _age_hours(e), "official": True})
    # Google News: only used to count how many outlets carry a topic (its links are redirects).
    for q in config.GOOGLE_NEWS_QUERIES:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": q + " when:1d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
        for e in _fetch_feed(url).entries[:30]:
            src = (e.get("source") or {}).get("title", "Google News")
            items.append({"outlet": "GN:" + src, "title": re.sub(r"\s+-\s+[^-]+$", "", e.get("title", "")),
                          "link": "", "summary": "", "age": _age_hours(e), "official": False, "gn": True})
    log(f"collected {len(items)} feed items")
    return [i for i in items if i["title"] and i["age"] <= 36]


SECTION_RULES = [
    ("insurance", ["insurance", "insurer", "irdai", " premium", " lic ", "policyholder", "health cover"]),
    ("mutual funds", ["mutual fund", " sip ", " amc", " nav ", "fund house", " sif "]),
    ("NBFC", ["nbfc", "microfinance", "gold loan", "housing finance", "non-banking"]),
    ("fintech", ["upi", "fintech", "payment", "wallet", "npci", "paytm", "phonepe", "digital lending"]),
    ("Indian stock market", ["sensex", "nifty", "ipo", "shares", "stock", "listing", "sebi"]),
    ("Indian economy", ["gdp", "inflation", "cpi", "fiscal", "rupee", "exports", "economy"]),
    ("RBI", ["rbi", "reserve bank", "repo", "monetary policy", "mpc"]),
]


def section_of(text):
    low = " " + text.lower() + " "
    for sec, words in SECTION_RULES:
        if any(w in low for w in words):
            return sec
    return "banking"


def cluster(items, threshold=0.34):
    clusters = []
    for it in items:
        kt = _key_tokens(it["title"])
        if len(kt) < 3:
            continue
        best, best_sim = None, 0.0
        for c in clusters:
            sim = jaccard(kt, c["tokens"])
            if sim > best_sim:
                best, best_sim = c, sim
        if best and best_sim >= threshold:
            best["items"].append(it)
            best["tokens"] |= kt
        else:
            clusters.append({"tokens": set(kt), "items": [it]})
    return clusters


def score_clusters(clusters, sig, covered_titles, recent_sections=()):
    out = []
    for c in clusters:
        its = c["items"]
        text = " ".join(i["title"] + " " + i["summary"] for i in its)
        rel = relevance(text)
        if rel < 3:
            continue
        outlets = {i["outlet"] for i in its}
        real_sources = [i for i in its if i.get("link") and not i.get("gn")]
        if not real_sources:
            continue
        freshest = min(i["age"] for i in its)
        official = any(i["official"] for i in its)
        demand, hits = signals.demand_score(text, sig)
        trend_hit = any(h.startswith("trend:") for h in hits)
        momentum = math.log2(1 + len(outlets)) * (1 + min(len(its), 12) / 12)
        fresh = math.exp(-freshest / 10)
        score = momentum * (1 + fresh) * (1 + min(rel, 12) / 6)
        score *= 1.4 if official else 1.0
        score *= 1 + 0.6 * demand          # search demand is the strongest signal
        head = max(real_sources, key=lambda i: (i["official"], -i["age"]))
        section = section_of(head["title"] + " " + text[:600])
        if section in recent_sections:
            score *= 0.55                   # keep the homepage sections mixed
        dup = max((jaccard(_key_tokens(head["title"]), _key_tokens(t)) for t in covered_titles), default=0)
        if dup >= 0.45:
            log(f"skip (already covered): {head['title']}")
            continue
        out.append({"headline": head["title"], "score": round(score, 2), "outlets": sorted(outlets),
                    "official": official, "trend": trend_hit, "items": its, "relevance": rel,
                    "freshest_hours": round(freshest, 1), "demand": round(demand, 2), "signals": hits,
                    "section": section})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def find_topics(covered_titles, google_api, recent_sections=()):
    items = collect_items()
    sig = signals.collect(google_api)
    ranked = score_clusters(cluster(items), sig, covered_titles, recent_sections)
    for r in ranked[:8]:
        log(f"  {r['score']:6.2f} | {r['section']} | {len(r['outlets'])} outlets | demand={r['demand']} "
            f"{r['signals'][:2]} | {r['headline']}")
    return ranked
