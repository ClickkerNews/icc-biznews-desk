"""The owner's own article (/write ... /done in Telegram, kept by the Cloudflare relay) as an ICC BizNews story.

From 23 Dec 2026 (second version) the article is FORMATTED ONLY. The owner's text is placed on the page word for word
by this code: no AI touches it, nothing in it is checked, and it is never held back. Every line of the message is a
paragraph, a heading, a numbered heading, or a list item (see blocks()). The AI writes only what sits around the text:
the summary, key points, search description, labels and web address. If the AI is down, those come from the
article's first sentences. An AI line with a figure the article does not have is left out.
"""
import html as H
import re

import requests

from . import config, gates, tip
from .topics import section_of
from .util import log, now_ist, slugify

LINK = re.compile(r"\[([^\[\]\n]{1,200})\]\((https?://[^\s)]+)\)")
BY = re.compile(r"^\s*(?:by|byline|written by)\s*[:\-–]\s*(.{2,60}?)\s*$", re.I)
MIN_WORDS = 20  # only to catch a message sent by accident
MAX_GLOSSARY = 6                      # glossary links in one article, one a paragraph or list point

EXTRAS = """The article below is finished and will be published exactly as it is. Do not rewrite it. Write only the
short texts that go around it on ICC BizNews (iccbiznews.com), an Indian business and finance site. Today is {today}.

TITLE: {title}

ARTICLE:
{body}

- synopsis: 2 short sentences under the headline that make a reader want to read on. Start with the article's own
  main idea or story (its hook), not with background. Same tone as the article.
- key_points: 3-4 bullets, max 18 words each, the article's most useful points, in its own words where possible.
- description: one sentence for Google, 120-150 characters.
- slug_words: 4-6 lowercase words for the web address.
- section: the ONE section of the site this article belongs to, by its main subject (not by a word it mentions in
  passing), exactly as written here: {labels}. Jobs, companies, technology and general money topics = Indian economy.
- labels: 3-5 labels. Section labels first where they fit: {labels}. Then 1-2 specific ones (1-3 words).
- image_queries: 3 generic stock-photo searches (2-4 words, no company, regulator or person names).
- image_alt: max 120 characters.
Use only what the article says: no new facts, figures, names or opinions, and no invented terms.
Return ONLY JSON: {{"synopsis": "", "key_points": ["", "", ""], "description": "", "slug_words": "", "section": "", "labels": [""],
"image_queries": ["", "", ""], "image_alt": ""}}
"""


def fetch(aid):
    """The article kept by the Cloudflare relay: {"text", "photo", "chat"}, or None."""
    try:
        r = requests.get(f"{tip.WORKER}/article", params={"id": aid}, headers={"X-Key": tip._key()}, timeout=30)
        return r.json() if r.ok else None
    except Exception as e:
        log(f"own: article not readable ({e})")
        return None


def parse(text):
    """(title, byline name, body). Title = first line (a 'Title:' or '#' prefix is dropped); a 'By: name' line
    anywhere in the first three or the last line chooses the byline."""
    lines = [l.rstrip() for l in (text or "").replace("\r", "").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return "", "", ""
    title = re.sub(r"^\s*(?:title\s*[:\-–]\s*|#+\s*)", "", re.sub(r"</?[bi]>", "", lines.pop(0)), flags=re.I).strip()
    title = re.sub(r"(?<!\.)\.$", "", title)  # a headline has no full stop at the end
    by = ""
    idx = [i for i, l in enumerate(lines) if l.strip()]
    for i in idx[:3] + idx[-1:]:
        m = BY.match(re.sub(r"</?[bi]>", "", lines[i]))
        if m:
            by = m.group(1).strip(" .")
            lines[i] = ""
            break
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return title, by, body


def _words(s):
    return len(re.sub(r"<[^>]+>|\]\([^)]*\)|[\[\]]", " ", s or "").split())


def build_topic(url):
    """The topic for the run, None when the article cannot be read, or {"too_short": n}."""
    aid = url.split(":", 1)[1].strip()
    a = fetch(aid)
    if not a or not a.get("text"):
        return None
    title, by, body = parse(a["text"])
    n = _words(body)
    if not title or n < MIN_WORDS:
        return {"too_short": n}
    log(f"own: article '{title}' ({n} words){' by ' + by if by else ''}")
    return {"headline": title, "own": True, "own_title": title, "own_body": body, "own_by": by,
            "score": 99.0, "outlets": ["ICC BizNews"], "official": False, "trend": False, "items": [],
            "preset_sources": [], "relevance": 1, "freshest_hours": 0, "demand": 0, "signals": [],
            "section": section_of(title + " " + body), "level": 2, "crowded": False, "source_url": url,
            "trigger": "tip"}


# ---------- the owner's text -> page blocks (word for word) ----------
S_SUB = "margin:1.5em 0 .4em;font-size:1.12em;line-height:1.4;font-weight:700"
S_BOX = ("margin:0 0 1.3em;padding:14px 18px;background:#f7f8fa;border:1px solid #e2e8f0;border-left:4px solid #0b1f3a;"
         "border-radius:0 6px 6px 0;line-height:1.7")
S_CODE = "font-family:Consolas,Menlo,monospace;font-size:.92em;word-break:break-all"
BULLET = re.compile(r"^\s*[•●▪◦*\-–—]\s+(.+)$")
NUMBER = re.compile(r"^\s*(\d{1,2})[.)]\s+(.+)$")


def _bare(s):
    return re.sub(r"</?[bi]>", "", LINK.sub(r"\1", s)).strip()


def blocks(body):
    """[(kind, value)] in the owner's order: h2 text, h3 text, p text, ul [items], ol [(number, item)], box text."""
    lines = [l.strip() for l in body.split("\n") if l.strip()]

    def ends(s):
        return _bare(s).rstrip("”\"’')")[-1:]

    def is_head(i):
        l = lines[i]
        if re.match(r"^#{1,4}\s+\S", l):
            return True
        b = _bare(l)
        if i + 1 >= len(lines) or BULLET.match(l) or NUMBER.match(l) or len(b.split()) > 12 or "http" in b:
            return False
        if i and ends(lines[i - 1]) == ":" :
            return False                          # "Copy this:" + a short line is not a heading
        whole_bold = bool(re.fullmatch(r"<b>.+</b>", l))
        nxt = lines[i + 1]
        longer = (len(_bare(nxt).split()) > len(b.split()) or ends(nxt) in ".:" or BULLET.match(nxt)
                  or NUMBER.match(nxt))
        return ends(l) not in ".!:;," and (whole_bold or bool(longer))

    out, i = [], 0
    while i < len(lines):
        l = lines[i]
        n = NUMBER.match(l)
        if BULLET.match(l):
            items = []
            while i < len(lines) and BULLET.match(lines[i]):
                items.append(BULLET.match(lines[i]).group(1))
                i += 1
            out.append(("ul", items))
            continue
        if n:
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if nxt and not NUMBER.match(nxt) and len(_bare(l).split()) <= 16 and not BULLET.match(nxt):
                out.append(("h3", l))             # "1. Did the share change?" with its text on the next line
                i += 1
                continue
            items = []
            while i < len(lines) and NUMBER.match(lines[i]):
                items.append(NUMBER.match(lines[i]).groups())
                i += 1
            out.append(("ol", items))
            continue
        if is_head(i):
            out.append(("h2", re.sub(r"^#{1,4}\s+", "", l)))
        elif out and out[-1][0] == "p" and re.match(r"(copy|paste|try|use) (this|these|the)\b.*:$", _bare(out[-1][1]), re.I):
            out.append(("box", l))                # a prompt or template to copy
        else:
            out.append(("p", l))
        i += 1
    return out


def _inline(s):
    """Owner's text -> safe HTML: bold, italic and links kept; a bare web address in small fixed type."""
    keep = []

    def put(x):
        keep.append(x)
        return f"\x00{len(keep) - 1}\x00"
    s = LINK.sub(lambda m: put(f'<a href="{H.escape(m.group(2))}" target="_blank" rel="noopener">{H.escape(_bare(m.group(1)))}</a>'), s)
    s = re.sub(r"</?[bi]>", lambda m: put(m.group(0)), s)
    s = re.sub(r"https?://[^\s<\x00]+", lambda m: put(f'<span style="{S_CODE}">{H.escape(m.group(0))}</span>'), s)
    s = H.escape(s, quote=False)
    return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], s)


def _html(kind, v):
    li = 'style="margin:0 0 .5em"'
    if kind == "h3":
        return f'<h3 style="{S_SUB}">{_inline(v)}</h3>'
    if kind == "box":
        return f'<div style="{S_BOX}">{_inline(v)}</div>'
    if kind == "ul":
        return ('<ul style="margin:0 0 1.2em 1.4em;padding:0;line-height:1.7">'
                + "".join(f"<li {li}>{_inline(x)}</li>" for x in v) + "</ul>")
    return (f'<ol start="{int(v[0][0])}" style="margin:0 0 1.2em 1.4em;padding:0;line-height:1.7">'
            + "".join(f"<li {li}>{_inline(x)}</li>" for _, x in v) + "</ol>")


def lay_out(body):
    """(lead, sections, held): the builder's shape. Everything that is not a plain paragraph or an h2 is held back
    as a placeholder the builder leaves alone, and put in by links() after the page is built."""
    held, lead, sections = [], "", []

    def hold(x):
        held.append(x)
        return f"⟦B{len(held) - 1}⟧"
    for kind, v in blocks(body):
        if kind == "h2":
            sections.append({"heading": _bare(v), "paragraphs": [], "bullets": []})
            continue
        if kind == "p":
            special = LINK.search(v) or "http" in v
            text = hold(f'<p style="margin:0 0 1.15em;line-height:1.75">{_inline(v)}</p>') if special else v
        else:
            text = hold(_html(kind, v))
        if not lead and not sections:
            lead = text
        elif not sections:                       # more opening paragraphs before the first heading
            sections.append({"heading": "", "paragraphs": [text], "bullets": []})
        else:
            sections[-1]["paragraphs"].append(text)
    return lead, sections, held


def _glossary(block, terms, used, room):
    """Glossary links in a held paragraph or list (not in sub-headings or text to copy). Only links are added."""
    from .builder import link_one
    if not room or not terms or not re.match(r"<(p|ul|ol)\b", block):
        return block, 0
    n = 0
    parts = re.split(r"(?=<li\b)", block)
    for i, x in enumerate(parts):
        if n < room:
            parts[i], added = link_one(x, terms, used)
            n += added
    return "".join(parts), n


def links(html, story, terms=()):
    """Puts the held blocks in, and drops the empty heading above opening paragraphs."""
    used = {u for u in re.findall(r'<a href="([^"]+)"', html + "".join(story.get("_held") or []))}
    room = MAX_GLOSSARY - len(used & {t[1] for t in terms})
    from .builder import fitting
    terms = fitting(terms, re.sub(r"<[^>]+>", " ", html + " ".join(story.get("_held") or [])))
    html = re.sub(r"<h2[^>]*>\s*</h2>\n?", "", html)
    for i, block in enumerate(story.get("_held") or []):
        block, n = _glossary(block, terms, used, max(0, room))
        room -= n
        mark = f"⟦B{i}⟧"
        html = re.sub(rf"<p[^>]*>{re.escape(mark)}</p>", lambda m: block, html)
        html = html.replace(mark, block)
    if story.get("_own_note"):                   # the owner wrote his own "not advice" line
        html = html.replace(" This article is for information only and is not investment advice.", "")
    return html


# ---------- the short texts around the article ----------
def _sentences(s, n):
    return " ".join(re.split(r"(?<=[.!?])\s+", _bare(s))[:n]).strip()


def _extras(title, body, section):
    opening = " ".join(l for l in body.split("\n") if l.strip())
    desc = _sentences(opening, 2)
    if len(desc) > 150:
        desc = desc[:147].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    base = {"synopsis": _sentences(opening, 2)[:320], "key_points": [], "description": desc,
            "slug_words": " ".join(slugify(title, 6).split("-")), "labels": [section], "image_queries": [],
            "image_alt": title[:120]}
    try:
        from .writer import ask_json
        out = ask_json(EXTRAS.format(today=f"{now_ist():%d %B %Y}", title=title, body=body,
                                     labels=", ".join(config.SECTION_LABELS)), budget=90)
    except Exception as e:
        log(f"own: AI summary not available ({e}); the article's own first lines are used")
        return base
    have = gates._source_numbers([{"text": title + "\n" + body}])

    def fine(x):
        return isinstance(x, str) and x.strip() and all(gates.known(n, have) for n in gates._nums(x))
    for k in ("synopsis", "description", "image_alt"):
        if fine(out.get(k)):
            base[k] = _bare(out[k])
    if out.get("section") in config.SECTION_LABELS:
        base["section"] = out["section"]
    base["key_points"] = [_bare(k) for k in (out.get("key_points") or []) if fine(k)][:4]
    if isinstance(out.get("slug_words"), str) and out["slug_words"].strip():
        base["slug_words"] = out["slug_words"]
    for k in ("labels", "image_queries"):
        if isinstance(out.get(k), list) and out[k]:
            base[k] = [str(x) for x in out[k] if str(x).strip()]
    return base


def make_story(topic):
    """(story, sources) for the owner's article. Always succeeds: the text needs no AI."""
    title, body, section = topic["own_title"], topic["own_body"], topic["section"]
    lead, sections, held = lay_out(body)
    last = _bare([l for l in body.split("\n") if l.strip()][-1])
    extras = _extras(title, body, section)
    topic["section"] = section = extras.pop("section", section)  # decides the label and the default byline
    story = {**extras, "titles": [title], "best_title_index": 0, "lead": lead,
             "sections": sections, "what_it_means": "", "faq": [], "image_caption": "", "glossary_terms": [],
             "comparison_table": None, "hide_sources": True, "own": True, "tip": True, "model": "own", "_held": held,
             "_own_note": len(last.split()) <= 25 and re.search(r"\b(investment|financial) advice\b", last, re.I) is not None}
    sources = [{"outlet": "ICC BizNews", "title": title, "url": "", "official": False, "text": title + "\n" + body}]
    log(f"own: formatted word for word ({len(sections)} sections, {len(held)} lists/boxes)")
    return story, sources


def member(by, section):
    """The byline: the team member named in 'By:' (first name is enough), else the section's editor."""
    from . import team
    if by:
        low = by.lower().strip()
        for m in team.TEAM:
            if m["name"].lower() == low or m["name"].split()[0].lower() == low.split()[0]:
                return m
        return {"slug": "", "name": by, "title": "ICC BizNews", "sections": []}
    return team.reviewer_for(section, [])
