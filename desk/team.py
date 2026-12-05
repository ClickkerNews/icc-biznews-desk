"""The ICC BizNews desk: who reviews which section, their author pages and the Our Team page.

Each new robot story carries "Reviewed by <name>, <title>" chosen by its section. The robot creates the
author pages and the Our Team page once, refreshes their "Recently reviewed" lists weekly, and adds two
lines to the editorial policy page (AI illustrations, link to the team). Edit TEAM below to reshuffle.
"""
import html as H
from datetime import timedelta

from . import google
from .util import log, load_json, save_json, now_ist

STATE = "state/team_pages.json"
EDITOR = "ashok-kumar"

TEAM = [
    {"slug": "ashok-kumar", "name": "Ashok Kumar", "title": "Editor & RBI Editor",
     "beat": "Reserve Bank of India and monetary policy; final say on all coverage and corrections",
     "sections": ["RBI"],
     "bio": "Ashok Kumar is the Editor of ICC BizNews. He oversees all coverage and reviews stories on the "
            "Reserve Bank of India and monetary policy."},
    {"slug": "masood-shaikh", "name": "Masood Shaikh", "title": "Banking Editor",
     "beat": "Banks: results, deposits, lending and customer rules", "sections": ["banking"],
     "bio": "Masood Shaikh reviews banking coverage for ICC BizNews, including bank results, deposits, lending "
            "and customer rules."},
    {"slug": "rakesh-yelve", "name": "Rakesh Yelve", "title": "Markets Editor",
     "beat": "Stock market, mutual funds and SEBI", "sections": ["Indian stock market", "mutual funds"],
     "bio": "Rakesh Yelve reviews stock market, mutual fund and SEBI coverage for ICC BizNews."},
    {"slug": "zak-khan", "name": "Zak Khan", "title": "Fintech & Payments Editor",
     "beat": "Fintech and digital payments: UPI, cards and payment rules", "sections": ["fintech"],
     "bio": "Zak Khan reviews fintech and digital payments coverage for ICC BizNews, including UPI, cards and "
            "payment rules."},
    {"slug": "mammen-philip", "name": "Mammen Philip", "title": "Insurance Editor",
     "beat": "Insurance and IRDAI", "sections": ["insurance", "IRDAI"],
     "bio": "Mammen Philip reviews insurance and IRDAI coverage for ICC BizNews."},
    {"slug": "dayanand-paithane", "name": "Dayanand Paithane", "title": "Lending, Economy & Regulation Editor",
     "beat": "NBFCs, lending, the economy and regulatory compliance",
     "sections": ["NBFC", "Indian economy", "Regulatory Compliance"],
     "bio": "Dayanand Paithane reviews NBFC, lending, economy and regulatory compliance coverage for "
            "ICC BizNews."},
]
BY_SLUG = {m["slug"]: m for m in TEAM}
# Former reviewers (Manoj Kumar, Zia Shaikh until 5 Dec 2026): their author pages stay up with the stories they
# reviewed, and the footers of those stories are left unchanged. They are no longer assigned new stories.

POLICY_MARK = "icc-team-and-ai-images"
POLICY_HTML = (f'<div id="{POLICY_MARK}"><h2>Images and our team</h2>'
               "<p>Some cover images are AI-generated illustrations created for ICC BizNews. They are labelled as "
               "such and do not show real people, places or documents.</p>"
               '<p>Since December 2026, every new story is reviewed by a section editor. <a href="{team_url}">Meet the team that reviews '
               "our coverage</a>.</p></div>")

S_CARD = ("margin:0 0 1.2em;padding:16px 18px;border:1px solid #e5e0d5;border-left:4px solid #b08a3e;"
          "border-radius:0 6px 6px 0;background:#fbfaf7")


def reviewer_for(section, labels=()):
    keys = [section] + list(labels or [])
    for k in keys:
        for m in TEAM:
            if k in m["sections"]:
                return m
    return BY_SLUG[EDITOR]


def _state():
    return load_json(STATE, {"pages": {}, "policy_done": False, "refreshed": ""})


def page_url(slug):
    return _state().get("pages", {}).get(slug, {}).get("url")


def _recent(history, name, n=8):
    rows = [h for h in history if h.get("kind", "story") == "story" and h.get("status") == "live"
            and h.get("reviewer") == name and h.get("url")]
    rows.sort(key=lambda h: h.get("time", ""), reverse=True)
    return rows[:n]


def _author_html(m, history, team_url):
    rec = _recent(history, m["name"])
    items = "".join(f'<li style="margin:.3em 0"><a href="{h["url"]}">{H.escape(h["title"])}</a></li>' for h in rec)
    recent = (f"<h2>Recently reviewed</h2><ul>{items}</ul>" if items else
              "<h2>Recently reviewed</h2><p>Stories reviewed by " + H.escape(m["name"].split()[0]) +
              " will be listed here.</p>")
    team = f' <a href="{team_url}">Meet the rest of the team</a>.' if team_url else ""
    return (f'<div style="{S_CARD}"><p style="margin:0;font-size:1.25em;font-weight:700">{H.escape(m["name"])}</p>'
            f'<p style="margin:.2em 0 .6em;color:#b08a3e;font-weight:600">{H.escape(m["title"])}, ICC BizNews</p>'
            f'<p style="margin:0">{H.escape(m["bio"])}</p></div>'
            f"<p><strong>Reviews:</strong> {H.escape(m['beat'])}.</p>"
            f"<p>Stories on ICC BizNews are drafted by the ICC BizNews Desk from official sources and news "
            f"reports; since December 2026 each new story is reviewed by the section editor. Read our "
            f'<a href="/p/editorial-policy.html">editorial policy</a> or '
            f'<a href="/p/corrections-policy.html">report a correction</a>.{team}</p>{recent}')


def _team_html(pages):
    cards = []
    for m in TEAM:
        url = pages.get(m["slug"], {}).get("url", "")
        name = f'<a href="{url}">{H.escape(m["name"])}</a>' if url else H.escape(m["name"])
        cards.append(f'<div style="{S_CARD}"><p style="margin:0;font-size:1.15em;font-weight:700">{name}</p>'
                     f'<p style="margin:.2em 0 .5em;color:#b08a3e;font-weight:600">{H.escape(m["title"])}</p>'
                     f'<p style="margin:0">{H.escape(m["bio"])}</p></div>')
    return ("<p>ICC BizNews covers Indian banking, NBFCs, fintech, insurance, markets and the economy. News is "
            "drafted by the ICC BizNews Desk from official sources and news reports. Since December 2026, every new "
            "story is reviewed by the section editor below. Read our <a href=\"/p/editorial-policy.html\">editorial policy</a>.</p>"
            + "".join(cards))


def _https(u):
    return (u or "").replace("http://", "https://")


def ensure(history, refresh=False, max_create=2):
    """Create missing pages; refresh their lists when asked (weekly). Never raises."""
    st = _state()
    pages = st.setdefault("pages", {})
    created = False
    made = 0
    try:
        live = None
        for m in TEAM + [{"slug": "our-team", "name": "Our Team"}]:
            if m["slug"] in pages:
                continue
            if made >= max_create:  # Blogger caps page creation: the rest come in the next runs
                break
            if live is None:
                live = google.live_pages_full()
            found = next((p for p in live if p.get("title", "").strip().lower() == m["name"].lower()), None)
            if found:
                pages[m["slug"]] = {"id": found["id"], "url": _https(found["url"])}
                continue
            html = "<p>Page being set up.</p>"
            p = google.publish_page(m["name"], m["name"].lower(), html, draft=False)
            pages[m["slug"]] = {"id": p["id"], "url": _https(p.get("url"))}
            created = True
            made += 1
            log(f"team: created page {m['name']} -> {p.get('url')}")
            save_json(STATE, st)
        team_url = pages.get("our-team", {}).get("url", "")
        stale = st.get("refreshed", "") < (now_ist() - timedelta(days=7)).isoformat()
        if created or refresh or stale:
            google.update_page(pages["our-team"]["id"], _team_html(pages))
            for m in TEAM:
                google.update_page(pages[m["slug"]]["id"], _author_html(m, history, team_url))
            st["refreshed"] = now_ist().isoformat()
            log("team: author pages refreshed")
        if not st.get("policy_done") and team_url:
            pol = next((p for p in google.live_pages_full() if "editorial-policy" in (p.get("url") or "")), None)
            if pol and POLICY_MARK not in (pol.get("content") or ""):
                google.update_page(pol["id"], (pol.get("content") or "") + "\n" + POLICY_HTML.format(team_url=team_url))
                log("team: editorial policy updated")
            st["policy_done"] = bool(pol)
    except Exception as e:
        log(f"team pages step failed: {e}")
    save_json(STATE, st)
    return pages


def byline(member):
    """HTML for 'Reviewed by <name>, <title>' (name links to the author page when it exists)."""
    url = page_url(member["slug"])
    name = f'<a href="{url}">{H.escape(member["name"])}</a>' if url else H.escape(member["name"])
    return f"Reviewed by {name}, {H.escape(member['title'])}"
