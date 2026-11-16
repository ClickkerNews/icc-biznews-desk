"""Search-demand signals: what Indian readers are searching for right now (all free, no keys)."""
import json
import re
import urllib.parse

import feedparser
import requests

from . import config
from .util import log

SEEDS = ["rbi", "repo rate", "upi", "sebi", "home loan", "fd rates", "nbfc", "mutual fund", "sip",
         "insurance", "irdai", "credit card", "gold loan", "bank", "ipo", "paytm", "lic", "income tax"]
REDDIT = ["IndiaInvestments", "IndianStockMarket", "personalfinanceindia"]


def _get(url, **kw):
    return requests.get(url, headers=config.HTTP_HEADERS, timeout=20, **kw)


def trends_business():
    """Google Trends 'Trending now' for India, Business & Finance only (category 3), with a general fallback."""
    terms = []
    for url in [config.TRENDS_RSS + "&category=3", config.TRENDS_RSS]:
        try:
            feed = feedparser.parse(_get(url).content)
            for e in feed.entries:
                t = e.get("title", "").lower().strip()
                news = e.get("ht_news_item_title", "") or ""
                traffic = e.get("ht_approx_traffic", "")
                terms.append({"term": t, "news": news.lower(), "traffic": traffic})
            if terms:
                break
        except Exception as e:
            log(f"trends failed: {e}")
    log(f"trends: {[t['term'] for t in terms[:12]]}")
    return terms


def autocomplete():
    """Google autocomplete suggestions for BFSI seed words: fresh suggestions = rising searches."""
    out = []
    for s in SEEDS:
        try:
            r = _get("https://suggestqueries.google.com/complete/search",
                     params={"client": "firefox", "hl": "en-IN", "gl": "in", "q": s + " "})
            out += [x.lower() for x in json.loads(r.text)[1]]
        except Exception:
            pass
    log(f"autocomplete suggestions: {len(out)}")
    return out


def reddit_hot():
    out = []
    for sub in REDDIT:
        try:
            r = _get(f"https://www.reddit.com/r/{sub}/hot.json", params={"limit": 25})
            for c in r.json().get("data", {}).get("children", []):
                d = c.get("data", {})
                out.append({"title": d.get("title", "").lower(), "score": d.get("score", 0) + 2 * d.get("num_comments", 0)})
        except Exception as e:
            log(f"reddit {sub} failed: {e}")
    log(f"reddit posts: {len(out)}")
    return out


def own_queries(google):
    """What people already search for when they find iccbiznews.com (last 28 days)."""
    try:
        rows = google.search_analytics(28, ["query"], 250)
        return [r["keys"][0].lower() for r in rows if r.get("impressions", 0) >= 1]
    except Exception as e:
        log(f"search console queries failed: {e}")
        return []


def collect(google):
    # Google Trends (India) is mostly cricket and regional news, and Reddit blocks GitHub; both are skipped.
    return {"trends": [], "autocomplete": autocomplete(), "reddit": [], "queries": own_queries(google)}


GENERIC = {"bank", "banks", "india", "indian", "rate", "rates", "loan", "loans", "news", "today", "2026", "2025",
           "money", "share", "shares", "price", "list", "latest", "reserve", "check", "online", "apply"}


def demand_score(text, sig):
    """0..~4: how much search demand this topic text shows across the signals."""
    low = text.lower()
    words = {w for w in re.findall(r"[a-z0-9]{4,}", low)} - GENERIC
    score, hits = 0.0, []
    for t in sig.get("trends", []):
        term = t["term"]
        if term and (term in low or (len(term.split()) == 1 and term in words)):
            score += 1.5
            hits.append("trend:" + term)
    ac = [s for s in sig.get("autocomplete", []) if len((set(s.split()) - GENERIC) & words) >= 2]
    if ac:
        score += min(2.0, 0.5 * len(ac))
        hits.append("search:" + ac[0])
    rd = [p for p in sig.get("reddit", []) if len(set(re.findall(r"[a-z0-9]{4,}", p["title"])) & words) >= 2]
    if rd:
        score += min(1.0, 0.3 * len(rd))
        hits.append("reddit")
    q = [s for s in sig.get("queries", []) if len((set(s.split()) - GENERIC) & words) >= 2]
    if q:
        score += min(1.5, 0.5 * len(q))
        hits.append("our-searchers:" + q[0])
    return score, hits
