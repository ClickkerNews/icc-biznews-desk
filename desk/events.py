"""Phase B event calendar: known dates (RBI policy, CPI, GDP, Budget, US Fed, market holidays).

For each event in desk/events.json the robot writes, inside the normal publishing slots:
  - a preview the day before (what is expected; never as if decided),
  - a "what it means for you" explainer after the outcome (default the next day),
and a story 2 days before every stock market holiday. On the day of an event, news about it is
ranked higher so the outcome story is picked up quickly (RBI decisions also come via the watcher).
Every stage is written once: the robot checks its history before writing.
"""
import json
import os
import re
from datetime import date, timedelta

from .util import log, now_ist

CAL_FILE = os.path.join(os.path.dirname(__file__), "events.json")
SECTION = {"rbi_policy": "RBI", "cpi": "Indian economy", "gdp": "Indian economy", "budget": "Indian economy",
           "fomc": "Indian economy", "holiday": "Indian stock market"}


def _cal():
    try:
        with open(CAL_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log(f"event calendar unreadable: {e}")
        return {"events": [], "holiday_lists": []}


def _d(s):
    return date.fromisoformat(s)


def words(d):
    """'Friday, 25 December 2026'"""
    return f"{d:%A}, {d.day} {d:%B %Y}"


def _done(history, eid, stage):
    return any((h.get("event") or {}).get("id") == eid and (h.get("event") or {}).get("stage") == stage
               and h.get("status") == "live" for h in history)


# ---------- news items for an event ----------
def _items(regex, max_age=48):
    from .topics import collect_items
    rx = re.compile(regex, re.I)
    out = [dict(i) for i in collect_items(max_age=max_age)
           if not i.get("gn") and i.get("link") and rx.search(i["title"] + " " + i.get("summary", ""))]
    out.sort(key=lambda i: i["age"])
    return out[:8]


def _base_topic(ev, stage, headline, items):
    official = [i for i in items if i.get("official")]
    big = ev.get("kind") in ("rbi_policy", "budget")  # these may take a Top Story place (score >= 6)
    return {"headline": headline, "score": 7.0 if big else 5.0, "outlets": sorted({i["outlet"] for i in items}),
            "official": bool(official), "trend": False, "items": items, "relevance": 5.0,
            "freshest_hours": min([i["age"] for i in items] or [24]), "demand": 0, "signals": [],
            "section": SECTION.get(ev.get("kind"), "Indian economy"), "level": 2, "crowded": False,
            "source_url": official[0]["link"] if official else None, "trigger": "event",
            "event": {"id": ev["id"], "stage": stage, "kind": ev.get("kind")}}


def _official_items(urls, outlet="Official"):
    host_outlet = {"rbi.org.in": "RBI", "mospi.gov.in": "MoSPI", "federalreserve.gov": "US Federal Reserve",
                   "indiabudget.gov.in": "Union Budget", "nseindia.com": "NSE", "pib.gov.in": "PIB"}
    out = []
    for u in urls or []:
        o = next((v for k, v in host_outlet.items() if k in u), outlet)
        out.append({"outlet": o, "title": o + " release", "link": u, "summary": "", "age": 24, "official": True})
    return out


def preview_topic(ev):
    d = _d(ev["date"])
    items = _items(ev["match"]) + _official_items(ev.get("background_urls"))
    if not [i for i in items if not i.get("official")]:
        log(f"event {ev['id']}: no news about it yet, preview skipped this run")
        return None
    headline = (f"PREVIEW: {ev['name']} is due on {words(d)}. Write a preview for readers: what economists, "
                f"lenders and markets expect according to the SOURCES, the background (the last decision or "
                f"figure, with its date) and what to watch. It has NOT happened yet: the headline, description "
                f"and synopsis must say 'expected', 'likely' or 'ahead of'. Never state an outcome. The headline starts "
                f"with the event and its date (e.g. 'Fed rate decision on 10 December: ...', 'RBI policy on "
                f"5 February: ...'), not with a side figure. Say the date ({words(d)}); never 'this week' or "
                f"'tomorrow'.")
    if ev.get("kind") == "fomc":
        headline += (" Write it for Indian readers: what the US decision could mean for the rupee, foreign "
                     "investor flows, Indian markets and the RBI, only as far as the SOURCES say.")
    return _base_topic(ev, "preview", headline, items)


def impact_topic(ev, history):
    d = _d(ev["date"])
    rx = re.compile(ev["match"], re.I)
    since = (d - timedelta(days=1)).isoformat()
    urls = []
    for h in history:  # sources of our own outcome story, when we have one
        if h.get("status") == "live" and h.get("time", "")[:10] >= since and rx.search(h.get("title", "")):
            urls += [u for u in (h.get("source_urls") or []) if u]
    items = _official_items(urls[:4]) + _items(ev["match"], max_age=36)
    if len(items) < 2:
        log(f"event {ev['id']}: not enough sources for the impact story yet")
        return None
    headline = (f"WHAT IT MEANS FOR YOU: {ev['name']}, announced {words(d)}. Write an explainer, not a news "
                f"recap: the outcome in one line, then what it means for home-loan and other borrowers, savers "
                f"and fixed deposits, investors and lenders, with the key numbers from the SOURCES and a worked "
                f"example where the SOURCES give the figures. The headline leads with the reader impact.")
    if ev.get("kind") == "fomc":
        headline += (" This is for Indian readers: the rupee, foreign investor flows, Indian markets and what "
                     "it could mean for the RBI, only as far as the SOURCES say.")
    return _base_topic(ev, "impact", headline, items)


# ---------- market holidays ----------
def _holidays():
    out = {}
    for lst in _cal().get("holiday_lists", []):
        for day, name in lst.get("holidays", []):
            out[_d(day)] = (name, lst)
    return out


def next_trading_day(d, hol):
    n = d + timedelta(days=1)
    while n.weekday() >= 5 or n in hol:
        n += timedelta(days=1)
    return n


def holiday_topic(day, hol):
    name, lst = hol[day]
    nxt = next_trading_day(day, hol)
    year_list = [(d, n) for d, (n, l) in sorted(hol.items()) if d.year == day.year]
    left = [(d, n) for d, n in year_list if d > day]
    facts = [f"Source: {lst['source']}.",
             f"{words(day)} is a trading holiday on the {lst['exchange']} on account of {name}. "
             f"There is no trading on the {lst['exchange']} that day.",
             f"The next trading day after the holiday is {words(nxt)}.",
             f"The {lst['exchange']} trading holidays for {day.year} on weekdays are: " +
             "; ".join(f"{words(d)} ({n})" for d, n in year_list) + ".",
             (f"Trading holidays still left in {day.year} after this one: " +
              "; ".join(f"{words(d)} ({n})" for d, n in left) + ".") if left else
             f"This is the last trading holiday of {day.year} in the {lst['exchange']} list."]
    src = {"outlet": lst["exchange"], "title": f"{lst['exchange']} trading holidays {day.year}",
           "url": lst["source_url"], "official": True, "text": "\n".join(facts)}
    headline = (f"STOCK MARKET HOLIDAY: the {lst['exchange']} is closed on {words(day)} for {name}. Write a short, "
                f"useful story for investors and traders: the holiday, the next trading day, and the remaining "
                f"trading holidays of the year as a list. Use ONLY the facts in the SOURCE; do not mention other "
                f"exchanges, segments, settlement or timings unless the SOURCE states them.")
    ev = {"id": f"holiday-{day.isoformat()}", "kind": "holiday"}
    t = _base_topic(ev, "holiday", headline, [])
    t.update({"official": True, "source_url": lst["source_url"], "outlets": [lst["exchange"]],
              "preset_sources": [src]})
    return t


# ---------- what is due in this run ----------
def _on_site(posts, ev, stage, now):
    """Belt and braces for _done(): a live post about this event at this stage already exists on the site.
    Added 9 Dec 2026: when the history file was not saved (workflow bug), the Fed preview was published 6 times."""
    if not posts:
        return False
    from .gates import is_preview
    rx = re.compile(ev["match"], re.I)
    since = (now - timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M")
    for p in posts:
        t = p.get("title") or ""
        if (p.get("published") or "")[:16] < since or not rx.search(t):
            continue
        if stage == "preview" and is_preview(t):
            return True
        if stage == "impact" and not is_preview(t) and re.search(r"\b(means?|impact|for your|for indian|what it)\b", t, re.I):
            return True
    return False


def stage_of(title, published):
    """The event stage a live post belongs to, judged from its headline and date (used to rebuild missing history)."""
    from .gates import is_preview
    day = (published or "")[:10]
    for ev in _cal().get("events", []):
        if not ev.get("confirmed", True) or not re.search(ev.get("match", "$^"), title or "", re.I):
            continue
        d = _d(ev["date"])
        series = ev.get("series", [])
        if "preview" in series and day == (d - timedelta(days=1)).isoformat() and is_preview(title):
            return {"id": ev["id"], "stage": "preview", "kind": ev.get("kind")}
        off = int(ev.get("impact_offset", 1))
        if "impact" in series and day == (d + timedelta(days=off)).isoformat() and not is_preview(title) \
                and re.search(r"\b(means?|impact|for your|for indian|what it)\b", title or "", re.I):
            return {"id": ev["id"], "stage": "impact", "kind": ev.get("kind")}
    return None


def due(history, now=None, force_next_preview=False, posts=None):
    """Event topics to write in this run (they go before the day's trending topics). posts: the live posts
    (google.recent_posts), used as a second check that a stage has not already been published."""
    now = now or now_ist()
    today = now.date()
    if now.hour < 6 and not force_next_preview:
        return []
    out = []
    events = [e for e in _cal().get("events", []) if e.get("confirmed", True)]
    if force_next_preview:  # manual test: the next upcoming preview, whatever its date
        up = sorted((e for e in events if _d(e["date"]) > today and "preview" in e.get("series", [])),
                    key=lambda e: e["date"])
        t = preview_topic(up[0]) if up else None
        return [t] if t else []
    for ev in events:
        d = _d(ev["date"])
        series = ev.get("series", [])
        if "preview" in series and today == d - timedelta(days=1) and not _done(history, ev["id"], "preview") \
                and not _on_site(posts, ev, "preview", now):
            t = preview_topic(ev)
            if t:
                out.append(t)
        off = int(ev.get("impact_offset", 1))
        if "impact" in series and today == d + timedelta(days=off) and not _done(history, ev["id"], "impact") \
                and not _on_site(posts, ev, "impact", now):
            if off == 0 and now.hour < 7:
                continue
            t = impact_topic(ev, history)
            if t:
                out.append(t)
    hol = _holidays()
    for day in hol:
        if today == day - timedelta(days=2) and not _done(history, f"holiday-{day.isoformat()}", "holiday"):
            out.append(holiday_topic(day, hol))
    for t in out:
        log(f"event due: {t['event']['id']} ({t['event']['stage']})")
    return out


def boost(ranked, now=None):
    """On an event's day, news about it ranks higher so the outcome story is written quickly."""
    today = (now or now_ist()).date()
    for ev in _cal().get("events", []):
        if not ev.get("confirmed", True) or _d(ev["date"]) != today:
            continue
        rx = re.compile(ev["match"], re.I)
        for t in ranked:
            if rx.search(t["headline"]):
                t["score"] = round(t["score"] * 2, 2)
                log(f"event day ({ev['id']}): boosted '{t['headline'][:70]}'")
    ranked.sort(key=lambda t: -t["score"])
    return ranked


def upcoming(days=7, now=None):
    """For reports: events in the next N days."""
    today = (now or now_ist()).date()
    out = [(e["date"], e["name"], e.get("confirmed", True)) for e in _cal().get("events", [])
           if 0 <= (_d(e["date"]) - today).days <= days]
    out += [(d.isoformat(), f"Market holiday: {n}", True) for d, (n, _) in _holidays().items()
            if 0 <= (d - today).days <= days]
    return sorted(out)
