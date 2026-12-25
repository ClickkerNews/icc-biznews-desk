"""Chart covers (24 Dec 2026): a cover drawn from the story's OWN figures, for stories whose point is a number.

No outside price data is used (NSE's free data is not for commercial use): only figures that stand in the finished
story, which has already passed the number check against its sources. The AI only picks which figures to show; code
checks every one (exact text in the story, its label in the same sentence, one unit, the headline's own subject) and
draws the picture, so nothing on it is invented. When anything is unclear there is no chart and the usual photo is used.

  change   a before and an after: columns from zero for big moves, a step for small moves in a rate
  compare  2-4 things measured the same way: bars from zero
All text sits in the crop-safe middle (18-82% of the width), because phones and section blocks cut the sides off.
"""
import re

from PIL import Image, ImageDraw

from .util import log

ON_SCHEDULED = True    # switched on after the owner saw real samples (23 Dec 2026); False = photos only
W, H, K = 1200, 630, 2
PAPER, INK, MUTE, GOLD, NAVY = (250, 247, 240), (15, 23, 42), (100, 116, 139), (201, 151, 47), (17, 32, 58)
RED, GREEN, SOFT = (200, 48, 48), (22, 128, 84), (203, 209, 219)

PICK = """You are the graphics editor of an Indian business news site. Decide if this story's MAIN point is a number that a
simple chart shows better than a photo, and pick the figures. Most stories (rules, launches, appointments, meetings,
opinion) need NO chart.

HEADLINE: {title}
STORY:
{text}

Allowed charts:
- "change": the same thing at two times: before and after (a rate raised from X to Y, inflows this November and last
  November, a stake now and after the deadline).
- "compare": 2-4 things measured in the same way at the same time (rates of banks, limits by loan size).
Rules: the chart must show what the HEADLINE is about. Copy each value EXACTLY as the story writes it, with its unit
("8.20%", "Rs 6,929 crore", "85 per cent"). All values in one unit. A before value must be stated in the story: never
work one out. Never mix a figure with a forecast, target or a different period.
Labels: at most 22 characters, made of words in the figure's own sentence ("November 2025", "Up to Rs 2.5 lakh"). When
one sentence says "from X to Y", use the labels "Before" and "Now".
metric: what is measured AND whose, at most 38 characters ("Net equity fund inflows", "Ujjivan SFB regular FD rate",
"Gold loan limit, % of gold value"); never a bare word like "Shareholding".
good: "up" if a higher number is plainly good news (savings rates, inflows, profit), "down" if a lower one is (loan
rates, bad loans, prices); "" for rules, limits, stakes and anything that has two sides.
quote: for each value, the story's sentence that states it, word for word.
Return ONLY JSON: {{"chart": "none", "metric": "", "good": "", "points": [{{"label": "", "value": "", "quote": ""}}]}}"""

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
STOP = set("the of in on for to and at by up from above below than rate rates limit first last now new".split())


def _norm(s):
    s = re.sub(r"<[^>]+>", " ", s or "").replace("\u2011", "-").replace("\u2010", "-").replace("\u2013", "-")
    return re.sub(r"\s+", " ", s.replace("\u202f", " ").replace("\xa0", " ").replace("₹", "Rs ").replace("Rs  ", "Rs ")).strip()


def _unit(v):
    v = v.lower()
    if re.search(r"%|per ?cent", v):
        return "%"
    for u in ("lakh crore", "crore", "lakh", "billion", "million", "trillion"):
        if u in v:
            return ("$" if "$" in v else "Rs" if "rs" in v else "") + " " + u
    return "$" if "$" in v else "Rs" if "rs" in v else ""


def _shown(v):
    """How the value is printed: ₹6,929 cr, 8.20%."""
    v = _norm(v)
    v = re.sub(r"\s*per ?cent", "%", v, flags=re.I)
    v = re.sub(r"Rs\.?\s*", "₹", v)
    return re.sub(r"\blakh crore\b", "lakh cr", re.sub(r"(?<!lakh )\bcrore\b", "cr", v))


def _plain(s):
    """Letters and digits only: a quote still matches when just its quote marks, dashes or spaces differ."""
    return re.sub(r"[^a-z0-9%.]+", " ", s.lower()).strip(" .")


DRAFT = re.compile(r"\b(draft|propos\w+|consultation paper|mulls?|considering|plans? to)\b", re.I)


# a change somebody only wants or expects has not happened: no before-and-after chart (25 Dec 2026, gold loan story)
WISH = re.compile(r"\b(seek(?:s|ing)?|sought|ask(?:s|ed|ing)? (?:for|the)|request\w*|urg(?:e|es|ed|ing)|want(?:s|ed)?|demand(?:s|ed|ing)?|"
                  r"push(?:es|ed|ing)? for|pitch(?:es|ed)?|lobb\w+|recommend\w*|suggest\w*|may|might|could|likely|expect\w*|hopes?)\b", re.I)
UNDECIDED = re.compile(r"\b(?:not|never|yet to) (?:yet )?(?:been )?(?:given any |made any |made a )?(?:commit\w*|approv\w*|decid\w*|accept\w*|notified)|"
                       r"\bno (?:formal |final )?(?:decision|commitment|approval)\b", re.I)


def _words(s):
    return {w for w in re.findall(r"[a-z0-9]+", _norm(s).lower()) if w not in STOP and (len(w) > 2 or w.isdigit() or w in ("fd", "mf", "rd"))}


def check(spec, title, text):
    """The points to draw, or (None, reason). Every point must be provable from the story's own sentence."""
    kind, pts = spec.get("chart"), spec.get("points") or []
    if kind not in ("change", "compare"):
        return None, "no chart needed"
    if not (len(pts) == 2 if kind == "change" else 2 <= len(pts) <= 4):
        return None, "wrong number of points"
    body, metric, out, capped = _norm(text), _norm(spec.get("metric")), [], []
    if not 4 <= len(metric) <= 40:
        return None, "no clear metric"
    for p in pts:
        lab, val, quote = _norm(p.get("label")), _norm(p.get("value")), _norm(p.get("quote"))
        nums = NUM.findall(val)
        if len(nums) != 1 or not lab or len(lab) > 24:
            return None, f"unclear point {lab} {val}"
        if len(quote) < 15 or _plain(quote) not in _plain(body):
            return None, f"quote for {lab} is not in the story"
        if not re.search(rf"(?<![\d.,]){re.escape(nums[0])}(?![\d]|[.,]\d)", quote):
            return None, f"{val} is not in its sentence"
        plain = kind == "change" and lab.lower() in ("before", "now")
        if plain:                                    # "from 5.50% to 6%": the sentence itself says which is the old one
            old = re.search(rf"\b(from|versus|against|than|compared (?:with|to)|previous)\s+(?:about |the |previous )?(?:Rs )?"
                            rf"{re.escape(nums[0])}(?![\d]|[.,]\d)", quote, re.I)
            if bool(old) != (lab.lower() == "before"):
                return None, f"the sentence does not say that {val} is the {lab.lower()} value"
        elif not (_words(lab) & _words(quote)):
            return None, f"label '{lab}' is not in its sentence"
        lim = re.search(rf"\b(below|under|less than|above|over|more than)\s+(?:Rs )?{re.escape(nums[0])}(?![\d]|[.,]\d)", quote, re.I)
        span = re.fullmatch(r"\d+ (?:days|months|years)", lab)
        if span and re.search(rf"\b(within|in|after) {re.escape(lab)}\b", quote, re.I):  # "18 months" -> "Within 18 months"
            lab = re.search(rf"\b(within|in|after) {re.escape(lab)}\b", quote, re.I).group(0).capitalize()
        capped.append(bool(re.search(rf"\b(up to|at most|maximum of|at least)\s+(?:Rs )?{re.escape(nums[0])}(?![\d]|[.,]\d)", quote, re.I)))
        mark = "" if not lim else "<" if lim.group(1).lower() in ("below", "under", "less than") else ">"
        out.append({"label": re.sub(r"\bRs\.?\s*", "₹", lab), "text": mark + _shown(val), "num": float(nums[0].replace(",", "")), "unit": _unit(val)})
    if len({o["unit"] for o in out}) != 1:
        return None, "different units"
    if len({o["label"].lower() for o in out}) != len(out):
        return None, "labels repeat"
    if not all(o["num"] > 0 for o in out) or (kind == "change" and out[0]["num"] == out[1]["num"]):
        return None, "nothing to show"
    if len(set(capped)) > 1:
        return None, "mixes an actual figure with an 'up to' limit"
    if len(_words(metric) - {"share", "total", "number", "amount", "level"}) < 2:
        return None, f"the title '{metric}' does not say whose figure it is"
    if not (_words(metric) & _words(title)):
        return None, "not what the headline is about"
    heads = {float(n.replace(",", "")) for n in NUM.findall(_norm(title)) if not re.fullmatch(r"(19|20)\d\d", n)}
    if heads and not heads & {o["num"] for o in out}:
        return None, "the headline's own figure is not in the chart"
    if kind == "change":
        around = [x for x in re.split(r"(?<=[.!?])\s+", body) if any(_plain(_norm(p.get("quote"))) in _plain(x) or
                                                                     _plain(x) in _plain(_norm(p.get("quote"))) for p in pts if _plain(x))]
        official = DRAFT.search(title) or any(DRAFT.search(x) for x in around)      # a regulator's draft: "Proposed"
        if WISH.search(title) or not official and (any(WISH.search(x) for x in around) or UNDECIDED.search(body)):
            return None, "the change is only asked for or expected"
    good = spec.get("good")
    if DRAFT.search(title + " " + body[:900]) or any(DRAFT.search(_norm(p.get("quote"))) for p in pts):
        if kind == "change" and [o["label"].lower() for o in out] == ["before", "now"]:
            out[0]["label"], out[1]["label"] = "Today", "Proposed"   # a draft has changed nothing yet
        good = ""
    return {"kind": kind, "metric": metric, "good": good, "points": out}, ""


def _font(size, weight="Bold"):
    from .cover import _font_w
    return _font_w(size * K, weight)


def _fit(d, text, size, width, weight="Bold", low=18):
    while size > low and d.textlength(text, font=_font(size, weight)) > width * K:
        size -= 2
    return _font(size, weight)


def draw(c):
    im = Image.new("RGB", (W * K, H * K), PAPER)
    d = ImageDraw.Draw(im)
    L, R = 222, 978                                   # crop-safe middle
    P = c["points"]

    def box(x0, y0, x1, y1, col, r=8):
        d.rounded_rectangle((x0 * K, y0 * K, x1 * K, y1 * K), radius=r * K, fill=col)

    # footer: the ICC BizNews mark on a navy band, part of the design (no shadow as on photos)
    d.rectangle((0, 566 * K, W * K, H * K), fill=NAVY)
    d.rectangle((0, 562 * K, W * K, 566 * K), fill=GOLD)
    d.ellipse((L * K, 578 * K, (L + 40) * K, 618 * K), fill=GOLD)
    d.text(((L + 20) * K, 598 * K), "ICC", font=_font(13, "ExtraBold"), fill=NAVY, anchor="mm")
    nf = _font(25, "ExtraBold")
    d.text(((L + 52) * K, 598 * K), "ICC ", font=nf, fill=(255, 255, 255), anchor="lm")
    d.text(((L + 52) * K + d.textlength("ICC ", font=nf), 598 * K), "BizNews", font=nf, fill=(224, 180, 80), anchor="lm")
    d.text((R * K, 598 * K), "iccbiznews.com", font=_font(20), fill=(203, 213, 225), anchor="rm")
    d.rectangle((L * K, 38 * K, (L + 60) * K, 46 * K), fill=GOLD)
    d.text((L * K, 60 * K), c["metric"], font=_fit(d, c["metric"], 50, R - L, "ExtraBold"), fill=INK)
    if c["kind"] == "compare":
        top, bottom = 150, 552
        gap = (bottom - top) / len(P)
        big, best = max(p["num"] for p in P), max(p["num"] for p in P)
        for i, p in enumerate(P):
            y = top + i * gap
            hi = p["num"] == best
            vf = _font({2: 66, 3: 52, 4: 42}[len(P)], "ExtraBold")
            vw = max(d.textlength(q["text"], font=vf) for q in P) / K
            room = R - L - vw - 20
            d.text((L * K, y * K), p["label"], font=_fit(d, p["label"], 30, R - L), fill=MUTE)
            bh = min(100, gap - 60)
            box(L, y + 40, L + max(14, room * p["num"] / big), y + 40 + bh, GOLD if hi else NAVY)
            d.text(((L + room * p["num"] / big + 16) * K, (y + 40 + bh / 2) * K), p["text"], font=vf, fill=INK, anchor="lm")
        return _done(im)
    a, b = P
    up = b["num"] > a["num"]
    good = (c.get("good") == "up") == up if c.get("good") in ("up", "down") else None
    col = GOLD if good is None else GREEN if good else RED
    ratio = max(a["num"], b["num"]) / min(a["num"], b["num"])
    mid = (L + R) / 2
    base = 500
    if ratio < 1.35:                                  # a small move: a step, heights are only high and low
        ya, yb = (380, 268) if up else (268, 380)
        pts = [(L, ya), (mid, ya), (mid, yb), (R, yb)]
        d.polygon([(x * K, y * K) for x, y in pts] + [(R * K, 562 * K), (L * K, 562 * K)], fill=(240, 233, 216))
        d.line([(x * K, y * K) for x, y in pts[:2]], fill=SOFT, width=12 * K)
        d.line([(x * K, y * K) for x, y in pts[1:]], fill=col, width=12 * K, joint="curve")
        spots = ((L, ya, a, MUTE, INK), (mid + 22, yb, b, INK, col))
        for x, y, p, lc, vc in spots:
            d.text((x * K, (y - 14) * K), p["text"], font=_fit(d, p["text"], 96, mid - L - 30, "ExtraBold"), fill=vc, anchor="ls")
            d.text((x * K, (y + 24) * K), p["label"], font=_fit(d, p["label"], 32, mid - L - 40), fill=lc)
        return _done(im)
    full, cw = 285, 270
    for x, p, cc in ((L + 30, a, SOFT), (R - 30 - cw, b, col)):
        h = max(8, full * p["num"] / max(a["num"], b["num"]))
        box(x, base - h, x + cw, base, cc, 6)
        d.text(((x + cw / 2) * K, (base - h - 14) * K), p["text"], font=_fit(d, p["text"], 60, 370, "ExtraBold"),
               fill=INK if cc == SOFT else col, anchor="ms")
        d.text(((x + cw / 2) * K, (base + 12) * K), p["label"], font=_fit(d, p["label"], 31, 350), fill=MUTE, anchor="ma")
    ax0, ax1, ay = L + 30 + cw + 26, R - 30 - cw - 26, 360
    d.line((ax0 * K, ay * K, (ax1 - 12) * K, ay * K), fill=SOFT, width=6 * K)
    d.polygon([((ax1 + 4) * K, ay * K), ((ax1 - 20) * K, (ay - 15) * K), ((ax1 - 20) * K, (ay + 15) * K)], fill=SOFT)
    return _done(im)


def _done(im):
    return im.resize((W, H), Image.LANCZOS)


def alt(c):
    return f"Chart: {c['metric']}. " + ", ".join(f"{p['label']} {p['text']}" for p in c["points"])


def make(title, text):
    """{'img', ...} for cover.py, or None when a photo is the better cover."""
    text = _norm(text)
    if len(NUM.findall(text)) < 3:
        return None
    try:
        from . import writer
        spec = writer.ask_json(PICK.format(title=title, text=text[:7000]), budget=60, room=3000)
        c, why = check(spec, title, text)
    except Exception as e:
        log(f"chart cover: skipped ({e})")
        return None
    if not c:
        log(f"chart cover: none ({why})")
        return None
    log(f"chart cover: {c['kind']} | {alt(c)}")
    return {"img": draw(c), "kind": "chart", "key": "chart", "ai": False, "chart": True, "caption": "", "alt": alt(c)}
