"""RBI Rate Board data (the navy strip above the home-page top stories).

The robot keeps five figures up to date in state/rateboard.json and shows them as a small "Key rates and
figures" table at the top of /p/news-press-releases.html. The Rate Board gadget on the home page reads that
table, so nobody has to edit the gadget by hand.

  Repo, SDF, MSF  read with fixed rules from the RBI's own Monetary Policy Statement (no AI). Checks:
                  all three found, 2 <= repo <= 12, SDF < repo < MSF, each gap at most 1 point.
  CPI inflation   on and after each CPI date in desk/events.json (from 16:00 IST): the figure for the month
                  the calendar expects, read by AI from up to 6 sources, each answer checked against the
                  source's own words. Accepted when an official source says it, or 2+ different outlets agree.
                  Range -3 to 15.
  GDP growth      the same way on each GDP date. Range -10 to 20.
  Next MPC        the next RBI policy date in desk/events.json.

Every change is emailed to the desk with its source. The dates themselves are typed into desk/events.json by
an editor (they come from the RBI's MPC schedule and MoSPI's release calendar): 21 days before the last listed
RBI, CPI or GDP date passes, the desk gets one email asking for the next dates. If a figure cannot be confirmed by the evening after its
release, the desk gets one email asking for a manual update. Called from trackers.refresh(). Never raises.
"""
import html as H
import re
from datetime import datetime, timedelta

from .util import log, load_json, save_json, now_ist

STATE = "state/rateboard.json"
MPC_TITLE = re.compile(r"monetary policy statement|resolution of the monetary policy committee", re.I)
RATE_RULES = {
    "repo": r"policy repo rate\b.{0,160}?\b(?:to|at)\s+(\d{1,2}\.\d{1,2})\s*per\s*cent",
    "sdf": r"standing deposit facility \(SDF\) rate.{0,80}?\bat\s+(\d{1,2}\.\d{1,2})\s*per\s*cent",
    "msf": r"marginal standing facility \(MSF\) rate.{0,80}?\bat\s+(\d{1,2}\.\d{1,2})\s*per\s*cent",
}
RANGE = {"cpi": (-3.0, 15.0), "gdp": (-10.0, 20.0)}
MONTHS = ("January February March April May June July August September October November December").split()


def _e(s):
    return H.escape(str(s or ""), quote=True)


def _short(d):
    """'2026-12-04' -> '4 Dec'"""
    try:
        x = datetime.strptime(d[:10], "%Y-%m-%d")
        return f"{x.day} {x:%b}"
    except Exception:
        return ""


def _long(d):
    try:
        x = datetime.strptime(d[:10], "%Y-%m-%d")
        return f"{x.day} {x:%b %Y}"
    except Exception:
        return ""


def _alert(subject, body):
    from . import social
    social.desk("ICC Desk Rate Board: " + subject, body)


# ---------- RBI policy rates ----------
def read_rbi_rates(text):
    """{'repo': 6.0, 'sdf': 5.75, 'msf': 6.25} from an RBI Monetary Policy Statement, or None."""
    t = re.sub(r"\s+", " ", text or "")
    out = {}
    for k, rule in RATE_RULES.items():
        m = re.search(rule, t, re.I)
        if not m:
            return None
        out[k] = float(m.group(1))
    r, s, f = out["repo"], out["sdf"], out["msf"]
    if not (2 <= r <= 12 and s < r < f and r - s <= 1 and f - r <= 1):
        return None
    return out


def update_rbi(st, items):
    from .research import fetch_text
    done = st.setdefault("done_links", [])
    for i in items:
        link = (i.get("link") or "").strip()
        if not i.get("official") or not i.get("outlet", "").upper().startswith("RBI") or not link:
            continue
        if not MPC_TITLE.search(i.get("title", "")) or link.lower() in done:
            continue
        rates = read_rbi_rates(fetch_text(link))
        done.append(link.lower())
        if not rates:
            _alert("could not read the RBI policy rates",
                   f"The robot found the RBI policy statement but could not read the repo, SDF and MSF rates from "
                   f"it, so the Rate Board still shows the old figures. Please check and update by hand.\n\n"
                   f"Release: {i.get('title')}\n{link}")
            continue
        day = i.get("released") or f"{now_ist():%Y-%m-%d}"
        old = (st.get("repo") or {}).get("value")
        new = rates["repo"]
        move = "unchanged" if old is None or abs(float(old) - new) < 0.001 else ("up" if new > float(old) else "down")
        note = {"up": f"hiked {_short(day)}", "down": f"cut {_short(day)}", "unchanged": f"held {_short(day)}"}[move]
        for k in ("repo", "sdf", "msf"):
            st[k] = {"value": f"{rates[k]:.2f}", "as_of": day, "source": link, "outlet": "RBI"}
        st["repo"]["note"], st["repo"]["move"] = note, move
        st["policy_date"] = day
        log(f"rateboard: RBI rates repo {rates['repo']:.2f}, SDF {rates['sdf']:.2f}, MSF {rates['msf']:.2f}")
        _alert(f"RBI rates updated (repo {rates['repo']:.2f}%)",
               f"Repo rate {rates['repo']:.2f}% ({note}), SDF {rates['sdf']:.2f}%, MSF {rates['msf']:.2f}%.\n"
               f"Previous repo rate: {old or 'not recorded'}%.\n\nSource: {link}\n\nThe home-page Rate Board shows "
               f"the new figures from now on. If anything is wrong, tell the desk Claude.")
    del done[:-60]


# ---------- CPI and GDP ----------
PROMPT = """You are checking one official Indian economic figure released on {day}.
Figure wanted: {what}
For EACH numbered source below, report the figure that source gives, or null if it does not give it.
Return ONLY JSON: {{"answers": [{{"source": 0, "value": 6.1, "period": "November 2026", "quote": "exact words
copied from the source that contain the number"}}]}}
Rules: copy the quote exactly from the source (at most 30 words). "value" is the plain number in per cent, no
sign word (use a minus sign for a negative figure). "period" is the month (CPI) or the period (GDP, e.g. "Q2 FY27"
or "FY27 advance estimate"). Never guess: if a source does not state the figure, give null for it.

SOURCES
{sources}"""

WHAT = {
    "cpi": "India's all-India year-on-year retail inflation based on the Consumer Price Index (CPI, combined) "
           "for {month}, released by MoSPI. Not food inflation, not core, not WPI.",
    "gdp": "India's headline real GDP growth rate released by MoSPI on {day}: for an advance-estimate release, "
           "the full-year real GDP growth estimate; for a quarterly release, that quarter's year-on-year real GDP "
           "growth. Not GVA, not nominal GDP.",
}


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("’", "'")).strip().lower()


def _num_in(value, quote):
    for v in {f"{value:g}", f"{value:.1f}", f"{value:.2f}"}:
        if re.search(r"(?<![\d.])" + re.escape(v) + r"(?![\d])", quote):
            return True
    return False


def _expected_month(ev):
    m = re.search(r"for (" + "|".join(MONTHS) + r") (\d{4})", ev.get("name", ""))
    return f"{m.group(1)} {m.group(2)}" if m else ""


def check_figure(kind, answers, sources, month=""):
    """Pick the figure the sources agree on. Returns (value, period, source) or None."""
    lo, hi = RANGE[kind]
    good = {}
    for a in answers or []:
        try:
            s = sources[int(a.get("source"))]
            v = float(a.get("value"))
        except Exception:
            continue
        q = a.get("quote") or ""
        if not (lo <= v <= hi) or not _norm(q) or _norm(q) not in _norm(s["text"]) or not _num_in(v, q):
            continue
        period = re.sub(r"[^\w .,-]", "", str(a.get("period") or ""))[:24].strip()
        if kind == "cpi" and month and month.split()[0].lower() not in (period + " " + q).lower():
            continue
        key = round(v, 1)
        g = good.setdefault(key, {"outlets": set(), "official": None, "period": period, "src": s})
        g["outlets"].add(s["outlet"])
        if s.get("official"):
            g["official"] = s
            g["src"] = s
    sure = [(k, g) for k, g in good.items() if g["official"] or len(g["outlets"]) >= 2]
    if len(sure) != 1:  # nothing confirmed, or two different confirmed figures: do not guess
        return None
    k, g = sure[0]
    return k, (month if kind == "cpi" and month else g["period"]), g["src"]


def _sources_for(ev, items):
    from .research import fetch_text
    rx = re.compile(ev["match"], re.I)
    cands = [i for i in items if i.get("link") and not i.get("gn") and rx.search(i["title"] + " " + i.get("summary", ""))]
    cands.sort(key=lambda i: (not i["official"], i["age"]))
    out, seen = [], set()
    for i in cands:
        if len(out) >= 6 or i["link"] in seen or i["outlet"] in {s["outlet"] for s in out if not s["official"]}:
            continue
        seen.add(i["link"])
        text = fetch_text(i["link"])
        if len(text) >= 300:
            out.append({"outlet": i["outlet"], "title": i["title"], "url": i["link"], "official": i["official"],
                        "text": text[:6000]})
    return out


def update_release(st, ev, items, now):
    from .writer import ask_json
    kind = ev["kind"]
    sources = _sources_for(ev, items)
    if len(sources) < 1:
        log(f"rateboard: {ev['id']}: no readable sources yet")
        return False
    month = _expected_month(ev) if kind == "cpi" else ""
    what = WHAT[kind].format(month=month or "the latest month", day=_long(ev["date"]))
    text = "\n\n".join(f"[{n}] {s['outlet']}{' (OFFICIAL)' if s['official'] else ''} | {s['title']}\n{s['text']}"
                       for n, s in enumerate(sources))
    try:
        ans = ask_json(PROMPT.format(day=_long(ev["date"]), what=what, sources=text))
    except Exception as e:
        log(f"rateboard: {ev['id']}: AI failed ({e})")
        return False
    got = check_figure(kind, ans.get("answers"), sources, month)
    if not got:
        log(f"rateboard: {ev['id']}: figure not confirmed yet ({len(sources)} sources)")
        return False
    value, period, src = got
    old = st.get(kind) or {}
    st[kind] = {"value": f"{value:.1f}", "period": period, "as_of": ev["date"], "source": src["url"],
                "outlet": src["outlet"], "event": ev["id"]}
    name = "CPI inflation" if kind == "cpi" else "GDP growth"
    log(f"rateboard: {name} {value:.1f}% ({period}) from {src['outlet']}")
    _alert(f"{name} updated ({value:.1f}%)",
           f"{name}: {value:.1f}% ({period}). Previous: {old.get('value', '?')}% ({old.get('period', '?')}).\n\n"
           f"Confirmed by: {src['outlet']} {src['url']}\n\nThe home-page Rate Board shows the new figure from now on. "
           f"If anything is wrong, tell the desk Claude.")
    return True


def update_releases(st, items, now):
    from . import events
    for ev in events._cal().get("events", []):
        if ev.get("kind") not in ("cpi", "gdp") or not ev.get("confirmed", True):
            continue
        d = datetime.strptime(ev["date"], "%Y-%m-%d").date()
        if not (d <= now.date() <= d + timedelta(days=3)) or (st.get(ev["kind"]) or {}).get("event") == ev["id"]:
            continue
        if now.date() == d and now.hour < 16:
            continue  # MoSPI releases at 16:00 IST
        if update_release(st, ev, items, now):
            continue
        late = now.date() > d and now.hour >= 20
        if late and ev["id"] not in st.setdefault("alerted", []):
            st["alerted"].append(ev["id"])
            _alert(f"please update {ev['kind'].upper()} by hand",
                   f"The robot could not confirm the new figure for: {ev['name']}.\nIt needs the official release "
                   f"or two outlets that agree. The Rate Board still shows the old figure. Please send the figure and "
                   f"its source to the desk Claude, who will update state/rateboard.json.")


CAL_SOURCES = {
    "rbi_policy": ("RBI policy (MPC) dates", "the RBI's MPC meeting schedule press release (rbi.org.in, usually "
                   "published with the last policy of the financial year)"),
    "cpi": ("CPI release dates", "MoSPI's Advance Release Calendar (mospi.gov.in > Release Calendar)"),
    "gdp": ("GDP release dates", "MoSPI's Advance Release Calendar (mospi.gov.in > Release Calendar)"),
}


def check_calendar(st, now):
    """One email per kind when its last listed date is less than 21 days away (or already past)."""
    from . import events
    sent = st.setdefault("cal_alerted", [])
    evs = [e for e in events._cal().get("events", []) if e.get("confirmed", True)]
    for kind, (what, where) in CAL_SOURCES.items():
        dates = sorted(e["date"] for e in evs if e.get("kind") == kind)
        last = dates[-1] if dates else ""
        if last and last > f"{now + timedelta(days=21):%Y-%m-%d}":
            continue
        key = f"{kind}:{last}"
        if key in sent:
            continue
        sent.append(key)
        _alert(f"please add the next {what}",
               f"The robot's event calendar (desk/events.json) has no {what} after {_long(last) or 'today'}. "
               f"Without them the robot cannot write previews and 'what it means' stories for those releases, "
               f"and the Rate Board cannot update that figure.\n\nOfficial source: {where}.\n\nSend the dates to "
               f"the desk Claude, who will add them after checking them against the official source.")
    del sent[:-30]


def next_mpc(st, now):
    from . import events
    after = max(st.get("policy_date", ""), f"{now:%Y-%m-%d}")
    nxt = sorted(e["date"] for e in events._cal().get("events", [])
                 if e.get("kind") == "rbi_policy" and e.get("confirmed", True) and e["date"] > after)
    return nxt[0] if nxt else ""


# ---------- table on the press-releases page ----------
def table_html(st, now):
    """Visible 'Key rates and figures' table. The Rate Board gadget reads the rows by their ids."""
    if not st.get("repo"):
        return ""
    S_TH = "text-align:left;padding:8px;border-bottom:2px solid #0B1F3A;background:#f7f4ee"
    S_TD = "padding:8px;border-bottom:1px solid #e2e8f0;vertical-align:top"

    def src(x):
        if not x.get("source"):
            return _e(x.get("outlet", ""))
        return (f'<a href="{_e(x["source"])}" rel="nofollow noopener" target="_blank">'
                f'{_e(x.get("outlet") or "Source")}</a>')

    rows = []
    for key, label, note in (
            ("repo", "Policy repo rate", lambda x: x.get("note", "")),
            ("sdf", "Standing deposit facility (SDF)", lambda x: "floor of the corridor"),
            ("msf", "Marginal standing facility (MSF)", lambda x: "ceiling of the corridor"),
            ("cpi", "CPI retail inflation", lambda x: x.get("period", "")),
            ("gdp", "GDP growth", lambda x: x.get("period", ""))):
        x = st.get(key) or {}
        if not x.get("value"):
            continue
        rows.append(f'<tr id="icc-r-{key}"><td style="{S_TD}">{label}</td><td style="{S_TD};font-weight:700">'
                    f'{_e(x["value"])}%</td><td style="{S_TD}">{_e(note(x))}</td><td style="{S_TD}">'
                    f'{src(x)}{", " + _e(_long(x["as_of"])) if x.get("as_of") else ""}</td></tr>')
    nxt = next_mpc(st, now)
    if nxt:
        rows.append(f'<tr id="icc-r-next"><td style="{S_TD}">Next RBI policy decision</td>'
                    f'<td style="{S_TD};font-weight:700">{_e(_long(nxt))}</td><td style="{S_TD}"></td>'
                    f'<td style="{S_TD}">RBI calendar</td></tr>')
    return (f'<h2 id="icc-rates">Key rates and figures</h2>'
            f'<p>The RBI\'s current policy rates, the latest retail inflation and GDP growth figures, and the next '
            f'policy date. Updated by the ICC BizNews Desk when each new figure is released; last RBI policy decision on '
            f'{_e(_long(st.get("policy_date", "")))}. '
            f'See what a rate change means for your loan with our <a href="/p/repo-rate-emi-impact-calculator.html">'
            f'EMI calculator</a>.</p>'
            f'<table style="width:100%;border-collapse:collapse;font-size:15px;margin:10px 0 18px" '
            f'data-policy="{_e(st.get("policy_date", ""))}"><tr><th style="{S_TH}">Figure</th><th style="{S_TH}">'
            f'Value</th><th style="{S_TH}">Note</th><th style="{S_TH}">Source</th></tr>' + "".join(rows) +
            f'</table><h2>Latest official releases</h2>')


def refresh(now=None):
    """Update the figures (never raises). Returns the table HTML for the press-releases page."""
    now = now or now_ist()
    st = load_json(STATE, {})
    try:
        from .topics import collect_items
        items = collect_items(max_age=96)
        try:
            update_rbi(st, items)
        except Exception as e:
            log(f"rateboard: RBI step failed ({e})")
        try:
            update_releases(st, collect_items(max_age=48), now)
        except Exception as e:
            log(f"rateboard: CPI/GDP step failed ({e})")
        try:
            check_calendar(st, now)
        except Exception as e:
            log(f"rateboard: calendar check failed ({e})")
    except Exception as e:
        log(f"rateboard: skipped ({e})")
    save_json(STATE, st)
    try:
        return table_html(st, now)
    except Exception as e:
        log(f"rateboard: table failed ({e})")
        return ""
