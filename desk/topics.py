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


# Buy/sell calls and "best stocks" lists: close to investment advice (SEBI regulates research and advice), and
# risky for AdSense. The robot never writes them.
STOCK_TIPS = re.compile(r"\b(stocks?|shares?|picks?) to (buy|sell|watch|bet on|add|accumulate)\b|\bbest (\d+ )?"
                        r"(stocks?|shares?|penny stocks?|small.?caps?|mid.?caps?)\b|\btop \d+ (stocks?|shares?|picks?)\b|"
                        r"\bstock (picks?|ideas|recommendations?)\b|\bmultibagger|\bbuy or sell\b|\btarget price\b|"
                        r"\b(stocks?|shares?) under (rs\.?|₹)?\s?\d+|\bbuy,? sell,? hold\b|\btrading (ideas|calls)\b|"
                        r"\b(technical|stock) picks?\b|\bbrokerages? (recommend|bullish on|suggest)", re.I)


def relevance(text):
    low = text.lower()
    if any(n in low for n in config.NEGATIVE_TERMS):
        return 0.0
    score = 0.0
    for term, w in config.BFSI_TERMS.items():
        if re.search(r"\b" + re.escape(term) + r"\b", low):
            score += w
    return score


LEVEL1 = re.compile(
    r"repo rate|policy rate|monetary policy (statement|resolution|decision)|resolution of the monetary policy|"
    r"\bmpc\b.*(hike|cut|raise|keep|hold|retain|decision)|cash reserve ratio|\bcrr\b|statutory liquidity ratio|"
    r"monetary penalty|penalt(y|ies) on|imposes? (a )?penalty|cancel(s|led|lation)? .*(licen[cs]e|registration)|"
    r"certificate of registration|section 35a|all.inclusive directions|amalgamation|merger of|"
    r"(appoint(s|ed|ment)|new) (rbi )?(deputy )?governor|deposit insurance|moratorium|upi (limit|transaction limit)|"
    r"know your customer.*(directions|amendment)|\bkyc\b.*directions|interest rate on (deposits|savings)|"
    r"gst (rate|council)|union budget", re.I)


# Daily market moves (Sensex/Nifty points, opening/closing bell, rupee ticks, "stocks to watch"): every big site
# has them within minutes, they expire the same day, and Google indexed almost none of ours. Not written since 17 Dec 2026.
MARKET_DAY = re.compile(r"\b(sensex|nifty)\b.*\b(points?|pts|rises?|rose|falls?|fell|gains?|slips?|jumps?|climbs?|drops?|ends?|"
                        r"closes?|opens?|soars?|crash\w*|tumbles?|rall(y|ies)|higher|lower|flat|extends?)\b|"
                        r"\b(closing|opening) bell\b|\bmarket (wrap|highlights|live|close|today|update)\b|"
                        r"\bstocks? (to watch|in focus|making (big |biggest )?moves)\b|"
                        r"\brupee (opens|closes|ends|rises|falls|gains|slips|settles)\b|\bstock market (today|live|highlights)\b|"
                        # daily gold / silver / crude / rupee price moves (19 Dec 2026); "gold loan" stories are kept
                        r"^\W*(spot |mcx |comex )?(gold|silver|crude( oil)?|brent|oil prices?|rupee)\b(?! loans?)( prices?| rates?| futures)?"
                        r"\b.*\b(falls?|fell|rises?|rose|gains?|slips?|slides?|jumps?|drops?|climbs?|tumbles?|surges?|eases?|"
                        r"steadies|hovers?|edges?|plunges?|weekly (fall|gain|loss|decline|rise)|per ounce|an ounce|record high|"
                        r"\d+ paise)\b", re.I)


MARKET_STORY = re.compile(r"\b(sensex|nifty|stocks?|shares?|ipos?|equit(y|ies)|market (close|wrap|highlights)|"
                          r"closing bell|opening bell|rupee (ends|closes|opens))\b", re.I)


def level_of(title, official=False):
    """1 = cover now (big decision), 2 = official item worth a story, 3 = ordinary news.
    A market story that mentions a decision ("Sensex rises as RBI hikes repo rate") is not the decision itself."""
    if LEVEL1.search(title or "") and (official or not MARKET_STORY.search(title or "")):
        return 1
    return 2 if official else 3


MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"


def official_pages():
    """RBI's own press-release and notification lists (they update before RBI's RSS feeds do)."""
    pages = {"RBI press releases": ("https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx",
                                    r"BS_PressReleaseDisplay\.aspx\?prid=\d+"),
             "RBI notifications": ("https://www.rbi.org.in/Scripts/NotificationUser.aspx",
                                   r"NotificationUser\.aspx\?Id=\d+")}
    out = []
    now = datetime.now(timezone.utc)
    for outlet, (url, link_re) in pages.items():
        try:
            r = requests.get(url, headers=config.HTTP_HEADERS, timeout=25)
            r.raise_for_status()
            html = r.text
        except Exception as e:
            log(f"official page failed: {url} ({e})")
            continue
        current = None
        pat = re.compile(rf"({MONTHS}) (\d{{1,2}}), (\d{{4}})|href=[\"']?([^\"'\s>]*?{link_re}[^\"'\s>]*)[\"']?[^>]*>(.*?)</a>",
                         re.S)
        for m in pat.finditer(html):
            if m.group(1):
                try:
                    current = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%b %d %Y")
                except ValueError:
                    pass
                continue
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(5))).strip()
            if not title or len(title) < 15 or current is None:
                continue
            link = m.group(4).replace("&amp;", "&")
            if not link.startswith("http"):
                link = "https://www.rbi.org.in/Scripts/" + link.split("/")[-1]
            # age in hours from 10:00 IST on the release day (RBI dates have no time)
            released = current.replace(hour=4, minute=30, tzinfo=timezone.utc)
            age = max(0.5, (now - released).total_seconds() / 3600)
            out.append({"outlet": outlet, "title": title, "link": link, "summary": "", "age": age, "official": True,
                        "page": True, "released": current.strftime("%Y-%m-%d")})
            if len(out) > 80:
                break
    log(f"official pages: {len(out)} items")
    return out


_ITEMS = None


def collect_items(max_age=36):
    """All feed items, fetched once per run (topic finding, events and the Regulatory Radar share them)."""
    global _ITEMS
    if _ITEMS is None:
        _ITEMS = _collect_items()
    return [i for i in _ITEMS if i["age"] <= max_age]


def _collect_items():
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
    items += official_pages()
    # Google News: only used to count how many outlets carry a topic (its links are redirects).
    for q in config.GOOGLE_NEWS_QUERIES:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": q + " when:1d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
        for e in _fetch_feed(url).entries[:30]:
            src = (e.get("source") or {}).get("title", "Google News")
            items.append({"outlet": "GN:" + src, "title": re.sub(r"\s+-\s+[^-]+$", "", e.get("title", "")),
                          "link": "", "summary": "", "age": _age_hours(e), "official": False, "gn": True})
    log(f"collected {len(items)} feed items")
    return [i for i in items if i["title"] and i["age"] <= 72]


SECTION_RULES = [
    ("insurance", ["insurance", "insurer", "irdai", " premium", " lic ", "policyholder", "health cover"]),
    ("mutual funds", ["mutual fund", " sip ", " amc", " nav ", "fund house", " sif "]),
    ("NBFC", ["nbfc", "microfinance", "gold loan", "housing finance", "non-banking"]),
    ("fintech", ["upi", "fintech", "payment", "wallet", "npci", "paytm", "phonepe", "digital lending"]),
    ("Indian stock market", ["sensex", "nifty", "ipo", "shares", "stock", "listing", "sebi"]),
    ("RBI", ["repo rate", "monetary policy", " mpc ", "reserve bank", "rbi governor", " crr "]),
    ("Indian economy", ["gdp", "inflation", "cpi", "fiscal", "rupee", "exports", "economy"]),
    ("RBI", ["rbi", "repo"]),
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


REGULATORS = {"rbi", "sebi", "irdai", "npci", "pfrda", "ibbi", "mpc"}
FACT = re.compile(r"\d+(?:\.\d+)?\s?(?:%|bps|basis points|per cent|crore|lakh)", re.I)


def _facts(text):
    out = set()
    for f in FACT.findall(text):
        f = f.lower().replace("per cent", "%").replace("basis points", "bps").replace(" ", "")
        out.add(f)
    return out


def merge_same_event(clusters):
    """Differently worded headlines about one event (same regulator, same key figures) count as one story."""
    merged = []
    for c in clusters:
        text = " ".join(i["title"] for i in c["items"])
        regs = REGULATORS & set(tokens(text))
        facts = _facts(text)
        target = None
        for m in merged:
            if regs and facts and (regs & m["regs"]) and len(facts & m["facts"]) >= 1 and \
                    len((c["tokens"] & m["tokens"]) - STOP) >= 2:
                target = m
                break
        if target:
            target["items"] += c["items"]
            target["tokens"] |= c["tokens"]
            target["facts"] |= facts
            target["regs"] |= regs
        else:
            merged.append({**c, "regs": set(regs), "facts": set(facts)})
    return merged


def score_clusters(clusters, sig, covered_titles, recent_sections=()):
    out = []
    for c in clusters:
        its = c["items"]
        text = " ".join(i["title"] + " " + i["summary"] for i in its)
        rel = relevance(text)
        low = text.lower()
        if any(i["official"] for i in its) and not any(n in low for n in config.NEGATIVE_TERMS):
            rel = max(rel, 3.0)  # a regulator's own release is BFSI news by definition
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
        head = max(real_sources, key=lambda i: (i["official"], -i["age"]))
        level = min(level_of(i["title"], i["official"]) for i in its)
        # importance: big decisions first, then official items, then ordinary news
        score *= {1: 3.0, 2: 1.5}.get(level, 1.0)
        # gap: an official item few outlets have covered is our chance to be first; a crowded story is not
        news_outlets = {o for o in outlets if not o.startswith("RBI") and o not in config.OFFICIAL_FEEDS}
        if official and len(news_outlets) <= 2:
            score *= 1.5
        elif len(news_outlets) >= 7:
            score *= 0.7
        score *= 1 + 0.6 * demand          # search demand
        section = section_of(head["title"] + " " + text[:600])
        if section in recent_sections and level != 1:
            score *= 0.55                   # keep the homepage sections mixed (never for big decisions)
        from .gates import is_preview
        dup = max((jaccard(_key_tokens(head["title"]), _key_tokens(t)) for t in covered_titles
                   if is_preview(t) == is_preview(head["title"])), default=0)
        if dup >= 0.45:
            log(f"skip (already covered): {head['title']}")
            continue
        if MARKET_DAY.search(head["title"]) and level != 1:
            log(f"skip (daily market move, not written any more): {head['title']}")
            continue
        if STOCK_TIPS.search(head["title"]):
            log(f"skip (stock tips are not news, close to investment advice): {head['title']}")
            continue
        out.append({"headline": head["title"], "score": round(score, 2), "outlets": sorted(outlets),
                    "official": official, "trend": trend_hit, "items": its, "relevance": rel,
                    "freshest_hours": round(freshest, 1), "demand": round(demand, 2), "signals": hits,
                    "section": section, "level": level, "crowded": len(news_outlets) >= 7})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


EDITOR_PROMPT = """You are the news editor of ICC BizNews, an Indian banking and finance site read by bankers,
NBFC, fintech and insurance professionals, investors and ordinary borrowers and depositors.
Which ONE of these candidate stories matters most to our readers right now? Prefer decisions by regulators
(RBI, SEBI, IRDAI, NPCI) and anything that changes what people pay, earn or must do. Avoid stories that are
only market noise.
{lines}
Return ONLY JSON: {{"pick": <number>, "why": "one short line"}}"""


def editor_pick(ranked):
    """The AI editor's choice among the top candidates gets a boost (x1.5)."""
    top = ranked[:10]
    if len(top) < 2:
        return ranked
    try:
        from . import writer
        lines = "\n".join(f"{n + 1}. {t['headline']} ({len(t['outlets'])} outlets"
                          f"{', official' if t['official'] else ''})" for n, t in enumerate(top))
        out = writer.ask_json(EDITOR_PROMPT.format(lines=lines), budget=40)
        n = int(out.get("pick", 0)) - 1
        if 0 <= n < len(top):
            top[n]["score"] = round(top[n]["score"] * 1.5, 2)
            top[n]["editor_pick"] = out.get("why", "")
            log(f"editor pick: {top[n]['headline']} ({out.get('why', '')})")
            ranked.sort(key=lambda x: x["score"], reverse=True)
    except Exception as e:
        log(f"editor pick skipped: {e}")
    return ranked


def topic_from_url(url, title="", trigger="cover"):
    """A topic built from one link (official watcher or 'cover this'), used instead of topic finding."""
    from urllib.parse import urlparse
    host = urlparse(url).netloc.lower()
    official = any(d in host for d in ("rbi.org.in", "sebi.gov.in", "irdai.gov.in", "npci.org.in", "pib.gov.in",
                                       "pfrda.org.in", "ibbi.gov.in", "finmin.nic.in"))
    if not title:
        try:
            r = requests.get(url, headers=config.HTTP_HEADERS, timeout=25)
            m = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
            title = re.sub(r"\s+", " ", m.group(1)).strip() if m else url
        except Exception:
            title = url
    outlet = {"rbi.org.in": "RBI", "sebi.gov.in": "SEBI", "irdai.gov.in": "IRDAI", "npci.org.in": "NPCI",
              "pib.gov.in": "PIB"}.get(next((d for d in ("rbi.org.in", "sebi.gov.in", "irdai.gov.in", "npci.org.in",
                                                         "pib.gov.in") if d in host), ""), host.replace("www.", ""))
    items = [{"outlet": outlet, "title": title, "link": url, "summary": "", "age": 0.5, "official": official}]
    level = 1 if trigger == "watch" else level_of(title, official)
    return {"headline": title, "score": 99.0, "outlets": [outlet], "official": official, "trend": False,
            "items": items, "relevance": relevance(title), "freshest_hours": 0.5, "demand": 0, "signals": [],
            "section": section_of(title), "level": level, "crowded": False, "source_url": url, "trigger": trigger}


def find_topics(covered_titles, google_api, recent_sections=()):
    items = collect_items()
    sig = signals.collect(google_api)
    ranked = score_clusters(merge_same_event(cluster(items)), sig, covered_titles, recent_sections)
    ranked = editor_pick(ranked)
    for r in ranked[:8]:
        log(f"  {r['score']:6.2f} | {r['section']} | {len(r['outlets'])} outlets | demand={r['demand']} "
            f"{r['signals'][:2]} | {r['headline']}")
    return ranked
