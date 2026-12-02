"""Glossary explainers: up to 2 new icc-gx pages a day from terms in the day's stories; otherwise refresh an old one."""
import html as H
import json
import re
from datetime import datetime, timedelta

from . import config, gates, google, writer
from .util import log, slugify, now_ist, tokens

HUB_PATH = "/p/bfsi-glossary.html"
CATEGORIES = ["Banking & Lending", "Regulators, Policy & Institutions", "Payments, Fintech & Cyber",
              "Capital Markets & Investing", "Bonds & Structured Finance", "Financial Metrics & Reporting",
              "Insurance", "Tax"]
SKIP_PAGES = {"about us", "contact us", "privacy policy", "disclaimer", "editorial policy", "corrections policy",
              "icc biznews desk", "advertise with us", "bfsi glossary"}

PROMPT = """You write the BFSI Glossary on ICC BizNews (iccbiznews.com) for Indian bankers, NBFC, fintech and
insurance professionals. Write an explainer page for the term: "{term}" (it appeared in our story "{story}").

RULES
- Definitions and how-it-works text: only standard, well-established facts you are certain of.
- Every NUMBER (rates, amounts, limits, dates, percentages) must come from the SOURCES below, with its
  source index. If the sources do not support a number, leave it out.
- If the term is too narrow, a company name, or there is not enough to say, set "worth_it": false.
- Facts tiles must be general facts about the TERM (limits, thresholds, counts, market size), never details
  of one company's news event (a single penalty, one firm's profit). If the sources have no such facts, use
  fewer tiles.
- Length: 500-800 words across "what", "why", "regulation", "latest" and "faq".
- Plain, precise Indian English. "Rs", "crore", "lakh". No hype.
- category: one of {categories}.

Return ONLY JSON:
{{"worth_it": true, "title": "Full Name (ACRONYM)", "slug_words": "4-6 lowercase url words",
  "category": "", "definition": "one or two sentences",
  "facts": [{{"value": "short figure, max 9 chars", "label": "what it is", "source_index": 0}}],
  "what": ["paragraph", "paragraph"], "formula": {{"expression": "", "example_rows": [["label", "value"]],
  "result": "one sentence"}}, "why": ["bullet with <b>lead-in.</b> text"], "regulation": "paragraph",
  "latest": ["bullet with a sourced recent figure or development"], "faq": [{{"q": "", "a": ""}}],
  "related": ["other BFSI terms"], "search_query": "word or phrase to find our related stories"}}
Use 3 facts (fewer if the sources lack figures), 3 FAQ, 3-4 why bullets. Set "formula" to null if the term has
no formula or calculation. Worked examples must be labelled illustrative and may use round illustrative numbers.

SOURCES
{sources}
"""

REFRESH = """Update the "Latest data" bullets of our explainer on "{term}" using ONLY the SOURCES below.
Return JSON {{"latest": ["3-4 bullets, each with a sourced figure or development and its date"],
"sources_used": [indexes]}}. If the sources say nothing new about the term, return {{"latest": []}}.

SOURCES
{sources}
"""


# ---------- existing terms ----------
def _norm(t):
    return " ".join(tokens(re.sub(r"[()]", " ", t or "")))


def existing_index(pages):
    idx = set()
    for p in pages:
        t = p.get("title", "")
        idx.add(_norm(t))
        m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", t)
        if m:
            idx.add(_norm(m.group(1)))
            idx.add(_norm(m.group(2)))
        slug = p.get("url", "").rsplit("/", 1)[-1].replace(".html", "")
        idx.add(_norm(slug.replace("-", " ")))
    return idx


def is_new(term, idx):
    n = _norm(term)
    if not n or len(n) < 3:
        return False
    if n in idx:
        return False
    # "repo rate" vs "repo rate rbi": treat strong overlaps as existing
    nt = set(n.split())
    return not any(len(nt & set(e.split())) >= max(1, len(nt)) for e in idx if e)


# ---------- building the page ----------
def _clean(t):
    return writer_clean(t)


def writer_clean(t):
    from .builder import clean
    return clean(t)


def build_page(g, sources, story_url, story_title, date_str, known=None):
    c = _clean
    parts = ['<div class="icc-gx">',
             f'<div class="gx-def"><span class="gx-kick">In one line</span><p>{c(g["definition"])}</p></div>',
             f'<p class="gx-meta"><b>Last reviewed:</b> {date_str} &middot; ICC BizNews Desk &middot; Sources listed below</p>']
    facts = [f for f in g.get("facts", []) if f.get("value")][:3]
    if facts:
        parts.append('<div class="gx-facts">' + "".join(
            f'<div><b>{c(f["value"])}</b><span>{c(f.get("label", ""))}</span></div>' for f in facts) + "</div>")
    parts.append(f'<h2>What is {c(g["title"])}?</h2>' + "".join(f"<p>{c(p)}</p>" for p in g.get("what", [])))
    fm = g.get("formula")
    if fm and fm.get("expression"):
        rows = "".join(f'<tr><td>{c(a)}</td><td class="n">{c(b)}</td></tr>' for a, b in fm.get("example_rows", []))
        parts.append(f'<h2>How it works, with a worked example</h2><div class="gx-formula"><span class="gx-kick">'
                     f'Formula</span><div class="gx-eq">{c(fm["expression"])}</div></div>'
                     f'<div class="gx-example"><span class="gx-kick">Worked example (illustrative)</span>'
                     f'<table><tbody>{rows}</tbody></table><p class="gx-result">{c(fm.get("result", ""))}</p></div>')
    if g.get("why"):
        parts.append("<h2>Why it matters</h2><ul>" + "".join(f"<li>{c(w)}</li>" for w in g["why"]) + "</ul>")
    if g.get("regulation"):
        parts.append(f'<h2>Regulatory angle</h2><div class="gx-reg"><p>{c(g["regulation"])}</p></div>')
    if g.get("latest"):
        parts.append("<h2>Latest data</h2><ul>" + "".join(f"<li>{c(x)}</li>" for x in g["latest"]) + "</ul>")
    if g.get("faq"):
        parts.append('<h2>Frequently asked questions</h2><div class="gx-faq">' + "".join(
            f'<p><strong>{c(f["q"])}</strong>{c(f["a"])}</p>' for f in g["faq"]) + "</div>")
    q = H.escape(g.get("search_query") or g["title"], quote=True)
    parts.append(f'<div class="gx-latest" data-q="{q}"><h2>Latest on ICC BizNews</h2></div>')
    known = known or {}
    links = [(r, known.get(_norm(r))) for r in g.get("related", [])]
    chips = "".join(f'<a href="{u}">{c(r)}</a>' for r, u in links if u)[:2000]
    parts.append(f'<h2>Related terms</h2><div class="gx-chips">{chips}<a href="{HUB_PATH}">Full BFSI Glossary '
                 f'&rarr;</a></div>')
    src = "".join(f'<li><a href="{H.escape(s["url"])}" rel="nofollow noopener" target="_blank">'
                  f'{H.escape(s["outlet"])} &ndash; {H.escape(s["title"])}</a></li>' for s in sources)
    src += f'<li><a href="{story_url}">ICC BizNews &ndash; {H.escape(story_title)}</a></li>' if story_url else ""
    parts.append(f'<div class="gx-src"><span class="gx-kick">Sources</span><ol>{src}</ol><p class="gx-note">Last '
                 f'reviewed: {date_str}. Figures change; check the latest RBI, SEBI, IRDAI or IBBI releases before '
                 f'acting. This explainer is for information only and is not financial, legal or investment '
                 f'advice.</p></div>')
    parts.append("</div>")
    return "\n".join(parts)


def _check_numbers(g, sources):
    text = " ".join([g.get("definition", "")] + g.get("what", []) + g.get("why", []) + g.get("latest", []) +
                    [g.get("regulation", "")] + [f.get("value", "") for f in g.get("facts", [])] +
                    [f.get("a", "") for f in g.get("faq", [])])
    src = gates._source_numbers(sources)
    return sorted({n for n in gates._nums(text) if n not in src and n.rstrip("0").rstrip(".") not in src})


# ---------- hub page ----------
def _hub_category(html, category):
    """Match the AI's category (e.g. 'Payments') to the exact hub heading ('Payments, Fintech & Cyber')."""
    heads = [H.unescape(re.sub("<[^>]+>", "", h)).strip() for h in re.findall(r"<h3[^>]*>(.*?)</h3>", html, re.S)]
    want = set(tokens(category))
    best = max(heads, key=lambda h: len(want & set(tokens(h))), default=category)
    return best if want & set(tokens(best)) else category


def _words(g):
    parts = [g.get("definition", "")] + g.get("what", []) + g.get("why", []) + [g.get("regulation", "")] + \
        g.get("latest", []) + [f.get("q", "") + " " + f.get("a", "") for f in g.get("faq", [])]
    return len(re.sub(r"<[^>]+>", " ", " ".join(parts)).split())


def add_to_hub(pages, title, url, category):
    hub = next((p for p in pages if p.get("url", "").endswith(HUB_PATH)), None)
    if not hub:
        log("glossary hub not found")
        return False
    page = google.get_page(hub["id"])
    html = page["content"]
    href = url.replace("https://www.iccbiznews.com", "").replace("http://www.iccbiznews.com", "")
    if href in html:
        return True
    item = f'<li><a href="{href}">{H.escape(title)}</a></li>'
    category = _hub_category(html, category)
    # find the category's list
    m = re.search(r"<h3[^>]*>\s*" + re.escape(H.escape(category)).replace("\\&amp;", "&(?:amp;)?") +
                  r"\s*</h3>\s*<ul[^>]*>(.*?)</ul>", html, re.S | re.I)
    if not m:
        m = re.search(r"<ul class=\"gx-grid\"[^>]*>(.*?)</ul>", html, re.S)
    if not m:
        log("hub list not found")
        return False
    lis = re.findall(r"<li>.*?</li>", m.group(1), re.S)
    names = [re.sub("<[^>]+>", "", l).strip().lower() for l in lis]
    pos = next((i for i, n in enumerate(names) if n > title.lower()), len(lis))
    lis.insert(pos, item)
    new_html = html[:m.start(1)] + "".join(lis) + html[m.end(1):]
    google.update_page(hub["id"], new_html)
    return True


def link_story(post_id, term_title, url):
    """Link the first mention of the term in the story to the new explainer."""
    post = google.get_post(post_id)
    body = post["content"]
    if url in body:
        return
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", term_title)
    cands = [term_title] + ([m.group(1), m.group(2)] if m else [])
    for t in cands:
        pat = re.compile(r"(<p>(?:(?!</p>).)*?)(?<![\w/>-])(" + re.escape(t) + r")(?![\w<])", re.S | re.I)
        hit = pat.search(body)
        if hit and "<a " not in hit.group(1)[-300:]:
            body = body[:hit.start(2)] + f'<a href="{url}">{hit.group(2)}</a>' + body[hit.end(2):]
            google.update_post(post_id, content=body)
            return


# ---------- refresh ----------
def _reviewed(content):
    m = re.search(r"Last reviewed:</b>\s*(\d{1,2} \w+ \d{4})", content or "")
    try:
        return datetime.strptime(m.group(1), "%d %B %Y") if m else None
    except ValueError:
        return None


def refresh_one(pages_full, sources, date_str):
    old = []
    for p in pages_full:
        if 'class="icc-gx"' not in (p.get("content") or ""):
            continue
        d = _reviewed(p["content"])
        if d and d < datetime.now() - timedelta(days=90):
            old.append((d, p))
    src_text = " ".join(s["text"].lower() for s in sources)
    for d, p in sorted(old, key=lambda x: x[0]):
        name = re.sub(r"\s*\(.*\)", "", p["title"]).strip()
        if name.lower() not in src_text:
            continue
        out = writer.ask_json(REFRESH.format(term=p["title"], sources=writer._sources_text(sources, 4000)),
                              budget=120)
        latest = [x for x in out.get("latest", []) if x]
        if not latest or _check_numbers({"latest": latest}, sources):
            continue
        html = p["content"]
        ul = "<ul>" + "".join(f"<li>{writer_clean(x)}</li>" for x in latest) + "</ul>"
        html = re.sub(r"(<h2>Latest data</h2>)\s*<ul>.*?</ul>", lambda m: m.group(1) + ul, html, count=1, flags=re.S)
        html = re.sub(r"(Last reviewed:</b>\s*)\d{1,2} \w+ \d{4}", r"\g<1>" + date_str, html)
        html = re.sub(r"(Last reviewed: )\d{1,2} \w+ \d{4}", r"\g<1>" + date_str, html)
        google.update_page(p["id"], html)
        log(f"glossary refreshed: {p['title']}")
        return {"action": "refreshed", "title": p["title"], "url": p["url"]}
    return None


# ---------- main entry ----------
def _publish_term(term, story_title, sources, story_url, post_id, pages, all_pages, idx, date_str, draft):
    """Write, check and publish one explainer. Returns a report dict, or None if it was not good enough."""
    fill = dict(term=term, story=story_title, categories=", ".join(CATEGORIES))
    g = writer.ask_json(PROMPT.format(sources=writer._sources_text(sources), **fill),
                        PROMPT.format(sources=writer._sources_text(sources, 3000), **fill), budget=180)
    if not g.get("worth_it", True) or not g.get("title") or not g.get("definition"):
        log(f"glossary: '{term}' not worth a page")
        return None
    if not is_new(g["title"], idx):
        return None
    for _ in range(2):  # fix unsupported numbers automatically
        bad = _check_numbers(g, sources)
        if not bad:
            break
        g = writer.ask_json(
            "Remove or correct these numbers that are not in the SOURCES, keep everything else, return "
            f"the same JSON.\nNUMBERS: {', '.join(bad)}\nJSON: {json.dumps(g, ensure_ascii=False)}\n"
            f"SOURCES:\n{writer._sources_text(sources, 4000)}", budget=120)
    if _check_numbers(g, sources):
        log("glossary: numbers could not be verified, skipped")
        return None
    if _words(g) < 450:
        log(f"glossary: '{g['title']}' too thin ({_words(g)} words), skipped")
        return None
    slug_words = " ".join(slugify(g.get("slug_words") or g["title"], 6).split("-"))
    known = {}
    for p in pages:
        u = p.get("url", "").replace("https://www.iccbiznews.com", "").replace("http://www.iccbiznews.com", "")
        t = p.get("title", "")
        known[_norm(t)] = u
        m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", t)
        if m:
            known[_norm(m.group(1))] = u
            known[_norm(m.group(2))] = u
    html = build_page(g, sources, story_url, story_title, date_str, known)
    page = google.publish_page(g["title"], slug_words, html, draft=draft)
    url = page.get("url", "")
    if draft:
        log(f"glossary page saved as draft (test mode): {g['title']}")
        return {"action": "draft", "title": g["title"], "url": url, "page_id": page.get("id"),
                "category": g.get("category")}
    try:
        add_to_hub(all_pages, g["title"], url, g.get("category") or "Banking & Lending")
    except Exception as e:
        log(f"hub update failed: {e}")
    if post_id:
        try:
            link_story(post_id, g["title"], url)
        except Exception as e:
            log(f"story link failed: {e}")
    log(f"glossary page published: {g['title']} -> {url}")
    return {"action": "new", "title": g["title"], "url": url, "category": g.get("category")}


def _queue_term(history, idx):
    """Next consumer term from config.CONSUMER_TERMS that has no page yet and was not tried in the last 7 days."""
    cutoff = now_ist() - timedelta(days=7)
    recent = set()
    for e in history:
        if e.get("kind") == "glossary_try":
            try:
                if datetime.fromisoformat(e["time"]) > cutoff:
                    recent.add(e.get("term"))
            except Exception:
                pass
    for t in config.CONSUMER_TERMS:
        if t["term"] in recent:
            continue
        if all(is_new(n, idx) for n in [t["term"]] + t.get("also", [])):
            return t
    return None


def run(story, post, sources, history, new_today, draft=False):
    """Called after each published story. Returns a dict for the report, or None."""
    date_str = f"{now_ist():%d %B %Y}"
    all_pages = google.live_pages_full()
    pages = [p for p in all_pages if p.get("title", "").lower() not in SKIP_PAGES]
    story_title = story["titles"][story.get("best_title_index", 0)]
    if new_today < 2:
        idx = existing_index(pages)
        terms = [t for t in (story.get("glossary_terms") or []) if t and is_new(t, idx)]
        log(f"glossary candidates: {terms}")
        for term in terms[:2]:
            res = _publish_term(term, story_title, sources, post.get("url"), post.get("id"), pages, all_pages,
                                idx, date_str, draft)
            if res:
                return res
        # nothing from today's story: take the next reader-focused term from the queue (one try per run)
        q = None if draft else _queue_term(history, idx)
        if q:
            history.append({"kind": "glossary_try", "term": q["term"], "time": now_ist().isoformat()})
            fact_src = [{"outlet": x["outlet"], "title": x["title"], "url": x["url"],
                         "official": x.get("official", False), "text": x["text"]} for x in q["sources"]]
            log(f"glossary queue term: {q['term']}")
            res = _publish_term(q["term"], "ICC BizNews reader guides", fact_src, None, None, pages, all_pages, idx, date_str,
                                draft)
            if res:
                return res
    if draft:
        return None
    try:
        return refresh_one(pages, sources, date_str)
    except Exception as e:
        log(f"glossary refresh failed: {e}")
        return None
