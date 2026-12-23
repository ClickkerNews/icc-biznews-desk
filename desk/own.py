"""The owner's own article (23 Dec 2026): written in Telegram with /write … /done, kept by the Cloudflare relay, and
turned here into an ICC BizNews story: summary, key points, headings, FAQ, labels, search description, cover, byline.

The owner's words and facts are kept. The AI only formats (spelling, grammar, house style, headings) and every check
compares the result with the owner's own text: no number, name or claim may appear that the owner did not write, and
no paragraph may go missing. If the AI fails those checks twice (or is down), a plain formatter is used instead, which
only splits the text into lead, sections and summary. Links written in Telegram ([text](url)) stay links.
"""
import html as H
import re

import requests

from . import config, gates, tip
from .topics import STOCK_TIPS, section_of
from .util import log, now_ist, slugify

LINK = re.compile(r"\[([^\[\]\n]{1,200})\]\((https?://[^\s)]+)\)")
BY = re.compile(r"^\s*(?:by|byline|written by)\s*[:\-–]\s*(.{2,60}?)\s*$", re.I)
MIN_WORDS = 80

PROMPT = """You are the copy editor of ICC BizNews (iccbiznews.com), an Indian BFSI news site. The editor has WRITTEN
this article himself. Your ONLY job is to format it for the site. Today is {today}.

TITLE: {title}

ARTICLE:
{body}

RULES
- Keep the editor's words, facts, numbers, names, quotes, links and order. Fix only spelling, grammar and
  punctuation, and house style: "Rs" or "₹", "crore"/"lakh", dates written like "23 December 2026".
- NEVER add a fact, number, name, date, quote or claim that is not in the ARTICLE, and never drop one.
- Keep links written as [text](url) exactly as they are, and keep <b> and <i> tags.
- lead: the article's first paragraph. sections: everything after it, in the same order, in 2-5 sections. Keep
  the editor's own headings if he wrote any (short lines that read like headings); otherwise add short,
  searchable headings. Every paragraph of the ARTICLE must appear, whole, in lead or sections.
- synopsis: 2 sentences summing up the article, with its facts only.
- key_points: 3-4 bullets (max 20 words each) taken from the article.
- what_it_means: "" unless the article itself says what it means for readers (then put that part here).
- faq: 2-3 questions a reader would search for, answered ONLY with facts from the article; [] if none fit.
- titles: first the editor's TITLE (spelling fixed only), then 4 alternatives of 55-75 characters.
  best_title_index: 0.
- description: one sentence, 120-150 characters. slug_words: 4-6 lowercase URL words.
- labels: 3-5 labels. Section labels first where they fit: {labels}. Then 1-2 specific ones (company, regulator,
  product), 1-3 words each.
- image_queries: 3 generic stock-photo searches (2-4 words, no company, regulator or person names).
- image_alt (max 125 characters), image_caption (one line about the subject: no numbers, no names of people).
- glossary_terms: BFSI terms used in the article.

Return ONLY JSON in exactly this shape:
{{"titles": ["", "", "", "", ""], "best_title_index": 0, "description": "", "slug_words": "", "labels": [""],
  "synopsis": "", "lead": "", "sections": [{{"heading": "", "paragraphs": [""], "bullets": []}}],
  "what_it_means": "", "faq": [{{"q": "", "a": ""}}], "key_points": ["", "", ""], "image_queries": ["", "", ""],
  "image_alt": "", "image_caption": "", "glossary_terms": [""], "comparison_table": null}}
"""

FIX = """The formatted version below breaks these rules. Fix ONLY these problems and return the whole JSON again in the
same shape. The editor's ARTICLE is the only allowed content.

PROBLEMS
{problems}

FORMATTED VERSION
{draft}

ARTICLE (title: {title})
{body}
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


# ---------- checks: the formatted story against the owner's text ----------
def _body_text(story):
    parts = [story.get("lead", "")]
    for s in story.get("sections", []):
        parts += s.get("paragraphs", []) + s.get("bullets", [])
    parts.append(story.get("what_it_means", ""))
    return "\n".join(p for p in parts if isinstance(p, str))


def problems(story, title, body):
    src = [{"text": title + "\n" + body}]
    out = []
    have = gates._source_numbers(src)
    text = gates.story_text(story) + " " + " ".join(t for t in story.get("titles", [])[:1]) + " " + \
        story.get("description", "")
    extra = sorted({n for n in gates._nums(LINK.sub(r"\1", text)) if not gates.known(n, have)})
    if extra:
        out.append("numbers that are not in the ARTICLE (remove them): " + ", ".join(extra[:8]))
    made_up = gates.invented(story, src)
    if made_up:
        out.append("claims not in the ARTICLE (delete them): " + "; ".join(f'"{x}"' for x in made_up))
    if _words(_body_text(story)) < 0.85 * _words(body):
        out.append("part of the ARTICLE is missing from lead/sections: every paragraph must appear, whole")
    if not story.get("sections") and not story.get("lead"):
        out.append("lead and sections are empty")
    if not 100 <= len(story.get("description", "")) <= 165:
        out.append(f"description length {len(story.get('description', ''))} (want 120-150)")
    return out


# ---------- the plain formatter (no AI) ----------
def _sentences(s, n):
    parts = re.split(r"(?<=[.!?])\s+", LINK.sub(r"\1", re.sub(r"</?[bi]>", "", s)).strip())
    return " ".join(parts[:n]).strip()


def plain(title, body, section):
    def is_head(p):
        p2 = re.sub(r"^#+\s*|</?b>", "", p).strip()
        return 0 < len(p2.split()) <= 12 and not re.search(r"[.!?:;,]$", p2)

    items = []  # ("h", heading) or ("p", paragraph), in order
    blocks = [b for b in re.split(r"\n\s*\n", body) if b.strip()]
    if len(blocks) == 1:  # one block of lines: every line is a paragraph
        blocks = [l for l in body.split("\n") if l.strip()]
    for b in blocks:
        lines = [l.strip() for l in b.split("\n") if l.strip()]
        if len(lines) > 1 and is_head(lines[0]):  # "How to connect\nIn Claude, ..." = heading + paragraph
            items.append(("h", lines.pop(0)))
        text = " ".join(lines)
        items.append(("h" if is_head(text) else "p", text))
    lead, sections, cur = "", [], None
    for i, (kind, text) in enumerate(items):
        if kind == "h" and i + 1 < len(items):
            cur = {"heading": re.sub(r"^#+\s*|</?b>", "", text).strip(), "paragraphs": [], "bullets": []}
            sections.append(cur)
        elif not lead and not sections:
            lead = text
        else:
            if cur is None:
                cur = {"heading": "The details", "paragraphs": [], "bullets": []}
                sections.append(cur)
            cur["paragraphs"].append(text)
    desc = _sentences(lead or body, 1)
    if len(desc) > 160:
        desc = desc[:157].rsplit(" ", 1)[0] + "…"
    return {"titles": [title], "best_title_index": 0, "description": desc, "slug_words": " ".join(slugify(title, 6).split("-")),
            "labels": [section], "synopsis": _sentences(lead or body, 2)[:320], "lead": lead,
            "sections": [s for s in sections if s["paragraphs"]], "what_it_means": "", "faq": [], "key_points": [],
            "image_queries": [], "image_alt": title[:125], "image_caption": "", "glossary_terms": [],
            "comparison_table": None, "model": "plain"}


# ---------- links: kept through formatting ----------
def _stash(story):
    """[text](url) in the body -> placeholders the builder leaves alone; plain text in summary, points and FAQ."""
    links = []

    def sub(m):
        links.append((m.group(1), m.group(2)))
        return f"⟦L{len(links) - 1}⟧"
    for k in ("lead", "what_it_means"):
        story[k] = LINK.sub(sub, story.get(k) or "")
    for s in story.get("sections", []):
        s["paragraphs"] = [LINK.sub(sub, p) for p in s.get("paragraphs", []) if isinstance(p, str)]
        s["bullets"] = [LINK.sub(sub, b) for b in s.get("bullets", []) if isinstance(b, str)]
    for k in ("synopsis", "description", "image_caption", "image_alt"):
        story[k] = LINK.sub(r"\1", story.get(k) or "")
    story["key_points"] = [LINK.sub(r"\1", k) for k in story.get("key_points") or [] if isinstance(k, str)]
    for f in story.get("faq") or []:
        f["a"] = LINK.sub(r"\1", f.get("a", ""))
    story["titles"] = [LINK.sub(r"\1", t) for t in story.get("titles") or []]
    story["_links"] = links
    return story


def links(html, story):
    for i, (t, u) in enumerate(story.get("_links") or []):
        html = html.replace(f"⟦L{i}⟧", f'<a href="{H.escape(u)}" target="_blank" rel="noopener">{H.escape(t)}</a>')
    return html


def make_story(topic):
    """(story, sources) for the owner's article. Never None: the plain formatter is the fallback."""
    from .writer import ask_json
    title, body, section = topic["own_title"], topic["own_body"], topic["section"]
    story = None
    try:
        story = ask_json(PROMPT.format(today=f"{now_ist():%d %B %Y}", title=title, body=body,
                                       labels=", ".join(config.SECTION_LABELS)))
        for rnd in range(2):
            p = problems(story, title, body)
            if not p:
                break
            log(f"own: fixing (round {rnd + 1}): {p}")
            if rnd == 1:
                story = None
                break
            import json
            keep = {k: v for k, v in story.items() if k != "model"}
            story = ask_json(FIX.format(problems="\n".join("- " + x for x in p), title=title, body=body,
                                        draft=json.dumps(keep, ensure_ascii=False)))
    except Exception as e:
        log(f"own: AI formatting failed ({e})")
        story = None
    if not story or problems(story, title, body):
        log("own: plain formatting (the AI version did not match the article)")
        story = plain(title, body, section)
    if isinstance(story.get("titles"), list) and story["titles"]:
        story["titles"][0] = title  # the owner's title stays the headline
    else:
        story["titles"] = [title]
    story["best_title_index"] = 0
    story["hide_sources"] = True
    if STOCK_TIPS.search(title + " " + body):
        story["warn"] = "it reads like a buy/sell stock tip (SEBI and AdSense risk): check it, then tap Publish now"
    story = _stash(story)
    sources = [{"outlet": "ICC BizNews", "title": title, "url": "", "official": False, "text": title + "\n" + body}]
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
