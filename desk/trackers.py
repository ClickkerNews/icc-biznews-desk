"""Tracker pages the robot keeps fresh (they replace old 2024 pages Google already shows as sitelinks).

  /p/news-press-releases.html      Latest official BFSI press releases (RBI, SEBI, Finance Ministry via PIB).
                                   Every run. Topped by the "Key rates and figures" table that the home-page
                                   Rate Board reads (desk/rateboard.py).
  /p/webinars.html                 Free BFSI and investor-education webinars (NISM, SEBI's institute). Daily.
  /p/bfsi-conferences-events.html  BFSI conferences and events in India (new year-free address). Weekly.
                                   Built from desk/bfsi_events.json: each flagship event is shown only when a
                                   date is confirmed on its official page. The old /p/business-conferences-2024.html
                                   is reverted to draft once the new page exists (the owner adds a 301 redirect).

Our own short wording, a link to the official source for every item, and a "Last updated" line. Never raises.
"""
import html as H
import json
import os
import re
from datetime import datetime, timedelta

import requests

from .util import log, load_json, save_json, now_ist

STATE = "state/trackers.json"
EVENTS_FILE = os.path.join(os.path.dirname(__file__), "bfsi_events.json")
NISM_PAGES = ["https://www.nism.ac.in/investor-education-webinars", "https://www.nism.ac.in/upcoming-webinar/"]
UA = {"User-Agent": "Mozilla/5.0 (compatible; ICCBizNewsDesk/1.0; +https://www.iccbiznews.com)"}

S_WRAP = "font-family:inherit;line-height:1.65"
S_NOTE = "font-size:13px;color:#64748b"
S_TABLE = "width:100%;border-collapse:collapse;font-size:15px;margin:10px 0 18px"
S_TH = "text-align:left;padding:8px;border-bottom:2px solid #0B1F3A;background:#f7f4ee"
S_TD = "padding:8px;border-bottom:1px solid #e2e8f0;vertical-align:top"


def _e(s):
    return H.escape(str(s or ""), quote=True)


def _page_ids(st):
    """Blogger ids of the tracker pages (looked up once, then remembered)."""
    from . import google
    ids = st.setdefault("ids", {})
    if all(k in ids for k in ("press", "webinars", "old_conf")) and "conf" in ids:
        return ids
    for p in google.live_pages_full():
        u = p.get("url") or ""
        if u.endswith("/p/news-press-releases.html"):
            ids["press"] = p["id"]
        elif u.endswith("/p/webinars.html"):
            ids["webinars"] = p["id"]
        elif u.endswith("/p/business-conferences-2024.html"):
            ids["old_conf"] = p["id"]
        elif "/p/bfsi-conferences" in u:
            ids["conf"] = p["id"]
            st["conf_url"] = u
    ids.setdefault("old_conf", "")
    return ids


def _patch_page(page_id, title, html):
    from . import google
    r = requests.patch(f"{google.BLOG}/pages/{page_id}", headers=google._h(), timeout=60,
                       json={"title": title, "content": html})
    r.raise_for_status()


def _footer(now, extra=""):
    return (f'<p style="{S_NOTE}">Last updated: {now:%d %B %Y, %I:%M %p} IST. {extra}'
            f'Listings link to the official source; please confirm details there. Spotted an error? Write to us '
            f'through our <a href="/p/contact-us.html">contact page</a>.</p>')


# ---------- 1. press releases ----------
def press_html(st, now, rates_table=""):
    from .topics import collect_items
    seen = {i["link"]: i for i in st.get("press", [])}
    for i in collect_items(max_age=72):
        if not i.get("official") or not i.get("link") or i["link"] in seen:
            continue
        if i["outlet"].startswith("PIB"):
            from .topics import relevance
            if relevance(i["title"]) <= 0:
                continue
        reg = next((r for r in ("RBI", "SEBI", "IRDAI", "NPCI", "IBBI") if i["outlet"].upper().startswith(r)),
                   "Finance Ministry (PIB)" if i["outlet"].startswith("PIB") else i["outlet"])
        day = i.get("released") or (now - timedelta(hours=i["age"])).strftime("%Y-%m-%d")
        seen[i["link"]] = {"link": i["link"], "title": re.sub(r"\s+", " ", i["title"]).strip(), "reg": reg,
                           "date": day}
    rows = sorted(seen.values(), key=lambda r: r["date"], reverse=True)[:80]
    st["press"] = rows
    if not rows:
        return None
    body = [f'<div style="{S_WRAP}"><p>The latest official announcements from India\'s financial regulators and the '
            'Finance Ministry, newest first: Reserve Bank of India press releases and notifications, SEBI orders '
            'and circulars, and Finance Ministry releases from the Press Information Bureau. ICC BizNews checks these '
            'sources several times a day. For what the day\'s actions mean, read our evening '
            '<a href="/search/label/Regulatory%20Radar">Regulatory Radar</a>.</p>', rates_table,
            f'<table style="{S_TABLE}"><tr><th style="{S_TH}">Date</th><th style="{S_TH}">Regulator</th>'
            f'<th style="{S_TH}">Release</th></tr>']
    for r in rows:
        d = datetime.strptime(r["date"], "%Y-%m-%d")
        body.append(f'<tr><td style="{S_TD};white-space:nowrap">{d:%d %b %Y}</td><td style="{S_TD}">{_e(r["reg"])}</td>'
                    f'<td style="{S_TD}"><a href="{_e(r["link"])}" rel="nofollow noopener" target="_blank">'
                    f'{_e(r["title"])}</a></td></tr>')
    body.append("</table>" + _footer(now) + "</div>")
    return "".join(body)


# ---------- 2. webinars (NISM) ----------
WEB_PROMPT = """Below is the text of an official NISM (National Institute of Securities Markets) web page, followed by
the links found on it. List ONLY the UPCOMING webinars (dated {today} or later) that the page shows.
For each: title (as on the page, translate a non-English title into English in brackets), date (YYYY-MM-DD),
time (as shown, or ""), language (only if the page or title makes it clear, else ""), link (the registration
link from the LINKS list for that webinar, or ""), audience ("investors" or "market professionals").
Never invent anything. Return ONLY JSON: {{"webinars": [{{"title": "", "date": "", "time": "", "language": "",
"link": "", "audience": ""}}]}}

PAGE TEXT
{text}

LINKS
{links}"""


def _nism(now):
    from . import writer
    out = []
    for url in NISM_PAGES:
        try:
            resp = requests.get(url, headers={**UA, "Accept": "text/html", "Accept-Language": "en-IN,en"}, timeout=40)
            raw = resp.content.decode("utf-8", "replace")
        except Exception as e:
            log(f"trackers: NISM page failed ({e})")
            continue
        text = re.sub(r"<script.*?</script>|<style.*?</style>|<nav.*?</nav>|<header.*?</header>|<footer.*?</footer>",
                      " ", raw, flags=re.S | re.I)
        links = sorted(set(re.findall(r'href="(https?://[^"]*(?:zoom\.us|register|webinar)[^"]*)"', raw, re.I)))[:60]
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", H.unescape(text))
        low = text.lower()
        i = -1
        for mark in ("upcoming investor education webinar", "upcoming webinar", "programme title", "upcoming"):
            i = low.find(mark)  # the upcoming list comes BEFORE the "Programme Title" table of past webinars
            if i >= 0:
                break
        text = text[max(0, i - 200): i + 12000] if i >= 0 else text[:12000]
        log(f"trackers: NISM {url.rsplit('/', 2)[-2] or url} HTTP {resp.status_code}, {len(raw)} bytes, "
            f"{len(links)} registration links")
        try:
            res = writer.ask_json(WEB_PROMPT.format(today=f"{now:%Y-%m-%d}", text=text, links="\n".join(links)),
                                  budget=60)
        except Exception as e:
            log(f"trackers: webinar extraction failed ({e})")
            continue
        for w in res.get("webinars", []):
            try:
                d = datetime.strptime(w.get("date", ""), "%Y-%m-%d")
            except ValueError:
                continue
            core = re.sub(r"\s*\(.*?\)\s*$", "", w.get("title", "")).strip()
            if d.date() < now.date() or not core or _norm(core)[:20] not in _norm(text):
                continue  # keep only what the page really shows
            if w.get("link") and w["link"] not in links:
                w["link"] = ""
            w["source"] = url
            out.append(w)
        log(f"trackers: {len(out)} upcoming webinars so far")
    uniq = {}
    for w in out:
        uniq.setdefault((w["date"], w["title"][:40].lower()), w)
    return sorted(uniq.values(), key=lambda w: w["date"])


def webinars_html(st, now):
    rows = _nism(now)
    if rows:
        st["webinars"] = rows
    else:
        rows = [w for w in st.get("webinars", []) if w.get("date", "") >= f"{now:%Y-%m-%d}"]
    body = [f'<div style="{S_WRAP}"><p>Free online sessions for investors and finance professionals in India. '
            'Most are run by the National Institute of Securities Markets (NISM), the education institute set up by '
            'SEBI. Sessions are usually free; register on the official link.</p>']
    if rows:
        body.append(f'<table style="{S_TABLE}"><tr><th style="{S_TH}">Date</th><th style="{S_TH}">Webinar</th>'
                    f'<th style="{S_TH}">Register</th></tr>')
        for w in rows[:30]:
            d = datetime.strptime(w["date"], "%Y-%m-%d")
            extra = " · ".join(x for x in [w.get("time"), w.get("language"),
                                           "for professionals" if w.get("audience") == "market professionals" else ""]
                               if x)
            link = w.get("link") or w.get("source")
            body.append(f'<tr><td style="{S_TD};white-space:nowrap">{d:%a, %d %b %Y}</td><td style="{S_TD}">'
                        f'<strong>{_e(w["title"])}</strong>{"<br><span style=" + chr(34) + S_NOTE + chr(34) + ">" + _e(extra) + "</span>" if extra else ""}'
                        f'</td><td style="{S_TD}"><a href="{_e(link)}" rel="nofollow noopener" target="_blank">'
                        f'{"Register" if w.get("link") else "Details"}</a></td></tr>')
        body.append("</table>")
    else:
        body.append("<p>No upcoming sessions are listed right now. New sessions are announced every week.</p>")
    body.append('<h2>Where else to learn</h2><ul>'
                '<li><a href="https://www.nism.ac.in/investor-education-webinars" rel="nofollow noopener" '
                'target="_blank">NISM investor education webinars</a>, with recordings of past sessions</li>'
                '<li><a href="https://investor.sebi.gov.in" rel="nofollow noopener" target="_blank">SEBI investor '
                'website</a></li>'
                '<li>Our <a href="/p/bfsi-glossary.html">BFSI Glossary</a> explains the terms used in these '
                'sessions</li></ul>')
    body.append(_footer(now, "Times are IST. ") + "</div>")
    return "".join(body)


# ---------- 3. conferences & events ----------
EVENT_PROMPT = """Below is the text of the official web page of "{name}" (organiser: {org}).
Today is {today}. Does the page state the dates of an edition taking place on or after today?
Return ONLY JSON: {{"found": true/false, "start": "YYYY-MM-DD", "end": "YYYY-MM-DD", "date_text": "<the exact
date words as written on the page>", "venue": "<city or venue, or empty>", "edition": "<e.g. FIBAC 2027, or
empty>"}}. If the page does not clearly state a future date, return {{"found": false}}. Never guess.

PAGE TEXT
{text}"""


DISCOVER_QUERIES = ["BFSI summit India", "banking conference India", "fintech summit India", "fintech conference Mumbai",
                    "insurance summit India", "NBFC summit", "capital markets conference India", "payments summit India"]

DISCOVER_PROMPT = """Below are recent news headlines (with outlet and date). Today is {today}.
Find announcements of UPCOMING industry conferences, summits, expos, festivals or award events in India for
banking, NBFC, fintech, payments, insurance or capital-markets professionals, open to many companies and taking
place after today. Use only what the headline/summary says.
NOT events: a single company's earnings/analyst/investor conference call, investor meet, AGM, EGM, board meeting,
results date, roadshow, IPO, webinar of one company, or a government/regulator meeting.
Return ONLY JSON: {{"events": [{{"name": "", "start": "YYYY-MM-DD", "end": "YYYY-MM-DD", "city": "",
"organiser": "", "index": <headline number>}}]}}. Skip anything without a clear date. Never guess.

HEADLINES
{items}"""


NOT_EVENT = re.compile(r"conference call|earnings call|analyst (meet|call)|investor (meet|call|day)|\bagm\b|\begm\b|"
                       r"board meeting|results? (date|call)|roadshow|\bipo\b|con-?call|concall", re.I)
IS_EVENT = re.compile(r"summit|conference|conclave|expo|fest|festival|forum|awards?|congress|convention|week|"
                      r"symposium|meet\b|leadership", re.I)


def _discover(cal, now):
    """New events reported in the news (Google News), not yet in our list. Shown as 'reported', not confirmed."""
    import urllib.parse
    from . import writer
    from .topics import _fetch_feed
    items = []
    for q in DISCOVER_QUERIES:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": q + " when:30d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
        try:
            for e in _fetch_feed(url).entries[:15]:
                items.append({"title": re.sub(r"\s+-\s+[^-]+$", "", e.get("title", "")),
                              "outlet": (e.get("source") or {}).get("title", ""), "link": e.get("link", ""),
                              "summary": re.sub(r"<[^>]+>", " ", e.get("summary", ""))[:200],
                              "date": e.get("published", "")[:16]})
        except Exception:
            continue
    seen, uniq = set(), []
    for i in items:
        k = _norm(i["title"])[:60]
        if k and k not in seen:
            seen.add(k)
            uniq.append(i)
    uniq = uniq[:80]
    if not uniq:
        return []
    txt = "\n".join(f"[{n}] {i['title']} ({i['outlet']}, {i['date']}) {i['summary']}" for n, i in enumerate(uniq))
    try:
        res = writer.ask_json(DISCOVER_PROMPT.format(today=f"{now:%Y-%m-%d}", items=txt), budget=60)
    except Exception:
        return []
    generic = {"india", "indian", "summit", "conference", "annual", "bfsi", "global", "banking", "bank", "fintech",
               "the", "and", "of", "expo", "meet", "leaders", "technology", "financial", "services", "capital",
               "markets", "market", "insurance", "awards", "edition", "event", "forum", "mumbai", "delhi"}

    def words(n):
        return {w for w in re.findall(r"[a-z]{3,}", (n or "").lower()) if w not in generic}
    known = [words(e["name"]) for e in cal]
    out = []
    for e in res.get("events", []):
        try:
            start = datetime.strptime(e["start"], "%Y-%m-%d").date()
            end = datetime.strptime(e.get("end") or e["start"], "%Y-%m-%d").date()
            src = uniq[int(e["index"])]
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        name = (e.get("name") or "").strip()
        if not name or end < now.date() or (start - now.date()).days > 400:
            continue
        if NOT_EVENT.search(name + " " + src["title"]) or not IS_EVENT.search(name):
            continue  # company calls and meetings are not conferences
        if any(k and (k & words(name)) for k in known) or _norm(name)[:10] not in _norm(src["title"] + src["summary"]):
            continue  # already listed, or the name is not really in the headline
        out.append({"name": name, "start": str(start), "end": str(end), "city": e.get("city", ""),
                    "organiser": e.get("organiser", ""), "news": src["link"], "outlet": src["outlet"]})
    dedup = {}
    for e in out:
        dedup.setdefault(_norm(e["name"])[:20], e)
    return sorted(dedup.values(), key=lambda e: e["start"])


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def events_html(st, now):
    from . import writer
    from .research import fetch_text
    cal = json.load(open(EVENTS_FILE, encoding="utf-8")).get("events", [])
    confirmed, tba = [], []
    for ev in cal:
        text = ""
        for url in [ev["url"]] + ev.get("more_urls", []):
            try:
                text = fetch_text(url) or re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", requests.get(
                    url, headers=UA, timeout=30).content.decode("utf-8", "replace")))
            except Exception:
                text = ""
            if len(text) > 200:
                break
        res = {}
        if len(text) > 200:
            try:
                res = writer.ask_json(EVENT_PROMPT.format(name=ev["name"], org=ev["organiser"],
                                                          today=f"{now:%Y-%m-%d}", text=text[:6000]), budget=40)
            except Exception:
                res = {}
        ok = False
        if res.get("found"):
            try:
                start = datetime.strptime(res["start"], "%Y-%m-%d").date()
                end = datetime.strptime(res.get("end") or res["start"], "%Y-%m-%d").date()
                # the date words must really be on the page, and the event must not be over
                ok = end >= now.date() and _norm(res.get("date_text"))[:6] in _norm(text)
            except (KeyError, ValueError):
                ok = False
        if ok:
            confirmed.append({**ev, "start": str(start), "end": str(end), "venue": res.get("venue", ""),
                              "edition": res.get("edition", "")})
        else:
            tba.append(ev)
    st["events"] = confirmed
    confirmed.sort(key=lambda e: e["start"])
    body = [f'<div style="{S_WRAP}"><p>The main conferences and summits for India\'s banking, NBFC, fintech, '
            'payments, insurance and capital-market professionals. Dates are shown only once the organiser has '
            'confirmed them on its official website; the others are listed below with the month they are usually '
            'held. We recheck every week.</p>']
    if confirmed:
        body.append(f'<h2>Upcoming, dates confirmed</h2><table style="{S_TABLE}"><tr><th style="{S_TH}">Dates</th>'
                    f'<th style="{S_TH}">Event</th><th style="{S_TH}">Where</th></tr>')
        for e in confirmed:
            s, en = datetime.strptime(e["start"], "%Y-%m-%d"), datetime.strptime(e["end"], "%Y-%m-%d")
            when = f"{s:%d %b %Y}" if s == en else (f"{s:%d}–{en:%d %b %Y}" if s.month == en.month
                                                     else f"{s:%d %b}–{en:%d %b %Y}")
            body.append(f'<tr><td style="{S_TD};white-space:nowrap">{when}</td><td style="{S_TD}">'
                        f'<a href="{_e(e["url"])}" rel="nofollow noopener" target="_blank"><strong>'
                        f'{_e(e.get("edition") or e["name"])}</strong></a><br><span style="{S_NOTE}">'
                        f'{_e(e["organiser"])} · {_e(e["about"])}</span></td><td style="{S_TD}">'
                        f'{_e(e.get("venue") or e.get("city", ""))}</td></tr>')
        body.append("</table>")
    if tba:
        body.append(f'<h2>Usually held, dates to be announced</h2><table style="{S_TABLE}"><tr>'
                    f'<th style="{S_TH}">Usually</th><th style="{S_TH}">Event</th><th style="{S_TH}">City</th></tr>')
        for e in sorted(tba, key=lambda e: e.get("month_no", 13)):
            body.append(f'<tr><td style="{S_TD}">{_e(e.get("usual", ""))}</td><td style="{S_TD}">'
                        f'<a href="{_e(e["url"])}" rel="nofollow noopener" target="_blank">{_e(e["name"])}</a>'
                        f'<br><span style="{S_NOTE}">{_e(e["organiser"])} · {_e(e["about"])}</span></td>'
                        f'<td style="{S_TD}">{_e(e.get("city", ""))}</td></tr>')
        body.append("</table>")
    try:
        found = _discover(cal, now)
    except Exception as e:
        log(f"trackers: event discovery failed ({e})")
        found = []
    new_names = [e["name"] for e in found if e["name"] not in st.get("reported_seen", [])]
    st["reported_seen"] = (st.get("reported_seen", []) + new_names)[-200:]
    st["reported"] = found
    if found:
        body.append(f'<h2>Recently announced, as reported in the news</h2><p style="{S_NOTE}">Dates as reported by '
                    f'the outlet named; please confirm with the organiser.</p><table style="{S_TABLE}"><tr>'
                    f'<th style="{S_TH}">Dates</th><th style="{S_TH}">Event</th><th style="{S_TH}">Where</th></tr>')
        for e in found[:15]:
            s_, en = datetime.strptime(e["start"], "%Y-%m-%d"), datetime.strptime(e["end"], "%Y-%m-%d")
            when = f"{s_:%d %b %Y}" if s_ == en else f"{s_:%d %b}–{en:%d %b %Y}"
            body.append(f'<tr><td style="{S_TD};white-space:nowrap">{when}</td><td style="{S_TD}"><strong>'
                        f'{_e(e["name"])}</strong><br><span style="{S_NOTE}">{_e(e["organiser"])} · reported by '
                        f'<a href="{_e(e["news"])}" rel="nofollow noopener" target="_blank">{_e(e["outlet"])}</a>'
                        f'</span></td><td style="{S_TD}">{_e(e["city"])}</td></tr>')
        body.append("</table>")
    if new_names:
        try:
            from . import social
            social.desk("ICC Desk: new BFSI events spotted in the news",
                        "These were found this week and are now listed as 'reported in the news' on the conferences "
                        "page. To list one as confirmed, add it with its official link to desk/bfsi_events.json:\n\n" +
                        "\n".join(f"- {e['name']} ({e['start']}, {e['city']}) - {e['outlet']}: {e['news']}"
                                  for e in found if e["name"] in new_names))
        except Exception:
            pass
    body.append('<p>Organising a BFSI event in India? Send the official link through our '
                '<a href="/p/contact-us.html">contact page</a> and we will consider it for this list.</p>')
    body.append(_footer(now) + "</div>")
    return "".join(body)


# ---------- run ----------
def refresh(draft_mode=False):
    """Called once per run (not urgent runs). Never raises."""
    if draft_mode:
        return
    from . import google
    now = now_ist()
    st = load_json(STATE, {})
    try:
        ids = _page_ids(st)
    except Exception as e:
        log(f"trackers: page lookup failed ({e})")
        return
    try:  # 1. press releases, every run, with the Rate Board figures table on top (desk/rateboard.py)
        from . import rateboard
        html = press_html(st, now, rateboard.refresh(now))
        if html and ids.get("press"):
            _patch_page(ids["press"], "Official BFSI Press Releases: RBI, SEBI, Finance Ministry", html)
            log("trackers: press releases page updated")
    except Exception as e:
        log(f"trackers: press releases failed ({e})")
    if st.get("webinars_at", "") < f"{now:%Y-%m-%d}" and ids.get("webinars"):  # 2. webinars, daily
        try:
            _patch_page(ids["webinars"], "Free BFSI and Investor Education Webinars", webinars_html(st, now))
            st["webinars_at"] = f"{now:%Y-%m-%d}"
            log("trackers: webinars page updated")
        except Exception as e:
            log(f"trackers: webinars failed ({e})")
    if st.get("events_at", "")[:10] < f"{now:%Y-%m-%d}":  # 3. conferences, daily (cheap: ~13 pages)
        try:
            html = events_html(st, now)
            title = f"BFSI Conferences and Events in India {now.year}-{str(now.year + 1)[2:]}"
            if not ids.get("conf"):
                p = google.publish_page(title, "bfsi conferences events", html)
                ids["conf"], st["conf_url"] = p["id"], p.get("url", "")
                log(f"trackers: created {st['conf_url']}")
            else:
                _patch_page(ids["conf"], title, html)
            st["events_at"] = now.isoformat()
            if ids.get("old_conf") and not st.get("old_conf_reverted"):
                r = requests.post(f"{google.BLOG}/pages/{ids['old_conf']}/revert", headers=google._h(), timeout=30)
                if r.status_code < 300:
                    st["old_conf_reverted"] = now.isoformat()
                    from . import social
                    social.desk("ICC Desk: please add one redirect in Blogger",
                                "The new conferences page is live: " + st.get("conf_url", "") +
                                "\n\nThe old page /p/business-conferences-2024.html is now a draft. In Blogger go to "
                                "Settings > Errors and redirects > Custom redirects > Add:\nFrom: "
                                "/p/business-conferences-2024.html\nTo: " +
                                re.sub(r"^https?://[^/]+", "", st.get("conf_url", "")) +
                                "\nPermanent: ON\nThen Save, and request indexing of the new page in Search Console.")
            log("trackers: conferences page updated")
        except Exception as e:
            log(f"trackers: conferences failed ({e})")
    save_json(STATE, st)
