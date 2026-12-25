"""Turn the structured story into Blogger HTML in the ICC BizNews house style."""
import html as H
import re

from .util import tokens, jaccard, fix_mojibake

ALLOWED = re.compile(r"</?(strong|em|b|i)>", re.I)
# the writer sometimes leaves its source numbers in the text: "(source 0)", "[1]", "(sources 0 and 2)"
SRC_TAG = re.compile(r"\s*[\(\[]\s*(?:sources?|src)\s*(?:no\.?\s*|index\s*)?\[?\d{1,2}\]?"
                     r"(?:\s*(?:,|and|&)\s*\[?\d{1,2}\]?)*\s*[\)\]]|\s*\[\d{1,2}\](?!\()", re.I)


def clean(text):
    """Escape everything except a few inline tags."""
    text = SRC_TAG.sub("", fix_mojibake(text or ""))
    keep = {}
    def stash(m):
        k = f"\x00{len(keep)}\x00"
        keep[k] = m.group(0).lower()
        return k
    text = ALLOWED.sub(stash, text)
    text = H.escape(text, quote=False)
    for k, v in keep.items():
        text = text.replace(k, v)
    return text


NOT_GLOSSARY = {"about us", "contact us", "privacy policy", "disclaimer", "editorial policy", "corrections policy",
                "icc biznews desk", "advertise with us", "bfsi glossary", "our team", "terms of use", "terms and conditions"}


def _team_urls():
    """Our own team members' pages (state/team_pages.json): never glossary terms. Without this, a news story about
    a different person with the same name (e.g. a SEBI official called Manoj Kumar) linked to our editor's page."""
    import json
    try:
        with open("state/team_pages.json", encoding="utf-8") as f:
            pages = json.load(f).get("pages", {})
        return {str(v.get("url", "")).replace("http://", "https://") for v in pages.values() if v.get("url")} | \
               {f"/p/{k}.html" for k in pages}
    except Exception:
        return set()


def hidden_paths():
    """Addresses the owner hid from Google (state/noindex.json, review of 17 Dec 2026). New stories never link to
    them: no glossary links to off-topic pages, no 'Read also' links to weak old posts."""
    import json
    try:
        with open("state/noindex.json", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("paths", []) if isinstance(data, dict) else data)
    except Exception:
        return set()


def _path(url):
    parts = str(url or "").split("/", 3)
    return "/" + parts[3].split("?")[0] if len(parts) > 3 else ""


TOO_GENERAL = {"banking", "commission", "calculators", "series b", "about icc biznews",
               "budget"}  # pages, but not words to link
ONE_WORD = {"insurance", "gold", "silver"}       # linked as plain words, not inside a name ("Star Health Insurance")
# short forms with two meanings: linked only when the same paragraph shows ours (EPS is also the EPFO pension scheme)
MEANT = {"EPS": r"earning|profit|quarter", "ECB": r"borrowing", "CAD": r"current account|deficit", "FIRE": r"incident",
         "ICI": r"investment company", "RBC": r"responsible business", "CBT": r"trustee|epfo", "ABS": r"securiti[sz]|asset",
         "LAP": r"property", "MTI": r"tone", "SIF": r"fund", "DMT": r"transfer", "PPI": r"prepaid|wallet",
         "CCI": r"competition|antitrust|merger", "SAT": r"sebi|tribunal|appeal", "SDI": r"securiti[sz]",
         "ARC": r"reconstruction|bad loan|stressed|npa", "AGM": r"shareholder|meeting", "SBO": r"beneficial",
         "BCP": r"continuity", "ROC": r"registrar|compan"}
COMPANY_END = re.compile(r",?\s+(?:Limited|Ltd\.?|Inc\.?|& Co\.?)$")


def _short_for(acr, full):
    """True when the letters of the short form appear in order in the full name: SEBI is not short for 'Special Court'."""
    letters = iter(re.sub(r"[^a-z0-9]", "", full.lower()))
    return all(c in letters for c in re.sub(r"[^a-z0-9]", "", acr.lower()))


def glossary_map(pages):
    """[(words, page address, exact capitals?)], longest first."""
    terms = []
    team = _team_urls()
    hidden = hidden_paths()

    def short(acr, full, url):
        acr = acr[:-1] if re.fullmatch(r"[A-Z]{2,}s", acr) else acr     # "SIPs" -> "SIP" (the plural is matched too)
        if 2 < len(acr) <= 8 and acr.isupper() and _short_for(acr, full):
            terms.append((acr, url, True))
    for p in pages:
        t = re.sub(r"\s+", " ", p.get("title", "")).strip()
        url = p.get("url", "").replace("http://", "https://")
        if "/p/" not in url or t.lower() in NOT_GLOSSARY or t.lower() in TOO_GENERAL or _path(url) in hidden:
            continue
        if url in team or any(url.endswith(x) for x in team if x.startswith("/p/")):
            continue
        m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", t)
        if m:
            full, acr = m.group(1).strip(" ,"), m.group(2).strip()
            if full.isupper() and len(full) <= 8 and " " not in full:    # "NABARD (National Bank for ...)"
                short(full, acr, url)
                if _short_for(full, acr) and len(acr) > 12:
                    terms.append((acr, url, False))
                continue
            if len(full) > 3 and full.lower() not in TOO_GENERAL:
                terms.append((full, url, False))
            short(acr, full, url)
        elif 3 < len(t) <= 60:
            terms.append((t, url, False))
            name = COMPANY_END.sub("", t)                                # "HDFC Bank Limited" is written "HDFC Bank"
            if name != t and len(name) > 5:
                terms.append((name, url, True))
    terms.sort(key=lambda x: -len(x[0]))
    return terms


def _pattern(term, case):
    """The words as they appear in the page's HTML, singular or plural."""
    w = H.escape(term, quote=False)
    w = re.escape(w[:-1]) + "s?" if re.search(r"[a-z]s$", w) and not w.endswith("ss") else re.escape(w) + "s?"
    return re.compile(r"(?<![\w/@#&.-])" + w + r"(?![\w/@]|-\w|\.\w)", 0 if case else re.I)


def _inside_a_name(text, m, term):
    """True when the match is only part of a longer name: 'Bank of India' in 'Reserve Bank of India'."""
    before = re.search(r"([\w&]+)\s$", text[:m.start()])
    prev = before.group(1) if before else ""
    after = re.match(r"\s([\w&]+)", text[m.end():])
    capital = prev[:1].isupper() and prev not in ("The", "A", "An", "In", "At", "For", "From", "If", "Is", "Your", "By",
                                                  "And", "But", "Like", "With", "While", "When", "As", "On", "Both")
    if term.lower().startswith("bank of "):
        return capital
    if term.lower() in ONE_WORD and m.group(0)[:1].isupper():
        return capital or bool(after and after.group(1)[:1].isupper())
    return False


def link_one(para, terms, used):
    """Links the first glossary term found in one piece of HTML. Text already inside a link is left alone.
    Returns (html, True when a link was added)."""
    parts = re.split(r"(<[^>]*>)", para)
    free, depth = [], 0
    for i, x in enumerate(parts):
        if x.startswith("<"):
            depth += 1 if re.match(r"<a\b", x, re.I) else -1 if re.match(r"</a\b", x, re.I) else 0
        elif x.strip() and depth <= 0 and "⟦" not in x and "RADARLINK" not in x:
            free.append(i)
    if not free:
        return para, False
    low = " ".join(parts[i] for i in free).lower()
    taken = {i: [] for i in free}                 # where longer terms stand, linked already or not
    for term, url, case in terms:
        if H.escape(term, quote=False).lower().rstrip("s") not in low:
            continue
        if case and term in MEANT and not re.search(MEANT[term], low):
            continue
        pat = _pattern(term, case)
        for i in free:
            for m in pat.finditer(parts[i]):
                if any(a < m.end() and m.start() < b for a, b in taken[i]):
                    continue
                if _inside_a_name(parts[i], m, term):
                    continue
                if url in used:
                    taken[i].append(m.span())
                    continue
                parts[i] = f'{parts[i][:m.start()]}<a href="{url}">{m.group(0)}</a>{parts[i][m.end():]}'
                used.add(url)
                return "".join(parts), True
    return para, False


def fitting(terms, text):
    """Drops an everyday word the article uses only once or twice in passing ("a strong appraisal is not insurance")."""
    once = {w for w in ONE_WORD if len(re.findall(rf"\b{w}\b", text, re.I)) < 3}
    return [t for t in terms if t[0].lower() not in once]


def link_terms(paragraphs, terms, limit=4):
    """At most one glossary link a paragraph, each page once, `limit` in all."""
    used, n, out = set(), 0, []
    terms = fitting(terms, " ".join(paragraphs))
    for para in paragraphs:
        if n < limit:
            para, added = link_one(para, terms, used)
            n += added
        out.append(para)
    return out


def related(title, labels, posts, k=3):
    tt = set(tokens(title)) | {l.lower() for l in labels}
    scored = []
    hidden = hidden_paths()
    for p in posts:
        if _path(p.get("url", "")) in hidden:
            continue
        s = jaccard(tt, set(tokens(p.get("title", ""))) | {l.lower() for l in p.get("labels", [])})
        if s > 0.08:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:k]]


# Inline styles: the theme gives post text no spacing, so every block carries its own.
S_P = "margin:0 0 1.15em;line-height:1.75"
S_H2 = "margin:1.8em 0 .7em;font-size:1.4em;line-height:1.3;font-weight:700"
S_UL = "margin:0 0 1.2em 1.4em;padding:0;line-height:1.7"
S_LI = "margin:0 0 .5em"
S_SYN = ("margin:0 0 1.4em;padding:14px 18px;background:#f5f1e8;border-left:4px solid #b08a3e;"
         "line-height:1.7")
S_FAQ = "margin:0 0 1.1em;padding:12px 16px;background:#f7f8fa;border-radius:6px;line-height:1.7"
S_SMALL = "margin:1.6em 0 0;font-size:13px;line-height:1.6;color:#64748b"
S_CREDIT = "margin:.5em 0 0;font-size:12px;line-height:1.6;color:#64748b"


def style_html(html):
    """Give unstyled blocks the house spacing (also used to tidy posts already published)."""
    html = re.sub(r"<p>", f'<p style="{S_P}">', html)
    html = re.sub(r"<h2>", f'<h2 style="{S_H2}">', html)
    html = re.sub(r"<ul>", f'<ul style="{S_UL}">', html)
    html = re.sub(r"<li>", f'<li style="{S_LI}">', html)
    return html


S_CALC = ("margin:0 0 1.4em;padding:14px 18px;background:#0b1f3a;color:#ffffff;border-radius:8px;"
          "line-height:1.7")

# (pattern, case-sensitive?, page slug, call to action) - first match wins, most specific first.
CALCULATORS = [
    (r"\b(repo rate|policy rate|rate (hike|cut)s?|monetary policy|MPC)\b", False,
     "repo-rate-emi-impact-calculator", "Repo rate change? See how much your home loan EMI or tenure moves"),
    (r"\b(prepay(ment)?|foreclos(e|ure)|part[- ]payment)\b", False,
     "home-loan-prepayment-calculator", "Planning a prepayment? See how much interest you save"),
    (r"\b(home loans?|housing loans?|mortgages?)\b", False,
     "home-loan-emi-calculator", "Work out your home loan EMI and total interest"),
    (r"\bEMIs?\b", True,
     "home-loan-emi-calculator", "Work out your loan EMI and total interest"),
    (r"\b(fixed deposits?|term deposits?|deposit rates?)\b|\bFDs?\b", False,
     "fd-calculator", "See what your fixed deposit will earn"),
    (r"\b(systematic investment plans?)\b|\bSIPs?\b", False,
     "sip-calculator", "See what a monthly SIP could grow to"),
    (r"\b(PPF|public provident fund|small savings)\b", False,
     "ppf-calculator", "See your PPF maturity value at the current rate"),
]


def story_plain(story):
    parts = [story.get("titles", [""])[story.get("best_title_index", 0)] if story.get("titles") else "",
             story.get("synopsis", ""), story.get("lead", ""), story.get("what_it_means", "")]
    for sec in story.get("sections", []):
        parts.append(sec.get("heading", ""))
        parts += sec.get("paragraphs", []) + sec.get("bullets", [])
    return " ".join(p for p in parts if p)


def calculator_box(story):
    """One link to the most relevant iccbiznews.com calculator, or '' when the story is not about one."""
    text = story_plain(story)
    for pat, case, slug, cta in CALCULATORS:
        if re.search(pat, text, 0 if case else re.I):
            return (f'<p style="{S_CALC}"><strong style="color:#c9a55c">Calculator:</strong> '
                    f'<a href="/p/{slug}.html" style="color:#ffffff;text-decoration:underline">{H.escape(cta)} &rarr;</a>'
                    f' &nbsp;<a href="/p/calculators.html" style="color:#c8d1de;font-size:14px">All calculators</a></p>')
    return ""


S_EX = ("margin:0 0 1.4em;padding:14px 18px;background:#f7f4ee;border:1px solid #e5e0d5;border-radius:8px;"
        "line-height:1.7")

LOAN_WORDS = r"\b(repo rate|policy rate|rate (hike|cut)s?|monetary policy|MPC|lending rates?|home loans?|housing loans?|MCLR|EBLR|EMIs?)\b"
DEPOSIT_WORDS = r"\b(fixed deposits?|term deposits?|deposit rates?|FD rates?|savings rates?)\b"
UP = r"(hike|hikes|hiked|raise|raises|raised|increase|increases|increased|rise|rises|rose|up)"
DOWN = r"(cut|cuts|lower|lowers|lowered|reduce|reduces|reduced|fall|falls|fell|down|trim|trims|trimmed)"


def _emi(p, annual, months):
    r = annual / 1200
    f = (1 + r) ** months
    return p * r * f / (f - 1)


def _months(p, annual, emi):
    import math
    r = annual / 1200
    x = 1 - p * r / emi
    return None if x <= 0 else -math.log(x) / math.log(1 + r)


def _inr(x):
    """Indian digit grouping: 1234567 -> 12,34,567."""
    s = str(int(round(x)))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def _lakh(x):
    return f"{x / 1e5:.2f}".rstrip("0").rstrip(".") + " lakh"


def rate_change(text):
    """The rate move the story talks about, in basis points (25, 50...), and its direction (+1 / -1 / 0)."""
    m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*(?:-|–|to)?\s*(?:\d{1,3}\s*)?(bps|basis[- ]points?)", text, re.I)
    if m:
        bps = float(m.group(1))
    else:
        m = re.search(r"\b(0\.\d{1,2}|1(?:\.\d{1,2})?)\s*(?:percentage points?|%\s*points?|pp)\b", text, re.I)
        if not m:
            return None, 0
        bps = float(m.group(1)) * 100
    if not 5 <= bps <= 200:
        return None, 0
    if re.search(r"(NIM|margins?|yields?|spreads?|stocks?|shares?|index|Nifty|Sensex)\W+(\w+\W+){0,3}$",
                 text[max(0, m.start() - 40): m.start()], re.I):
        return None, 0  # a move in margins, yields or markets, not a rate change
    window = text[max(0, m.start() - 60): m.end() + 60]
    if not re.search(r"rate|repo|MCLR|EBLR", window, re.I):
        return None, 0  # a move in something else (margins, yields...), not a rate change
    up, down = re.search(UP, window, re.I), re.search(DOWN, window, re.I)
    direction = 1 if up and not down else -1 if down and not up else 0
    return bps, direction


def worked_example(story):
    """A small rupee example computed here (not by the AI), for rate, loan and deposit stories."""
    text = story_plain(story)
    loan, dep = re.search(LOAN_WORDS, text, re.I), re.search(DEPOSIT_WORDS, text, re.I)
    if not (loan or dep):
        return ""
    bps, direction = rate_change(text)
    if bps is None:
        bps, direction = 25.0, 0  # no clear figure: show the usual RBI step, without a direction
    pct = bps / 100
    pct_s = f"{pct:.2f}".rstrip("0").rstrip(".")
    items = []
    if loan:
        base, P, n = 8.0, 5_000_000, 240
        e0 = _emi(P, base, n)
        sign = -1 if direction < 0 else 1
        e1 = _emi(P, base + sign * pct, n)
        d = abs(round(e1) - round(e0))
        if direction == 0:
            items.append(f"On a <strong>₹50 lakh, 20-year home loan at 8%</strong> (EMI ₹{_inr(e0)}), every "
                         f"{pct_s} percentage point change in the rate moves the EMI by about "
                         f"<strong>₹{_inr(d)} a month</strong>.")
        else:
            items.append(f"On a <strong>₹50 lakh, 20-year home loan at 8%</strong>, a {pct_s} percentage point "
                         f"{'rise' if sign > 0 else 'cut'} in the rate would take the EMI from ₹{_inr(e0)} to "
                         f"<strong>₹{_inr(e1)}</strong>, about ₹{_inr(d)} {'more' if sign > 0 else 'less'} a month.")
        m = _months(P, base + sign * pct, e0)
        if m is not None and direction != 0:
            dm = round(m - n)
            extra = abs(e0 * m - e0 * n)
            if dm:
                items.append(f"If the lender keeps the EMI the same and changes the tenure instead, the loan would run "
                             f"about <strong>{abs(dm)} months {'longer' if dm > 0 else 'shorter'}</strong> and total "
                             f"interest would {'rise' if dm > 0 else 'fall'} by roughly ₹{_lakh(extra)}.")
    if dep:
        yearly = 500_000 * pct / 100
        if direction == 0:
            items.append(f"On a <strong>₹5 lakh fixed deposit</strong>, every {pct_s} percentage point change in "
                         f"the rate changes the interest by about <strong>₹{_inr(yearly)} a year</strong>, before tax.")
        else:
            items.append(f"On a <strong>₹5 lakh fixed deposit</strong>, a {pct_s} percentage point "
                         f"{'higher' if direction > 0 else 'lower'} rate would mean about <strong>₹{_inr(yearly)} "
                         f"{'more' if direction > 0 else 'less'} interest a year</strong>, before tax.")
    if not items:
        return ""
    lis = "".join(f'<li style="{S_LI}">{i}</li>' for i in items)
    return (f'<div style="{S_EX}"><strong>Worked example</strong>'
            f'<ul style="margin:.6em 0 .4em 1.2em;padding:0">{lis}</ul>'
            f'<span style="font-size:13px;color:#64748b">Illustration by the ICC BizNews Desk using round '
            f'numbers; your loan or deposit terms may differ.</span></div>')


S_DEK = "margin:0 0 1.1em;font-size:1.12em;line-height:1.6;font-style:italic;color:#334155"
S_CAP = "margin:0 0 1.3em;font-size:13px;line-height:1.5;color:#64748b"
S_KEY = ("margin:0 0 1.4em;padding:12px 18px;background:#f5f1e8;border-left:4px solid #b08a3e;"
         "border-radius:0 6px 6px 0;line-height:1.7")
S_ALSO = ("margin:0 0 1.3em;padding:10px 14px;border-top:1px solid #e5e0d5;border-bottom:1px solid #e5e0d5;"
          "line-height:1.5")
S_TABLE_WRAP = "margin:0 0 1.4em;overflow-x:auto"
S_TABLE = "border-collapse:collapse;width:100%;font-size:15px;line-height:1.5"
S_TH = "background:#0b1f3a;color:#ffffff;text-align:left;padding:8px 10px;border:1px solid #0b1f3a"
S_TD = "padding:8px 10px;border:1px solid #e5e0d5"
LIBRARY_CREDIT = "Cover image: AI illustration \u00b7 ICC BizNews"


def key_points_box(story):
    pts = [clean(p) for p in (story.get("key_points") or []) if isinstance(p, str) and p.strip()][:4]
    if len(pts) < 2:
        return ""
    lis = "".join(f'<li style="{S_LI}">{p}</li>' for p in pts)
    return (f'<details open style="{S_KEY}"><summary style="cursor:pointer;font-weight:700">Key points</summary>'
            f'<ul style="margin:.6em 0 .2em 1.2em;padding:0">{lis}</ul></details>')


def also_read(post):
    return (f'<p style="{S_ALSO}"><strong style="color:#b08a3e">Also read:</strong> '
            f'<a href="{post["url"]}">{H.escape(post["title"])}</a></p>')


S_GLANCE = ("margin:0 0 1.4em;padding:14px 18px;border:1px solid #e5e0d5;border-top:3px solid #0b1f3a;"
            "background:#fbfaf7;font-size:14.5px;line-height:1.6")
S_GLANCE_K = "font:800 11px Roboto,Arial,sans-serif;letter-spacing:.12em;color:#8a6420;margin-bottom:6px"


def glance_card(story):
    """'At a glance' box of an official-document explainer: only the fields the document states."""
    g = story.get("glance") or {}
    if story.get("format") != "explainer" or not isinstance(g, dict):
        return ""
    rows = [(lbl, clean(str(g.get(k) or "")).strip()) for k, lbl in
            (("regulator", "Regulator"), ("document", "Document"), ("reference", "Reference"), ("issued", "Issued"),
             ("effective", "Effective"), ("applies_to", "Applies to"))]
    rows = [(l, v) for l, v in rows if v and v not in ("-", "—")]
    url = story.get("official_url") or ""
    if url.startswith("http"):
        host = re.sub(r"^www\.", "", url.split("/")[2])
        rows.append(("Official text", f'<a href="{H.escape(url)}" target="_blank" rel="noopener">{H.escape(host)} ↗</a>'))
    if len(rows) < 3:
        return ""
    return (f'<div style="{S_GLANCE}"><div style="{S_GLANCE_K}">AT A GLANCE</div>'
            + "".join(f"<div><b>{l}:</b> {v}</div>" for l, v in rows) + "</div>")


def comparison_table(story, sources):
    from .gates import table_ok
    t = story.get("comparison_table")
    if not t or not table_ok(t, sources, explainer=story.get("format") == "explainer"):
        return ""
    head = "".join(f'<th style="{S_TH}">{clean(str(c))}</th>' for c in t["columns"])
    rows = "".join("<tr>" + "".join(f'<td style="{S_TD}">{clean(str(c))}</td>' for c in r) + "</tr>"
                   for r in t["rows"])
    title = f'<p style="margin:0 0 .5em;font-weight:700">{clean(t.get("title") or "")}</p>' if t.get("title") else ""
    return (f'<div style="{S_TABLE_WRAP}">{title}<table style="{S_TABLE}"><thead><tr>{head}</tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def written_by(reviewer_html, date_str=""):
    """'Written by <name>, <title>, on <date>' from team.byline(); the Desk only when no team member (21 Dec 2026:
    the owner's choice of wording; the team checks every story after it is published)."""
    on = f" on {date_str}" if date_str else ""
    if reviewer_html and reviewer_html.startswith("Reviewed by "):
        return f"Written by {reviewer_html[len('Reviewed by '):]}{',' if on else ''}{on}"
    return f"Written by the ICC BizNews Desk{on}"


def build_html(story, sources, image, terms, rel_posts, date_str, reviewer_html="", footer_html=None):
    title = story["titles"][story.get("best_title_index", 0)]
    parts = []
    credit_line = ""
    # 1. the summary sits right under the headline (and stays the post's first text, for search and previews)
    parts.append(f'<p style="{S_DEK}">{clean(story.get("synopsis"))}</p>')
    if image and image.get("hosted_url"):
        parts.append(
            f'<div class="separator" style="clear:both;text-align:center;margin:0 0 6px"><img src="{image["hosted_url"]}" '
            f'alt="{H.escape(image.get("alt") or story.get("image_alt", title))}" width="1200" height="630" '
            f'style="max-width:100%;height:auto"></div>')
        cap = clean(image.get("caption") or story.get("image_caption") or "")
        if image.get("library") or image.get("ai"):
            if cap:  # the "AI illustration" credit sits once, at the end of the post
                parts.append(f'<p style="{S_CAP}">{cap}</p>')
            credit_line = f'<p style="{S_CREDIT}">{LIBRARY_CREDIT}</p>'
        else:
            if cap:
                parts.append(f'<p style="{S_CAP}">{cap}</p>')
            if image.get("chart"):  # drawn from the story's own figures (desk/chart_cover.py)
                credit_line = f'<p style="{S_CREDIT}">Cover chart: figures from this story &middot; ICC BizNews</p>'
            elif image.get("own"):  # the owner's photo from the tip line (23 Dec 2026)
                credit_line = f'<p style="{S_CREDIT}">Cover image: {clean(story.get("photo_credit") or "ICC BizNews")}</p>'
            elif not image.get("fallback"):  # stock photo credit goes at the END of the post
                credit_link = (f'<a href="{H.escape(image["credit_url"] or "")}" rel="nofollow noopener" target="_blank">'
                               f'{H.escape(image["by"])}</a> / <a href="{H.escape(image["site_url"] or "")}" '
                               f'rel="nofollow noopener" target="_blank">{H.escape(image["site"])}</a>')
                if image.get("licence"):
                    credit_link += f" ({H.escape(image['licence'])})"
                credit_line = f'<p style="{S_CREDIT}">Cover photo: {credit_link}</p>'
    kp = key_points_box(story)
    if kp:
        parts.append(kp)
    gc = glance_card(story)
    if gc:
        parts.append(gc)

    paras = [clean(story.get("lead"))]
    body = []
    for sec in story.get("sections", []):
        body.append(("h2", clean(sec.get("heading"))))
        for p in sec.get("paragraphs", []):
            body.append(("p", clean(p)))
        bl = [clean(b) for b in sec.get("bullets", []) if b]
        if bl:
            body.append(("ul", bl))
    flat = list(paras)
    for kind, val in body:                        # paragraphs and list points, in reading order (24 Dec 2026)
        flat += [val] if kind == "p" else val if kind == "ul" else []
    linked = iter(link_terms(flat, terms, limit=6 if story.get("tip") else 4))
    parts.append(f"<p>{next(linked)}</p>")

    rel = list(rel_posts or [])
    n_sec = sum(1 for k, _ in body if k == "h2")
    # "Also read" inside the story: after section 1, and after section 3 when the story is long enough
    inline_after = {1: 0}
    if n_sec >= 4:
        inline_after[3] = 1
    table = comparison_table(story, sources)
    table_after = story.get("table_after") or (2 if n_sec >= 3 else n_sec)
    used_rel = set()
    sec_no = 0

    def end_of_section(no):
        if no in inline_after and inline_after[no] < len(rel):
            i = inline_after[no]
            parts.append(also_read(rel[i]))
            used_rel.add(i)
        if table and no == table_after:
            parts.append(table)

    for kind, val in body:
        if kind == "h2":
            if sec_no:
                end_of_section(sec_no)
            sec_no += 1
            parts.append(f"<h2>{val}</h2>")
        elif kind == "p":
            parts.append(f"<p>{next(linked)}</p>")
        else:
            parts.append("<ul>" + "".join(f"<li>{next(linked)}</li>" for _ in val) + "</ul>")
    if sec_no:
        end_of_section(sec_no)
    if story.get("what_it_means"):
        parts.append(f"<h2>{clean(story.get('what_it_means_heading') or 'What it means for you')}</h2>")
        parts.append(f"<p>{clean(story['what_it_means'])}</p>")
    ex = "" if story.get("own") else worked_example(story)  # the owner's article: nothing added to it
    if ex:
        if not story.get("what_it_means"):
            parts.append("<h2>What it means for you</h2>")
        parts.append(ex)
    calc = "" if story.get("own") else calculator_box(story)
    if calc:
        parts.append(calc)
    if story.get("faq"):
        parts.append("<h2>Frequently asked questions</h2>")
        for f in story["faq"]:
            parts.append(f'<div style="{S_FAQ}"><strong>{clean(f.get("q"))}</strong>'
                         f'<div style="margin-top:6px">{clean(f.get("a"))}</div></div>')
    rest = [p for i, p in enumerate(rel) if i not in used_rel]
    if rest:
        links = " &middot; ".join(f'<a href="{p["url"]}">{H.escape(p["title"])}</a>' for p in rest)
        parts.append(f'<p style="margin:1.6em 0 1em;line-height:1.7"><strong>Read also:</strong> {links}</p>')
    if footer_html is not None:
        parts.append(f'<p style="{S_SMALL}"><em>{footer_html} Read our <a href="/p/editorial-policy.html">editorial '
                     f'policy</a> or <a href="/p/corrections-policy.html">report a correction</a>. This article is '
                     f'for information only and is not investment advice.</em></p>')
    else:
        src = "; ".join(f'<a href="{H.escape(s["url"])}" rel="nofollow noopener" target="_blank">'
                        f'{H.escape(s["outlet"])}</a>' for s in sources)
        src_part = "" if story.get("hide_sources") else f"Sources: {src}. "  # tip line: confirmed stories
        parts.append(f'<p style="{S_SMALL}"><em>{src_part}{written_by(reviewer_html, date_str)}. '
                     f'Read our <a href="/p/editorial-policy.html">editorial policy</a> or '
                     f'<a href="/p/corrections-policy.html">report a correction</a>. This article is for '
                     f'information only and is not investment advice.</em></p>')
    if credit_line:
        parts.append(credit_line)
    return style_html("\n".join(parts))
