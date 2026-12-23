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
        text = re.sub(r"(\d),((?:19|20)\d\d)\b", r"\1 \2", src["text"])  # "January 26,2027" (NSE PDFs) is 26 and 2027
        for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
            n = n.replace(",", "").rstrip(".")
            s.add(n)
            if "." in n:
                s.add(n.rstrip("0").rstrip("."))
    return s


def known(n, have):
    """A figure is in the sources: exactly, or as the same decimal (6.50 = 6.5). Trailing zeros of a whole number are
    never dropped: 10000 is not 1 and 500 is not 5 (fixed 23 Dec 2026: invented round figures used to pass)."""
    return n in have or ("." in n and n.rstrip("0").rstrip(".") in have)


def story_text(story):
    parts = [story.get("synopsis", ""), story.get("lead", ""), story.get("what_it_means", "")]
    for sec in story.get("sections", []):
        parts += sec.get("paragraphs", []) + sec.get("bullets", [])
    for f in story.get("faq", []):
        parts += [f.get("a", "")]
    parts += [k for k in (story.get("key_points") or []) if isinstance(k, str)]
    parts.append(story.get("image_caption") or "")
    return "\n".join(p for p in parts if p)


DONE_VERBS = r"(hikes?|raises?|raised|cuts?|lowers?|slashe[sd]|approves?|approved|bans?|banned|launche[sd]|" \
             r"announce[sd]|merge[sd]|increases?|reduces?|keeps?|holds?|retains?)"
HEDGES = re.compile(r"\b(may|might|could|likely|expected|expects?|set to|poised|seen|ahead of|proposes?|"
                    r"proposed|plans?|to consider|poll|forecasts?|eyes|weighs?|mulls?)\b", re.I)
SRC_FUTURE = re.compile(r"\b(expected to|likely to|is set to|are set to|will announce|ahead of|poll|"
                        r"forecast|economists expect|analysts expect|could|may)\b", re.I)


PREVIEW = re.compile(r"\b(expected|likely|may|might|could|ahead of|preview|what to expect|tomorrow|to decide|"
                     r"set to|poised|will announce|will decide|awaits?)\b", re.I)
OUTCOME = re.compile(r"\b(hikes|raises|raised|cuts|lowers|lowered|keeps|kept|holds|held|retains|retained|"
                     r"announces|announced|approves|approved|bans|banned|imposes|imposed|cancels|cancelled|"
                     r"slashes|slashed|penalises|penalised|fines|fined)\b", re.I)


def is_preview(title):
    """A story about something still to come (a preview), as opposed to the outcome."""
    return bool(PREVIEW.search(title or "")) and not OUTCOME.search(title or "")


REGULATORS = {"rbi", "sebi", "irdai", "npci", "pfrda", "ibbi", "nhb", "nabard", "mpc"}


def _title_figures(title):
    """Key figures in a headline, normalised (6.00% -> 6, Rs 2,700 crore -> 2700); years left out."""
    out = set()
    for n in re.findall(r"\d[\d,]*(?:\.\d+)?", title or ""):
        n = n.replace(",", "")
        if YEARS.match(n):
            continue
        try:
            out.add(f"{float(n):g}")
        except ValueError:
            pass
    return out


def same_event(title, recent_titles):
    """A recent post (the caller passes the last 3 days) about the same event: same regulator, a shared key
    figure and a shared subject word. A preview never matches the outcome. Returns the matching title or None."""
    tt = set(tokens(title))
    regs = tt & REGULATORS
    figs = _title_figures(title)
    if not regs or not figs:
        return None
    for rt in recent_titles:
        if is_preview(rt) != is_preview(title):
            continue
        rr = set(tokens(rt))
        if not (regs & rr) or not (figs & _title_figures(rt)):
            continue
        if {w for w in (tt & rr) - COMMON - REGULATORS if not w[0].isdigit()}:
            return rt
    return None


def forecast_flags(story, sources):
    """Warn (never block) when the headline states a move as done while the sources only expect it."""
    title = story["titles"][story.get("best_title_index", 0)]
    out = []
    m = re.search(rf"\b{DONE_VERBS}\b", title, re.I)
    if m and not HEDGES.search(title):
        src = " ".join(s.get("text", "")[:6000] for s in sources)
        root = m.group(1).lower()[:4]
        near = [x for x in re.finditer(rf"\b{root}\w*", src, re.I)
                if SRC_FUTURE.search(src[max(0, x.start() - 120): x.end() + 120])]
        if near:
            out.append(f'the headline says "{m.group(1)}" as if it has happened, but the sources talk about it '
                       "as expected or upcoming. Check that the move has really been announced.")
    return out


def table_ok(table, sources, explainer=False):
    """A comparison table is shown only if every number in it appears in a source. An explainer's "Before and
    after" table may have a single row and no figures (e.g. "Section E ... | Deleted")."""
    if not isinstance(table, dict):
        return False
    cols, rows = table.get("columns") or [], table.get("rows") or []
    if not (2 <= len(cols) <= 4 and (1 if explainer else 2) <= len(rows) <= 12):  # 12: a holiday list (23 Dec)
        return False
    if any(not isinstance(r, list) or len(r) != len(cols) for r in rows):
        return False
    src = _source_numbers(sources)
    cells = " ".join(str(c) for r in rows for c in r) + " " + " ".join(str(c) for c in cols)
    nums = re.findall(r"\d[\d,]*(?:\.\d+)?", re.sub(r"<[^>]+>", " ", cells))
    if not nums and not explainer:
        return False  # a table without figures adds nothing
    for n in nums:
        n = n.replace(",", "").rstrip(".")
        if YEARS.match(n):
            continue
        if not known(n, src):
            return False
    return True


# Made-up colour (23 Dec 2026, the Bengaluru SIP post): reactions, virality and "experts say" that no source has.
# Each pattern counts only when none of its words appears in the sources.
INVENTED = [
    (r"\bwent viral\b|\bviral\b", r"viral"),
    (r"\bre-?tweet(?:ed|s)?\b|\breposted\b|\bquote[- ]tweet", r"retweet|repost|quote"),
    (r"\b(?:garnered|drew|attracted|gained|received) (?:wide |widespread |much |significant |considerable )?"
     r"(?:attention|traction|reactions?|criticism|praise|support|responses?)\b", r"attention|traction|react|criticis|praise|respon"),
    (r"\b(?:sparked|triggered|ignited|fuelled|fueled) (?:a |an )?(?:wider |broader |heated |fresh |online |lively )?"
     r"(?:debate|conversation|discussion|outrage|backlash|reactions?|buzz)\b", r"debate|discuss|backlash|outrage|react|buzz"),
    (r"\b(?:users|netizens|followers|commentators|observers|critics|many people|social media)\b[^.]{0,60}?"
     r"\b(?:echo|echoed|echoing|said|say|noted|note|pointed out|argued|argue|feel|felt|believe|have begun|began|"
     r"reacted|questioned|slammed|agreed|discussing|welcomed)\b", r"users|netizen|follower|commentator|observer|critic"),
    (r"\b(?:experts?|analysts?|economists?|market watchers|industry watchers|planners)\b[^.]{0,40}?"
     r"\b(?:say|said|says|believe|note|noted|warn|warned|suggest|suggested|expect|feel)\b", r"expert|analyst|economist|watcher|planner"),
    (r"\b(?:have|has) been urged\b|\bcalls? (?:are|is) growing\b|\bgrowing calls\b", r"urge|calls"),
    (r"\b(?:dozens|hundreds|thousands) of (?:users|people|followers|comments|replies|reactions|shares)\b|"
     r"\bwithin (?:hours|minutes)\b", r"dozens|hundreds|thousands|hours|minutes"),
]


def invented(story, sources):
    """Phrases about reactions, virality or experts that no source supports."""
    body = story_text(story) + " " + " ".join(s.get("heading", "") for s in story.get("sections", []))
    src = " ".join(s.get("text", "") for s in sources).lower()
    found = []
    for pat, support in INVENTED:
        if re.search(support, src):
            continue
        for m in list(re.finditer(pat, body, re.I))[:3]:
            found.append(m.group(0).strip()[:60])
    return found


def check(story, sources, recent_titles, image_ok, short=False):
    problems = []
    body = story_text(story)
    words = len(re.sub(r"<[^>]+>", " ", body).split())
    if words < (200 if short else 350):
        problems.append(f"story too short ({words} words)")
    if short and words > 550:  # thin sources: a long story can only be padding
        problems.append(f"story too long for the little the sources say ({words} words): cut it to 250-400 words, "
                        "removing repetition and anything not in the sources")
    if len(story.get("sections", [])) < (2 if short else 3):
        problems.append("fewer than 3 sections" if not short else "fewer than 2 sections")
    made_up = invented(story, sources)
    if made_up:
        problems.append("sentences not supported by the SOURCES (delete them): " + "; ".join(f'"{x}"' for x in made_up))

    # 1. every number in the story must exist in a source
    src_nums = _source_numbers(sources)
    title = story["titles"][story.get("best_title_index", 0)]
    missing = sorted({n for n in _nums(body + " " + title + " " + story.get("description", ""))
                      if not known(n, src_nums)})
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
        if is_preview(rt) != is_preview(title):
            continue  # a preview never blocks the outcome (and the other way round)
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
