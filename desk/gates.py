"""Safety checks. If any check fails, the story is saved as a draft instead of being published."""
import re

from .util import tokens, jaccard

# Everyday news words: sharing only these does not make two stories the same.
COMMON = set("""a an the of to in on for and or with by at from as is are was were be its it this that after over amid
into new says said will may india indian rs crore lakh per cent percent rbi sebi irdai npci pfrda bank banks banking
penalty imposes imposed fine fined cancels licence license norms rules guidelines directions circular framework
issues issued announces launches plans q1 q2 q3 q4 fy26 fy27 2025 2026 profit net rises falls jumps drops share shares
stock stocks market markets loan loans rate rates cut hike policy finance financial ltd limited results
quarter q1fy27 q2fy27 company firm""".split())
YEARS = re.compile(r"^(19|20)\d\d$")


def _nums(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    out = []
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        n = m.group(0).replace(",", "").rstrip(".")
        if YEARS.match(n):
            continue
        try:
            if float(n) <= 12 and "." not in n:
                continue  # small counts like "3 banks", "Q2"
        except ValueError:
            continue
        out.append(n)
    return out


def _source_numbers(sources):
    s = set()
    for src in sources:
        for n in re.findall(r"\d[\d,]*(?:\.\d+)?", src["text"]):
            n = n.replace(",", "").rstrip(".")
            s.add(n)
            if "." in n:
                s.add(n.rstrip("0").rstrip("."))
    return s


def story_text(story):
    parts = [story.get("synopsis", ""), story.get("lead", ""), story.get("what_it_means", "")]
    for sec in story.get("sections", []):
        parts += sec.get("paragraphs", []) + sec.get("bullets", [])
    for f in story.get("faq", []):
        parts += [f.get("a", "")]
    parts += [k for k in (story.get("key_points") or []) if isinstance(k, str)]
    parts.append(story.get("image_caption") or "")
    return "\n".join(p for p in parts if p)


def table_ok(table, sources):
    """A comparison table is shown only if every number in it appears in a source."""
    if not isinstance(table, dict):
        return False
    cols, rows = table.get("columns") or [], table.get("rows") or []
    if not (2 <= len(cols) <= 4 and 2 <= len(rows) <= 6):
        return False
    if any(not isinstance(r, list) or len(r) != len(cols) for r in rows):
        return False
    src = _source_numbers(sources)
    cells = " ".join(str(c) for r in rows for c in r) + " " + " ".join(str(c) for c in cols)
    nums = re.findall(r"\d[\d,]*(?:\.\d+)?", re.sub(r"<[^>]+>", " ", cells))
    if not nums:
        return False  # a table without figures adds nothing
    for n in nums:
        n = n.replace(",", "").rstrip(".")
        if YEARS.match(n):
            continue
        if n not in src and n.rstrip("0").rstrip(".") not in src:
            return False
    return True


def check(story, sources, recent_titles, image_ok):
    problems = []
    body = story_text(story)
    words = len(re.sub(r"<[^>]+>", " ", body).split())
    if words < 350:
        problems.append(f"story too short ({words} words)")
    if len(story.get("sections", [])) < 3:
        problems.append("fewer than 3 sections")

    # 1. every number in the story must exist in a source
    src_nums = _source_numbers(sources)
    title = story["titles"][story.get("best_title_index", 0)]
    missing = sorted({n for n in _nums(body + " " + title + " " + story.get("description", ""))
                      if n not in src_nums and n.rstrip("0").rstrip(".") not in src_nums})
    if missing:
        problems.append("numbers not found in sources: " + ", ".join(missing[:8]))

    # 2. originality: share of 8-word sequences copied from sources
    def shingles(t, k=8):
        w = tokens(re.sub(r"<[^>]+>", " ", t))
        return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}
    mine = shingles(body)
    theirs = set().union(*[shingles(s["text"]) for s in sources]) if sources else set()
    copied = len(mine & theirs) / max(1, len(mine))
    story["copied_ratio"] = round(copied, 3)
    if copied > 0.08:
        problems.append(f"too close to source wording ({copied:.0%} of 8-word phrases copied)")

    # 3. duplicate of our own recent posts
    tt = set(tokens(title))
    for rt in recent_titles:
        rr = set(tokens(rt))
        j = jaccard(tt, rr)
        special = (tt & rr) - COMMON  # shared words that name the actual subject (e.g. "ai", "capital")
        if j >= 0.7 or (j >= 0.25 and len(special) >= 2):
            problems.append(f"looks like an existing post: {rt}")
            break

    # 4. SEO lengths
    if not 40 <= len(title) <= 85:
        problems.append(f"title length {len(title)} (want 55-75)")
    d = story.get("description", "")
    if not 100 <= len(d) <= 165:
        problems.append(f"description length {len(d)} (want 120-150)")

    # 5. image
    if not image_ok:
        problems.append("no suitable image found")
    return problems
