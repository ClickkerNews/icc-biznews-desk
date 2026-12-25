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

LINK = re.compile(r"\[([^\[\]\n]{1,200})\]\((https?://(?:[^\s()]|\([^\s()]*\))+)\)")   # also .../Green_Line_(Mumbai)
BY = re.compile(r"^\s*(?:by|byline|written by)\s*[:\-–]\s*(.{2,60}?)\s*$", re.I)
PHOTO_BY = re.compile(r"\b(?:pic(?:ture)?|photo|image)\s*(?:source|credits?|courtesy|by)\s*[:\-–]\s*((?:[^\s]+ ?){1,6})$", re.I | re.M)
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


TAGS = r"</?(?:[bi]|code)>"


def _markdown(s):
    """**bold**, *italic* and `code` typed as signs (an article copied from an AI chat) -> the tags Telegram's own
    formatting becomes. Only the signs change, never a word."""
    s = re.sub(r"\*\*(?=\S)([^*\n]+?)(?<=\S)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])", r"<i>\1</i>", s)
    return re.sub(r"(?<!`)`([^`\n]+)`(?!`)", r"<code>\1</code>", s)


def parse(text):
    """(title, byline name, body). Title = first line (a 'Title:' or '#' prefix is dropped); a 'By: name' line
    anywhere in the first three or the last line chooses the byline."""
    lines = [l.rstrip() for l in (text or "").replace("\r", "").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return "", "", ""
    title = re.sub(r"^\s*(?:title\s*[:\-–]\s*|#+\s*)", "", re.sub(TAGS, "", _markdown(lines.pop(0))), flags=re.I).strip()
    title = re.sub(r"(?<!\.)\.$", "", title)  # a headline has no full stop at the end
    by = ""
    idx = [i for i, l in enumerate(lines) if l.strip()]
    for i in idx[:3] + idx[-1:]:
        m = BY.match(re.sub(TAGS, "", lines[i]))
        if m:
            by = m.group(1).strip(" .")
            lines[i] = ""
            break
    body = _markdown(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n"))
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
    return re.sub(TAGS, "", LINK.sub(r"\1", s)).strip()


# ---------- tables (25 Dec 2026): Telegram turns a pasted table into lines with two spaces or a tab between the cells
def _cells(line):
    """The cells of a line that looks like a table row, else []."""
    l = line.strip()
    if l.startswith("|") and l.count("|") >= 3:
        return [c.strip() for c in l.strip("|").split("|")]
    if "\t" in line.strip(" "):
        out = [c.strip() for c in line.strip(" ").rstrip().split("\t")]
        if sum(1 for c in out if c) < 2:
            return []
    else:
        out = [c.strip() for c in re.split(r" {2,}", l)]
        if not all(out) or any(len(_bare(c).split()) > 30 for c in out):
            return []
    if re.fullmatch(r"\d{1,2}[.)]|[•●▪◦*\-–—>]|#+", _bare(out[0])):
        return []                                 # "1.  text" and "•  text" are list points
    if any(len(_bare(c).split()) >= 4 and re.search(r"[.!?][\"”’)]?$", _bare(c)) for c in out[:-1]):
        return []                                 # two spaces after a full stop: ordinary writing
    return out if len(out) >= 2 else []


def _whole(cell):
    """A cell whose bold or italic started in another cell: its loose tags are dropped."""
    for t in ("b", "i", "code"):
        if cell.count(f"<{t}>") != cell.count(f"</{t}>"):
            cell = re.sub(rf"</?{t}>", "", cell)
    return cell


def _table(lines, i):
    """(rows, lines used) for a table starting at line i, or None. A table = 3+ rows, or 2 rows of 3+ cells."""
    rows, j = [], i
    while j < len(lines):
        c = _cells(lines[j])
        if not c:
            break
        if re.fullmatch(r"[\s|:\-–—]+", lines[j]):    # the |---|---| line
            j += 1
            continue
        if rows and abs(len(c) - max(len(r) for r in rows)) > 1:
            break
        rows.append(c)
        j += 1
    wide = max((len(r) for r in rows), default=0)
    if len(rows) < 2 or (len(rows) == 2 and wide < 3) or wide > 8:
        return None
    if len(rows[0]) == wide - 1:                  # an empty corner cell is lost when the text is pasted
        rows[0] = [""] + rows[0]
    return [[_whole(c) for c in r] + [""] * (wide - len(r)) for r in rows], j - i


# ---------- tables with every cell on its own line (25 Dec 2026): what Telegram sends when a formatted page is pasted
VALUE = re.compile(r"^[~<>≈+\-−–(]*\s*(?:₹|\$|€|£|¥|US\$|Rs\.?)?\s*\d|^(?:nil|none|n/?a|[-−–—]|yes|no|(?:about|up to|over|under|at least)\b.*\d.*)$|"
                   r"^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d", re.I)


SPAN = re.compile(r"^(?:(?:after|in|within|under|over|up to|about)\s+)?\d+(?:\s*(?:[-–—]|to)\s*\d+)?\+?\s*(?:day|week|month|year|hour|minute)s?\b", re.I)


def _sort(cell):
    """What a table cell holds: money, percent, time, number, blank or text. One column holds one sort."""
    b = re.sub(r"^\d{1,2}[.)]\s+", "", _bare(cell))
    if re.fullmatch(r"nil|none|n/?a|[-−–—]", b, re.I):
        return "blank"
    if SPAN.match(b):
        return "time"
    if not VALUE.search(b):
        return "text"
    return "percent" if re.search(r"%|per ?cent", b, re.I) else "money" if re.search(r"[₹$€£¥]|\bRs\b", b) else "number"


def _same(cells):
    """How far the cells of a column agree (1 = all one sort); blanks fit anywhere."""
    known = [c for c in cells if c != "blank"]
    return (max(known.count(c) for c in set(known)) + len(cells) - len(known)) / len(cells) if known else 1


def _short(line):
    """A line that can be a table cell: a few words, no sentence, no list or quote sign."""
    b = _bare(line)
    return bool(b) and len(b) <= 70 and len(b.split()) <= 11 and not re.search(r"[.!?:;]$", b) \
        and not re.match(r"[>#|`]|```", line.strip()) and not re.match(r"\s*[•●▪◦*]\s", line)


def _bold(line):
    return bool(re.fullmatch(r"\s*<b>(?:(?!</b>).)+</b>\s*", line))


def _stacked(lines, i):
    """(heading or None, rows, lines used) when the short lines from line i on hold a table with one cell a line.
    The whole block is read at once: a heading perhaps, the header cells, complete rows, then perhaps the next
    heading. Every number of columns is tried and the one whose columns agree best wins: the same kind of value and
    the same bold or plain type all the way down."""
    j = i
    while j < len(lines) and _short(lines[j]):
        j += 1
    run = lines[i:j]
    if len(run) < 6:
        return None
    bold = [_bold(x) for x in run]
    counts = [int(m.group(1)) if (m := NUMBER.match(_bare(x))) else 0 for x in run]
    value = [bool(VALUE.search(re.sub(r"^\d{1,2}[.)]\s+", "", _bare(x)))) for x in run]
    sort = [_sort(x) for x in run]
    lead = next((k for k, x in enumerate(bold) if not x), len(bold))      # bold lines the block opens with
    rich = lead >= 2                              # bold kept in the paste: the header cells are bold
    intro = i > 0 and _bare(lines[i - 1]).endswith(":")
    best = None
    for off in (0, 1):
        for n in range(2, 7):
            if rich and lead - off - n not in (0, 1):
                continue                          # the header cells, and one more when the first column is bold
            for rows in range((len(run) - off) // n - 1, 1, -1):
                end = off + n * (rows + 1)
                tail = len(run) - end
                if tail and (not bold[end] if rich else tail > 1):
                    continue                      # what follows the table must look like a heading
                body = range(off + n, end, n)
                col = [[k + c for k in body] for c in range(n)]
                total = rich and rows >= 3 and all(bold[end - n:end]) and not bold[off + n]   # a bold "Total" row
                kind = [sum(value[k] for k in ks) / rows for ks in col]
                thick = [[bold[k] for k in (ks[:-1] if total else ks)] for ks in col]
                thick = [sum(t) / len(t) for t in thick]
                if rich and (lead - off - n == 1) != (thick[0] == 1):
                    continue
                if rich and all(t == 1 for t in thick):
                    continue                      # everything bold: headings, not a table
                first = [counts[k] for k in body]
                listed = first == list(range(1, rows + 1))      # 1., 2., 3. down the first column
                if any(counts[k] for ks in col[1:] for k in ks) or (any(first) and not listed):
                    continue
                values = sum(1 for x in kind[1:] if x >= 0.7)
                names = sum(value[k] and sort[k] != "time" for k in col[0]) / rows     # "3 months" is a row's name
                if not rich and (rows < 3 or any(value[off:off + n]) or names > 0.5 or not (values or listed)):
                    continue                      # no bold and no figures: could be anything
                if not rich and kind[0] and all(sort[k] in ("time", "blank") for ks in col[1:] for k in ks):
                    continue                      # nothing but lengths of time: the columns cannot be told apart
                agree = sum(_same([sort[k] for k in ks]) for ks in col[1:]) / (n - 1) * 0.5 \
                    + sum(max(x, 1 - x) for x in kind) / n * 0.5 + sum(max(x, 1 - x) for x in thick) / n
                if agree < 1.6:
                    continue
                score = agree + 0.15 * listed + 0.03 * bool(values) - (0.02 if rich else 0.1) * bool(tail) \
                    - 0.004 * tail + (-0.3 * off if intro else 0.06 * off)
                if best is None or score > best[0]:
                    best = (score, run[0] if off else None, [run[k:k + n] for k in range(off, end, n)], end)
    return best[1:] if best else None


COUNT = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
NOT_ITEMS = r"minute|hour|day|week|month|year|crore|lakh|per ?cent|%|times?\b|point"


def _unmarked(lines, i):
    """How many lines from line i on are list points whose bullets were lost, after a line ending in a colon.
    Points are lines without an end mark, up to the first full sentence or bold heading. The last one could be the
    next heading: it counts as a point only when headings are bold in this text, or it opens like the others do."""
    j = i
    while j < len(lines):
        b = _bare(lines[j])
        if len(b.split()) > 25 or re.search(r"[.!?:…][\"”’')]*$", b) or _bold(lines[j]) or _cells(lines[j]) \
                or BULLET.match(lines[j]) or NUMBER.match(lines[j]) or re.match(r"[>#`|]", lines[j]) or "http" in b:
            break
        j += 1
    n = j - i
    if n < 2:
        return 0

    def opens(x):
        c = _bare(x)[:1]
        return "low" if c.islower() else "fig" if c.isdigit() or c in "₹$€£" else "cap"
    like = {opens(x) for x in lines[i:j - 1]}
    if j < len(lines) and not _bold(lines[j]) and not any(_bold(x) for x in lines) and not (like == {opens(lines[j - 1])} and like != {"cap"}):
        n -= 1                                    # no bold anywhere: this one is the next heading
    return n if n >= 2 else 0


def _how_many(s):
    """'Three things to watch' -> 3: the number of points a line promises, or 0."""
    m = re.search(r"\b(" + "|".join(COUNT) + r"|[2-9])\b(?![-.,%])\s+(?!" + NOT_ITEMS + r")[a-z]", _bare(s), re.I)
    return (COUNT.get(m.group(1).lower()) or int(m.group(1))) if m else 0


LABEL = re.compile(r"^([A-Z][^:.?!<\n]{1,38}:)\s+(?=\S+\s+\S+\s+\S)")
OPENING = re.compile(r"^([^.?!:<\[\n]{2,80}[.?!:])\s+(?=\S+\s+\S+)")


def _leads(run):
    """Points that all open with a short sentence or label ("Cash. Berkshire had ...") get it in bold."""
    ms = [OPENING.match(x) for x in run]
    if all(m and len(m.group(1).split()) <= 11 for m in ms):
        return [f"<b>{m.group(1)}</b> {x[m.end():]}" for m, x in zip(ms, run)]
    return run


def _points(out):
    """Bullets lost in the paste come back: the paragraphs after 'Before the year ends:' (3 or more, up to the next
    heading), or exactly as many as the line before them promises ('Three things to watch' + 3 paragraphs)."""
    res, i = [], 0
    while i < len(out):
        kind, v = out[i]
        res.append((kind, v))
        i += 1
        if kind not in ("p", "h2"):
            continue
        j = i
        while j < len(out) and out[j][0] == "p":
            j += 1
        run = [x[1] for x in out[i:j]]
        if j == len(out) and run and re.search(r"\b(advice|as reported|source)\b", _bare(run[-1]), re.I):
            run = run[:-1]                        # the closing note is not a point
        promised = _how_many(v) if kind == "h2" or re.search(r"[:.]$", _bare(v)) else 0
        lead = [bool(re.match(r"<b>(?:(?!</b>).){2,80}[.?!:]?</b>", x)) for x in run]
        if kind == "p" and promised and len(run) >= promised and all(lead[:promised]) and \
                (len(run) == promised or not lead[promised] or re.match(r"<b>[^<]{2,30}:</b>", run[promised])) and \
                max(len(_bare(x).split()) for x in run[:promised]) <= 80:
            res.append(("ol", [(str(k + 1), x) for k, x in enumerate(run[:promised])]))
            i += promised                         # the numbers were lost in the paste
            continue
        colon = kind == "p" and _bare(v).endswith(":") and len(run) >= 3
        if run and max(len(_bare(x).split()) for x in run) <= 45 and (colon or (promised and promised == len(run))):
            res.append(("ul", _leads(run)))
            i += len(run)
    labels = [LABEL.match(v).group(1) if k == "p" and LABEL.match(v) and len(LABEL.match(v).group(1).split()) <= 5
              else "" for k, v in res]
    for n, lab in enumerate(labels):              # "Depositors: ...", "Shareholders: ..." in a row, or "Do this:" often
        near = (n and labels[n - 1]) or (n + 1 < len(labels) and labels[n + 1])
        if lab and (near or labels.count(lab) >= 2):
            res[n] = ("p", f"<b>{lab}</b> " + res[n][1][LABEL.match(res[n][1]).end():])
    return res


def blocks(body):
    """[(kind, value)] in the owner's order: h2 text, h3 text, p text, ul [items], ol [(number, item)], box text,
    table [rows], pre text (plain rows kept as typed), quote [lines]."""
    lines = [l.strip(" ") if _cells(l) else l.strip() for l in body.split("\n") if l.strip()]
    lines = [l if _bold(l) else re.sub(r"^<b>(\d{1,2}[.)])\s+", r"\1 <b>", l) for l in lines]   # "<b>1. Pay.</b> Then ..."

    def ends(s):
        return _bare(s).rstrip("”\"’')")[-1:]

    def is_head(i):
        l = lines[i]
        if re.match(r"^#{1,4}\s+\S", l):
            return True
        b = _bare(l)
        if i + 1 < len(lines) and _table(lines, i + 1) and not _cells(l) and _short(l):
            return True                           # the heading right above a table
        if l.startswith(">") or _cells(l) or b.endswith(("…", "...")) or re.search(r":\s*[\"“]", b):
            return False                          # a quote line, a table row, "What worries me is…", 'X said: "..."'
        if i + 1 < len(lines) and re.match(r">|```", lines[i + 1]) and b.endswith(":"):
            return False
        if i + 1 >= len(lines) or BULLET.match(l) or NUMBER.match(l) or len(b.split()) > 12 or "http" in b:
            return False
        if i and ends(lines[i - 1]) == ":" :
            return False                          # "Copy this:" + a short line is not a heading
        whole_bold = bool(re.fullmatch(r"<b>.+</b>", l))
        nxt = lines[i + 1]
        longer = (len(_bare(nxt).split()) > len(b.split()) or ends(nxt) in ".:" or BULLET.match(nxt)
                  or NUMBER.match(nxt))
        return ends(l) not in ".!:;," and (whole_bold or bool(longer))

    out, i, fresh = [], 0, True
    while i < len(lines):
        l = lines[i]
        n = NUMBER.match(l)
        if l.startswith("```"):                   # a block of code or a prompt, kept as typed
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append(("pre", "\n".join(lines[i + 1:j])))
            i = j + 1
            continue
        if re.fullmatch(r"[-*_–—]{3,}", l):       # a divider line
            i += 1
            continue
        t = _table(lines, i)
        if t:
            out.append(("table", t[0]))
            i += t[1]
            continue
        t = _stacked(lines, i) if fresh and _short(l) and not _cells(l) else None
        fresh = bool(t) or not _short(l)          # looked at once, where a block of short lines begins
        if t:
            if t[0]:
                out.append(("h2", t[0]))
            out.append(("table", [[_whole(c) for c in row] for row in t[1]]))
            i += t[2]
            continue
        if _cells(l) and i + 1 < len(lines) and _cells(lines[i + 1]):
            out.append(("pre", l + "\n" + lines[i + 1]))  # two short rows: a screen output, not a table
            i += 2
            continue
        if l.startswith(">"):
            q = []
            while i < len(lines) and lines[i].startswith(">"):
                q.append(re.sub(r"^>+\s?", "", lines[i]).strip())
                i += 1
            out.append(("quote", q))
            continue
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
        if out and out[-1][0] == "p" and _bare(out[-1][1]).endswith(":"):
            k = _unmarked(lines, i)               # "a lender must:" + short lines: bullets lost in the paste
            if k:
                out.append(("ul", lines[i:i + k]))
                i += k
                continue
        if is_head(i):
            out.append(("h2", re.sub(r"^#{1,4}\s+", "", l)))
        elif out and out[-1][0] == "p" and re.match(r"(copy|paste|try|use) (this|these|the)\b.*:$", _bare(out[-1][1]), re.I):
            out.append(("box", l))                # a prompt or template to copy
        else:
            out.append(("p", l))
        i += 1
    return _points(out)


def _inline(s):
    """Owner's text -> safe HTML: bold, italic and links kept; a bare web address in small fixed type."""
    keep = []

    def put(x):
        keep.append(x)
        return f"\x00{len(keep) - 1}\x00"
    s = LINK.sub(lambda m: put(f'<a href="{H.escape(m.group(2))}" target="_blank" rel="noopener">{H.escape(_bare(m.group(1)))}</a>'), s)
    s = re.sub(TAGS, lambda m: put(m.group(0).replace("<code>", f'<code style="{S_CODE}">')), s)
    s = re.sub(r"https?://[^\s<\x00]+", lambda m: put(f'<span style="{S_CODE}">{H.escape(m.group(0))}</span>'), s)
    s = H.escape(s, quote=False)
    return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], s)


def _html(kind, v):
    li = 'style="margin:0 0 .5em"'
    if kind == "h3":
        return f'<h3 style="{S_SUB}">{_inline(v)}</h3>'
    if kind == "box":
        return f'<div style="{S_BOX}">{_inline(v)}</div>'
    if kind == "table":
        from .builder import S_TABLE, S_TABLE_WRAP, S_TD, S_TH
        head = "".join(f'<th style="{S_TH}">{_inline(re.sub("</?b>", "", c))}</th>' for c in v[0])
        rows = "".join("<tr>" + "".join(f'<td style="{S_TD}">{_inline(c)}</td>' for c in r) + "</tr>" for r in v[1:])
        return (f'<div style="{S_TABLE_WRAP}"><table style="{S_TABLE}"><thead><tr>{head}</tr></thead>'
                f'<tbody>{rows}</tbody></table></div>')
    if kind == "pre":
        return (f'<div style="{S_BOX};font-family:Consolas,Menlo,monospace;font-size:.92em;white-space:pre-wrap;'
                f'overflow-wrap:anywhere">{_inline(v)}</div>')
    if kind == "quote":
        return f'<div style="{S_BOX}">' + "<br>".join(_inline(x) for x in v) + "</div>"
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
            special = LINK.search(v) or "http" in v or "<code>" in v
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
                                     labels=", ".join(config.SECTION_LABELS)), budget=90, room=3500)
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
    m = PHOTO_BY.search(_bare(body))              # the owner names whose picture it is: the credit line says the same
    if m:
        story["photo_credit"] = m.group(1).strip(" .")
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
