"""Regulatory Radar: one evening round-up of the day's official actions (RBI, SEBI, PIB Finance).

Weekdays, in the 21:00 slot (the 23:00 run tries again if 21:00 could not). Needs at least 3 real items, so a
quiet day gets a normal story instead of a thin post. Each item: what happened, who is affected, why it
matters, and a link to the official release. Same number and copying checks as every story.
"""
import html as H
import re

from . import config, gates, team
from .research import fetch_text
from .util import log, now_ist, slugify

MIN_ITEMS, MAX_ITEMS = 3, 8
NOISE = re.compile(r"money market operations|auction|treasury bills?|t-bills?|weekly statistical|reserve money|"
                   r"cut-?off|underwriting|state government securities|variable rate (reverse )?repo|vrrr?\b|"
                   r"tender|recruitment|vacanc|walk-in|empanelment|lending rates of scheduled|"
                   r"overall liquidity|appeal no|filed by|informal guidance|\brti\b|floating rate bond|rate of interest on government|sovereign gold bond|government stock|g-sec|sovereign gold bond.*(price|redemption)|"
                   r"directions under section 35a.*(extend|extension)|minister|meeting with|visits?\b", re.I)

PROMPT = """You are the regulation editor of ICC BizNews (iccbiznews.com), an Indian BFSI news site.
Write tonight's "Regulatory Radar": a round-up of today's official actions by Indian regulators.

For EACH item below write, in your own words and using ONLY that item's text:
- heading: what happened, 6-12 words, plain (e.g. "RBI fines three co-operative banks for KYC lapses")
- what: 2-3 sentences: the action, who issued it, the key figures
- who: one sentence: who is affected (banks, NBFCs, investors, borrowers, policyholders ...)
- why: one sentence: why it matters, without speculation beyond the text
Skip an item (leave it out) if its text says nothing useful.

Also write:
- highlights: 3-6 words naming the two biggest items, for the headline (e.g. "RBI fines 3 banks, SEBI eases IPO rules")
- description: one sentence, 120-150 characters
- synopsis: 2 sentences summing up the day
- lead: one paragraph introducing the day's actions
- key_points: 3 short bullets (max 18 words each)
- image_caption: one line, max 100 characters, no numbers, no names of people (the picture shows no one)

RULES: never invent numbers, names or dates; every number must be in that item's text; Indian English, "Rs",
"crore"/"lakh"; no hype; not investment advice.

Return ONLY JSON:
{{"highlights": "", "description": "", "synopsis": "", "lead": "", "key_points": ["", "", ""],
  "image_caption": "", "items": [{{"index": 0, "heading": "", "what": "", "who": "", "why": ""}}]}}

ITEMS
{items}
"""


def _candidates():
    from .topics import collect_items, relevance
    now = now_ist()
    since_midnight = now.hour + now.minute / 60 + 0.5
    seen, out = set(), []
    for i in sorted(collect_items(max_age=since_midnight), key=lambda x: x["age"]):
        if not i.get("official") or not i.get("link") or NOISE.search(i["title"]):
            continue
        if i["outlet"].startswith("RBI") and i.get("released") != f"{now:%Y-%m-%d}":
            continue  # RBI: only items dated today on RBI's own lists (its RSS re-dates older circulars)
        if i["outlet"].startswith("PIB") and relevance(i["title"]) <= 0:
            continue
        key = re.sub(r"[^a-z0-9]", "", i["title"].lower())[:60]
        if key in seen or i["link"] in seen:
            continue
        seen.update({key, i["link"]})
        out.append(i)
    from .topics import LEVEL1
    out.sort(key=lambda i: (not LEVEL1.search(i["title"]), -relevance(i["title"])))
    return out


def _regulator(outlet):
    for r in ("RBI", "SEBI", "IRDAI", "NPCI", "PIB"):
        if outlet.upper().startswith(r):
            return "Finance Ministry" if r == "PIB" else r
    return outlet


def _long_enough(problem):
    """A round-up of short items may be shorter than a story: 220 words is enough (never pad it)."""
    m = re.match(r"story too short \((\d+) words\)", problem)
    return bool(m) and int(m.group(1)) >= 220


def _cover(title, synopsis, now):
    """A stored picture only when the photo editor passes it, else the headline cover (25 Dec 2026)."""
    from . import cover, images
    try:
        c = cover.library_cover(title + " regulator circular compliance", synopsis, "Regulatory Compliance", ()) \
            or cover.headline_cover(title, "Regulatory Compliance")
        pic = c.pop("img")
        c["hosted_url"] = images.host(cover._jpeg(cover._marked(pic, c)), f"{now:%Y/%m}/regulatory-radar-{now:%d%H%M}.jpg") \
            or c.get("hosted_url")
        return c if c.get("hosted_url") else None
    except Exception as e:
        log(f"regulatory radar: cover failed ({e})")
        return None


def build(history, posts, terms, draft_mode):
    """Writes and publishes the day's Regulatory Radar. Returns (entry, story, sources) or None."""
    from . import google, library, writer
    from .builder import build_html, related
    now = now_ist()
    cands = _candidates()
    log(f"regulatory radar: {len(cands)} official items today")
    if len(cands) < MIN_ITEMS:
        log("regulatory radar: fewer than 3 items today, skipped")
        return None
    sources = []
    for it in cands:
        if len(sources) >= MAX_ITEMS:
            break
        text = fetch_text(it["link"])
        if len(text) < 200:
            continue
        sources.append({"outlet": _regulator(it["outlet"]), "title": it["title"], "url": it["link"],
                        "official": True, "text": text[:3000]})
    if len(sources) < MIN_ITEMS:
        log("regulatory radar: fewer than 3 readable items, skipped")
        return None
    items_txt = "\n\n".join(f"[{n}] {s['outlet']} | {s['title']}\n{s['text']}" for n, s in enumerate(sources))
    out = writer.ask_json(PROMPT.format(items=items_txt), budget=180)
    items = [x for x in out.get("items", []) if isinstance(x, dict) and isinstance(x.get("index"), int)
             and 0 <= x["index"] < len(sources) and x.get("heading") and x.get("what")]
    if len(items) < MIN_ITEMS:
        log("regulatory radar: the writer kept fewer than 3 items, skipped")
        return None
    title = f"Regulatory Radar, {now.day} {now:%b}: {(out.get('highlights') or '').strip()}".strip(": ")
    if len(title) > 85:
        title = title[:85].rsplit(" ", 1)[0]
    used = []
    sections = []
    for x in items:
        s = sources[x["index"]]
        used.append(s)
        sections.append({"heading": f"{s['outlet']}: {x['heading']}",
                         "paragraphs": [x["what"], f"<strong>Who is affected:</strong> {x.get('who', '')}",
                                        f"<strong>Why it matters:</strong> {x.get('why', '')}",
                                        f"RADARLINK{len(used) - 1}"], "bullets": []})
    story = {"titles": [title], "best_title_index": 0, "description": out.get("description", ""),
             "synopsis": out.get("synopsis", ""), "lead": out.get("lead", ""), "sections": sections,
             "what_it_means": "", "faq": [], "key_points": out.get("key_points") or [],
             "image_caption": out.get("image_caption", ""), "image_alt": f"Regulatory Radar {now:%d %B %Y}",
             "model": out.get("model")}
    for rnd in range(2):
        problems = [p for p in gates.check(story, used, [], image_ok=True)
                    if not p.startswith("title length") and not _long_enough(p)]
        if not problems:
            break
        if rnd == 1:
            log(f"regulatory radar: could not fix {problems}; skipped")
            return None
        log(f"regulatory radar: fixing {problems}")
        fixed = writer.revise(story, problems, used)
        fixed["titles"], fixed["best_title_index"] = [title], 0
        for n, sec in enumerate(fixed.get("sections", [])):
            paras = [p for p in sec.get("paragraphs", []) if "RADARLINK" not in p]
            sec["paragraphs"] = paras + [f"RADARLINK{n}"]
        story = fixed
    image = _cover(title, story["synopsis"], now)
    member = next(m for m in team.TEAM if m["slug"] == team.EDITOR)
    labels = ["Regulatory Compliance", "Regulatory Radar"] + sorted({s["outlet"] for s in used
                                                                     if s["outlet"] in ("RBI", "SEBI")})
    html = build_html(story, used, image, terms, related(title, labels, posts, k=3), f"{now:%d %B %Y}",
                      reviewer_html=team.byline(member))

    def link(m):
        n = int(m.group(1))
        if n >= len(used):
            return ""
        s = used[n]
        return (f'<p><a href="{H.escape(s["url"])}" rel="nofollow noopener" target="_blank">Read the official '
                f'release ({H.escape(s["outlet"])})</a></p>')
    html = re.sub(r"<p[^>]*>\s*RADARLINK(\d+)\s*</p>", link, html)
    slug_words = f"regulatory radar {now.day} {now:%B %Y}".lower()
    post = google.publish_post(title, slug_words, html, labels, draft_mode)
    if image and image.get("library"):
        library.remember(image["library"], post.get("id"))
    entry = {"kind": "story", "radar": True, "topic": "Regulatory Radar", "title": title,
             "status": "draft" if draft_mode else "live", "url": post.get("url"), "post_id": post.get("id"),
             "edit_url": f"https://www.blogger.com/blog/post/edit/{config.BLOG_ID}/{post.get('id')}",
             "labels": labels, "section": "Regulatory Compliance", "score": 0, "outlets": [s["outlet"] for s in used],
             "official": True, "trend": False, "signals": [], "time": now.isoformat(),
             "image": image and image.get("hosted_url"), "image_library": image and image.get("library"),
             "model": story.get("model"), "description": story.get("description"), "reviewer": member["name"],
             "trigger": "radar", "level": 2, "source_urls": [s["url"] for s in used]}
    log(f"{entry['status'].upper()}: {title} -> {entry['url']} ({slugify(slug_words, 8)})")
    return entry, story, used, member, image


def done_today(history):
    d = f"{now_ist():%Y-%m-%d}"
    return any(h.get("radar") and h.get("status") == "live" and h.get("time", "").startswith(d) for h in history)
