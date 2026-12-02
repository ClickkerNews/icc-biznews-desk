"""Turn the structured story into Blogger HTML in the ICC BizNews house style."""
import html as H
import re

from .util import tokens, jaccard

ALLOWED = re.compile(r"</?(strong|em|b|i)>", re.I)


def clean(text):
    """Escape everything except a few inline tags."""
    text = text or ""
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


def glossary_map(pages):
    terms = []
    for p in pages:
        t = p.get("title", "")
        url = p.get("url", "").replace("http://", "https://")
        if "/p/" not in url or t.lower() in {"about us", "contact us", "privacy policy", "disclaimer"}:
            continue
        m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", t)
        if m:
            full, acr = m.group(1).strip(), m.group(2).strip()
            if len(full) > 3:
                terms.append((full, url, False))
            if 2 < len(acr) <= 8 and acr.isupper():
                terms.append((acr, url, True))
        elif 3 < len(t) <= 40:
            terms.append((t, url, False))
    terms.sort(key=lambda x: -len(x[0]))
    return terms


def link_terms(paragraphs, terms, limit=4):
    used, n = set(), 0
    out = []
    for para in paragraphs:
        for term, url, case in terms:
            if n >= limit or url in used:
                continue
            flags = 0 if case else re.I
            pat = re.compile(r"(?<![\w/>])(" + re.escape(term) + r")(?![\w<])", flags)
            if pat.search(para) and "<a " not in para:
                para = pat.sub(lambda m: f'<a href="{url}">{m.group(1)}</a>', para, count=1)
                used.add(url)
                n += 1
        out.append(para)
    return out


def related(title, labels, posts, k=3):
    tt = set(tokens(title)) | {l.lower() for l in labels}
    scored = []
    for p in posts:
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


def build_html(story, sources, image, terms, rel_posts, date_str):
    title = story["titles"][story.get("best_title_index", 0)]
    parts = []
    credit_line = ""
    if image and image.get("hosted_url"):
        parts.append(
            f'<div class="separator" style="clear:both;text-align:center;margin:0 0 6px"><img src="{image["hosted_url"]}" '
            f'alt="{H.escape(story.get("image_alt", title))}" width="1200" height="630" '
            f'style="max-width:100%;height:auto"></div>')
        if not image.get("fallback"):  # credit goes at the END, so the synopsis is the post's first text (SEO)
            credit_link = (f'<a href="{H.escape(image["credit_url"] or "")}" rel="nofollow noopener" target="_blank">'
                           f'{H.escape(image["by"])}</a> / <a href="{H.escape(image["site_url"] or "")}" '
                           f'rel="nofollow noopener" target="_blank">{H.escape(image["site"])}</a>')
            if image.get("licence"):
                credit_link += f" ({H.escape(image['licence'])})"
            credit_line = f'<p style="{S_CREDIT}">Cover photo: {credit_link}</p>'
    parts.append(f'<p style="{S_SYN}">{clean(story.get("synopsis"))}</p>')

    paras = [clean(story.get("lead"))]
    body = []
    for sec in story.get("sections", []):
        body.append(("h2", clean(sec.get("heading"))))
        for p in sec.get("paragraphs", []):
            body.append(("p", clean(p)))
        bl = [clean(b) for b in sec.get("bullets", []) if b]
        if bl:
            body.append(("ul", bl))
    flat = paras + [x[1] for x in body if x[0] == "p"]
    linked = iter(link_terms(flat, terms))
    parts.append(f"<p>{next(linked)}</p>")
    for kind, val in body:
        if kind == "h2":
            parts.append(f"<h2>{val}</h2>")
        elif kind == "p":
            parts.append(f"<p>{next(linked)}</p>")
        else:
            parts.append("<ul>" + "".join(f"<li>{b}</li>" for b in val) + "</ul>")
    if story.get("what_it_means"):
        parts.append("<h2>What it means for you</h2>")
        parts.append(f"<p>{clean(story['what_it_means'])}</p>")
    calc = calculator_box(story)
    if calc:
        parts.append(calc)
    if story.get("faq"):
        parts.append("<h2>Frequently asked questions</h2>")
        for f in story["faq"]:
            parts.append(f'<div style="{S_FAQ}"><strong>{clean(f.get("q"))}</strong>'
                         f'<div style="margin-top:6px">{clean(f.get("a"))}</div></div>')
    if rel_posts:
        links = " &middot; ".join(f'<a href="{p["url"]}">{H.escape(p["title"])}</a>' for p in rel_posts)
        parts.append(f'<p style="margin:1.6em 0 1em;line-height:1.7"><strong>Read also:</strong> {links}</p>')
    src = "; ".join(f'<a href="{H.escape(s["url"])}" rel="nofollow noopener" target="_blank">'
                    f'{H.escape(s["outlet"])}</a>' for s in sources)
    parts.append(f'<p style="{S_SMALL}"><em>Sources: {src}. Written by the ICC BizNews Desk '
                 f'on {date_str}. Read our <a href="/p/editorial-policy.html">editorial policy</a> or '
                 f'<a href="/p/corrections-policy.html">report a correction</a>. This article is for '
                 f'information only and is not investment advice.</em></p>')
    if credit_line:
        parts.append(credit_line)
    return style_html("\n".join(parts))
