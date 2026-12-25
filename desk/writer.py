"""Write the story with Gemini (free tier) from the source texts only."""
import json
import os
import re
import time

import requests

from . import config
from .util import log, need_env, now_ist

PROMPT = """You are a senior business journalist at ICC BizNews (iccbiznews.com), an Indian BFSI news site
for bankers, NBFC, fintech and insurance professionals and investors.

Write ONE original news story about this topic: "{headline}"

STRICT RULES
- Use ONLY facts found in the SOURCES below. Never invent numbers, quotes, names or dates. If a detail is
  not in the sources, leave it out.
- Write in your own words. Do not copy sentences from the sources. No more than one short quote overall.
- Plain, precise, neutral Indian English. Use "Rs" and "crore"/"lakh". No hype, no emojis, no "LIVE".
- No hype words in headlines or text: soars, crashes, rockets, skyrockets, plunges, mania, shockwave, bets big.
- {length_rule}
- Only what the SOURCES say. Never describe reactions, virality or debate (retweeted, went viral, drew attention,
  sparked a debate, users echoed, commentators are discussing) and never say what experts, analysts, observers,
  policy makers or regulators think or were urged to do, unless a SOURCE says exactly that.
- No guesswork about consequences: do not write what something could, may or is likely to mean for liquidity,
  settlement, prices, staffing or policy unless a SOURCE says it. "what_it_means" gives only practical points that
  follow directly from the facts (dates, deadlines, who is affected, what to check).
- A post on X or another social site is one person's statement: report it as what that person said, by name.
- Write numbers the way a newspaper does: "Rs 9 lakh" not "Rs 9.00 lakh", "6 November 2026" not
  "November 06, 2026".
- Every number you use must appear in "facts" with the index of the source it came from.
- Names, job titles and designations exactly as the source states them: "Executive Director" stays
  "Executive Director" (never shortened to "Director"), "Deputy Governor" is not "Governor", "appointed"
  is not "joined" for someone already in the organisation. Headlines and the description follow the same rule.
- Happened vs expected: if a decision, rate move, approval or launch has NOT happened yet (a meeting still
  ahead, a forecast, a poll, a proposal), the headline, description and synopsis must say so with
  "expected", "may", "likely", "could", "ahead of" or "proposes". Never write a forecast as a fact.
- What is new today leads the headline. An older event (a hike last month, last year's figure) is background:
  name it with its time ("after October's hike to 5.50%") and never put it in the headline as if it just happened.

SEO
- Give 5 different headline options, 55-75 characters each, main keyword first, include the key number
  when there is one, curiosity without clickbait, factually exact. Pick the strongest one.
- Dates in headlines only when the date IS the news (a deadline, the day a rule starts). Never end a headline
  with "on Dec 19 2026", "in 2026" or "this year"; never put the current year in a headline just to fill it.
- Description: one sentence, 120-150 characters, keyword plus the key figure.
- slug_words: 4-6 lowercase keywords for the URL, separated by spaces.
- labels: 3-5 labels. Use these section labels first where they fit: {labels}. Add 1-2 specific ones,
  short (1-3 words), e.g. "MobiKwik", "HDFC Bank", "UPI".
- image_queries: 3 short stock-photo searches (2-4 words each) for a GENERIC real photo that fits the
  story. NEVER name a company, bank, regulator or person in these searches (stock sites mislabel them).
  Good: "mobile payment India", "rupee notes", "bank branch India", "Mumbai skyline", "stock market screen",
  "Indian family", "insurance documents", "smartphone wallet app". Most fitting first. Prefer Indian
  settings; never ask for foreign landmarks (Wall Street, New York Stock Exchange) or foreign flags.
- image_alt: descriptive alt text with the keyword (max 125 characters).
- glossary_terms: BFSI terms used in the story that deserve an explainer link (e.g. NPA, repo rate, CASA).

READER EXTRAS
- key_points: 3-4 short bullet points (max 20 words each) a busy reader needs; numbers only from the sources.
- Never write source numbers or citations such as "(source 0)" or "[1]" anywhere in the text.
- image_caption: one line (max 110 characters) about the story's subject, for under the cover picture. The
  picture is a general illustration, so do not describe it; say what the story is about. No numbers,
  no names of people (the picture shows no one).
- comparison_table: ONLY when the sources give comparable figures side by side (rates of several banks,
  forecasts by several economists or brokerages, this year vs last year, old rule vs new rule) or an official
  schedule (a holiday list, deadlines). Otherwise null. Max 6 rows (12 for a schedule) and 4 columns; every number
  and date copied exactly from the sources; first column names the item.

Return ONLY JSON in exactly this shape:
{{"titles": ["", "", "", "", ""], "best_title_index": 0, "description": "", "slug_words": "",
  "labels": [""], "synopsis": "2 sentences with the key number",
  "lead": "first paragraph: what happened, who, when, the number",
  "sections": [{{"heading": "searchable question or clear topic", "paragraphs": [""], "bullets": [""]}}],
  "what_it_means": "paragraph: what it means for borrowers, investors, lenders or policyholders",
  "faq": [{{"q": "", "a": ""}}, {{"q": "", "a": ""}}, {{"q": "", "a": ""}}],
  "facts": [{{"figure": "exact number as written in the story, e.g. 21% or Rs 7,632 crore",
              "claim": "what the number refers to", "source_index": 0}}],
  "image_queries": ["", "", ""], "image_alt": "", "glossary_terms": [""],
  "key_points": ["", "", ""], "image_caption": "",
  "comparison_table": null or {{"title": "", "columns": ["", ""], "rows": [["", ""]]}}}}
Use 3-5 sections. Bullets may be an empty list. You may use <strong> inside text for key figures.

SOURCES
{sources}
"""


EXPLAINER_PROMPT = """You are the regulation editor of ICC BizNews (iccbiznews.com), an Indian BFSI site read by bankers,
NBFC, fintech and insurance professionals, compliance teams, investors, borrowers and policyholders.

Write ONE explainer of this official document: "{headline}"

The SOURCES are the regulator's own text (circular, directions, press release or consultation paper).

STRICT RULES
- Use ONLY what the official text says. Never invent numbers, dates, names, paragraph numbers or old rules.
  If the text does not say what the old rule was, do not guess it.
- Keep the text's exact force: "may" stays "may", "and/or" stays "and/or", "shall" is a must. Never add
  ideas the text does not state, such as one channel being a "fallback", "default" or "replaced/superseded".
- Write in your own plain words; quote at most one short phrase. Explain legal wording simply.
- Plain, precise, neutral Indian English. "Rs"/"₹", "crore"/"lakh". No hype words (soars, crashes, bets big).
- Never write source numbers or citations such as "(source 0)" or "[1]" anywhere in the text.
- Length follows the document: 450-800 words. A short notice gets a short explainer. Never pad.
- Every number and date you use must appear in "facts" with source_index 0.
- A draft or consultation paper is a PROPOSAL: say "proposes", give the deadline for comments if stated.
- If several near-identical documents were issued together (named in the topic), explain them once and say
  which entities each applies to.

STRUCTURE
- titles: 5 options, 55-75 characters: regulator first, then what changes, then the date it applies from when
  the text gives one, e.g. "RBI changes home-loan rules for rural co-op banks from April 1, 2027". Exact, no
  clickbait. Pick the strongest.
- synopsis: 2 sentences: what changed and who it affects.
- lead: first paragraph: who issued what, on which date, and the main change.
- glance: the facts for the "At a glance" card, exactly as the text states them ("" when not stated):
  regulator (with department if stated), document (its full title), reference (circular / notification
  number), issued (date), effective (date or "From the date of issue" if the text says so), applies_to (who
  must follow it).
- sections, in this order:
  1. "What changes": the new rules in plain words (2-4 paragraphs).
  2. 0-2 more sections for important details, each with a clear heading.
  3. "Who is affected": bullets, each starting with the group in <strong>, then what the text requires of
     them. List ONLY groups the text gives a duty, right or change. Entities that are merely addressees of
     the circular (e.g. trustees, RTAs, an industry body) get NO bullet unless the text assigns them a task.
  4. "Key dates": bullets with the dates the text gives (issue, effective, comment deadline), or omit this
     section if the text gives only the issue date.
- comparison_table: "Before and after" with columns ["Rule", "Before", "After"] (use the dates in the column
  names when the text gives them), ONLY for points where the text itself states both the old and the new
  position, or says a paragraph/section is deleted, replaced or newly inserted. Never infer or describe an
  old position the text does not state (no "no safeguards", "not required" guesses); leave such points out
  of the table and explain them in the sections instead. Null if there is nothing to compare. Max 6 rows.
- what_it_means: one paragraph: what readers or compliance teams should do next, based only on the text.
- faq: 3 questions a reader would ask, answered only from the text.
- key_points: 3-4 bullets (max 20 words each).
- description: one sentence, 120-150 characters. slug_words: 4-6 lowercase URL words.
- labels: 3-5; use these section labels first where they fit: {labels}; add the regulator and 1 specific label.
- image_queries: 3 generic photo searches of what the rule is ABOUT (e.g. "house under construction India",
  "mutual fund office desk", "gold bars vault"), never a regulator, building, logo or person.
- image_alt (max 125 characters), image_caption (one line about the subject, no numbers),
  glossary_terms (BFSI terms that deserve an explainer link).

Return ONLY JSON in exactly this shape:
{{"titles": ["", "", "", "", ""], "best_title_index": 0, "description": "", "slug_words": "",
  "labels": [""], "synopsis": "", "lead": "",
  "glance": {{"regulator": "", "document": "", "reference": "", "issued": "", "effective": "", "applies_to": ""}},
  "sections": [{{"heading": "", "paragraphs": [""], "bullets": [""]}}],
  "what_it_means": "", "faq": [{{"q": "", "a": ""}}, {{"q": "", "a": ""}}, {{"q": "", "a": ""}}],
  "facts": [{{"figure": "exact number or date as written", "claim": "what it refers to", "source_index": 0}}],
  "image_queries": ["", "", ""], "image_alt": "", "glossary_terms": [""], "key_points": ["", "", ""],
  "image_caption": "", "comparison_table": null or {{"title": "Before and after", "columns": ["Rule", "Before",
  "After"], "rows": [["", "", ""]]}}}}
You may use <strong> inside text for key figures. Bullets may be an empty list.

SOURCES
{sources}
"""


def _call(model, prompt, key):
    """Stream the answer so a slow but working model never hits a timeout."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
    gen = {"temperature": 0.4, "responseMimeType": "application/json", "maxOutputTokens": 16384,
           "thinkingConfig": {"thinkingBudget": 1024}}  # keep "thinking" short so answers come back fast
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}

    def post():
        return requests.post(url, params={"key": key, "alt": "sse"}, json=body, stream=True,
                             timeout=(20, 60))  # 60 s of silence = give up
    r = post()
    if r.status_code == 400 and "thinking" in r.text.lower():  # model does not accept a thinking budget
        gen.pop("thinkingConfig")
        r = post()
    if r.status_code == 429:
        raise RuntimeError("rate limited")
    r.raise_for_status()
    text, started = [], time.time()
    for line in r.iter_lines(decode_unicode=True):
        if not line or not line.startswith("data:"):
            continue
        chunk = json.loads(line[5:].strip())
        for cand in chunk.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                if part.get("text") and not part.get("thought"):
                    text.append(part["text"])
        if time.time() - started > 600:
            raise RuntimeError("answer took longer than 10 minutes")
    log(f"{model} answered in {time.time() - started:.0f} s")
    return parse_json("".join(text))


def parse_json(raw):
    """Read the first complete JSON object, ignoring code fences or anything after it."""
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    start = raw.find("{")
    obj, _ = json.JSONDecoder().raw_decode(raw[start:] if start >= 0 else raw)
    return obj


def available_models(key):
    """Ask Google which Gemini models exist today (names change over time), best flash models first."""
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": key,
                         "pageSize": 200}, timeout=30)
        r.raise_for_status()
        names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    except Exception as e:
        log(f"model list failed: {e}")
        return []
    bad = ("lite", "image", "tts", "live", "audio", "embedding", "thinking", "exp", "learnlm", "gemma", "nano")
    flash = [n for n in names if "flash" in n and not any(b in n for b in bad)]

    def rank(n):
        ver = re.findall(r"(\d+(?:\.\d+)?)", n)
        v = float(ver[0]) if ver else 0.0
        return (("preview" not in n), v, "latest" not in n)
    flash.sort(key=rank, reverse=True)
    log(f"gemini models available: {flash[:6]}")
    return flash


def _groq_models(key):
    """Groq's free models change over time: pick the biggest general text models available."""
    try:
        r = requests.get("https://api.groq.com/openai/v1/models", timeout=20,
                         headers={"Authorization": f"Bearer {key}"})
        r.raise_for_status()
        ids = [m["id"] for m in r.json().get("data", []) if m.get("active", True)]
    except Exception as e:
        log(f"groq model list failed: {e}")
        return []
    bad = ("whisper", "tts", "guard", "embed", "vision", "audio", "playai", "orpheus", "compound", "prompt")
    ids = [i for i in ids if not any(b in i.lower() for b in bad)]

    def size(i):
        m = re.findall(r"(\d+)b", i.lower())
        return max([int(x) for x in m] or [0])
    ids.sort(key=size, reverse=True)
    log(f"groq models available: {ids[:5]}")
    return ids


_groq_dead = set()     # (key number, model) pairs that hit their daily limit in this run: not tried again
_groq_ids = None       # the model list, fetched once per run


def groq_keys():
    """Groq keys in order: ICC's own key, then the friend's key (GROQ_API_KEY_2), when set."""
    return [k for k in (os.getenv("GROQ_API_KEY", "").strip(), os.getenv("GROQ_API_KEY_2", "").strip()) if k]


GROQ_WAIT_MAX = 240       # seconds of waiting for the best model in one run, all calls together
_groq_waited = 0


def _wait_for(r):
    """Seconds until Groq's per-minute limit frees up ("Please try again in 12.4s"), or 0 when waiting is no use."""
    if r.status_code != 429 or "per day" in r.text:
        return 0
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", r.text)
    if m:
        t = int(m.group(1) or 0) * 60 + float(m.group(2)) / (1000 if m.group(3) == "ms" else 1)
    else:
        try:
            t = float(r.headers.get("retry-after") or 0)
        except (TypeError, ValueError, AttributeError):
            t = 0
    return min(t + 1, 65) if t else 20


def _groq(prompt, keys, room=6000):
    """Free writer (Groq, OpenAI-compatible API). For each model, best first, every key is tried before a
    smaller model is used, so a second key keeps the best model working when the first one hits its limit.
    room: the longest answer allowed. Groq counts it against the free 8,000 tokens a minute BEFORE the answer is
    written, so a short job that asks for 6,000 uses up a whole minute (25 Dec 2026: the picture plan went to the
    weaker model that way). When only the minute is full, the best model is waited for once."""
    global _groq_ids, _groq_waited
    if isinstance(keys, str):
        keys = [keys]
    if not _groq_ids:            # fetched once per run; a failed fetch is tried again on the next call
        for k in keys:
            _groq_ids = _groq_models(k)
            if _groq_ids:
                break
    last = None
    tries = [(m, w) for i, m in enumerate((_groq_ids or [])[:3]) for w in ((0, 1) if i == 0 else (0,))]
    waits = []
    for model, again in tries:
        if again:                                 # second round for the best model, after a pause
            if not waits or _groq_waited + min(waits) > GROQ_WAIT_MAX:
                continue
            log(f"groq {model}: minute limit reached, waiting {min(waits):.0f}s for it")
            time.sleep(min(waits))
            _groq_waited += min(waits)
        for n, key in enumerate(keys, 1):
            if (n, model) in _groq_dead:
                continue
            try:
                r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=(20, 180),
                                  headers={"Authorization": f"Bearer {key}"},
                                  json={"model": model, "temperature": 0.4, "max_tokens": room,
                                        "response_format": {"type": "json_object"},
                                        "messages": [{"role": "system", "content": "Reply with valid JSON only."},
                                                     {"role": "user", "content": prompt}]})
                if r.status_code >= 300:
                    if r.status_code == 429 and "per day" in r.text:
                        _groq_dead.add((n, model))
                    elif not again and _wait_for(r):
                        waits.append(_wait_for(r))
                    raise RuntimeError(f"{r.status_code} {r.text[:200]}")
                story = parse_json(r.json()["choices"][0]["message"]["content"])
                story["model"] = "groq:" + model
                log(f"draft written with groq {model}" + (f" (key {n})" if len(keys) > 1 else ""))
                return story
            except Exception as e:
                last = e
                log(f"groq {model} key {n} failed: {e}")
    raise RuntimeError(f"Groq failed: {last}")


_gemini_down = False  # once Gemini has failed in a run, later calls go straight to the backup
_good_model = None    # the Gemini model that worked last in this run is tried first


def ask_json(prompt, short_prompt=None, budget=150, room=6000):
    """Ask Groq (free, fast) for a JSON answer; fall back to Gemini (free) if Groq fails. room: see _groq."""
    global _gemini_down, _good_model
    last = None
    groq_key = groq_keys()
    if groq_key:
        try:
            return _groq(short_prompt or prompt, groq_key, room=room)
        except Exception as e:
            last = e
            log(f"groq failed, trying Gemini: {e}")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if key and not _gemini_down:
        models = []
        for m in ([_good_model] if _good_model else []) + config.GEMINI_MODELS + ["gemini-flash-latest"] + \
                available_models(key):
            m = m.strip()
            if m and m not in models:
                models.append(m)
        start = time.time()
        for model in models[:6]:
            if time.time() - start > budget:  # Gemini gets a time budget, then the backup writes
                log("Gemini time budget used up")
                break
            for attempt in range(2):
                if time.time() - start > budget:
                    break
                try:
                    out = _call(model, prompt, key)
                    out["model"] = model
                    _good_model = model
                    return out
                except Exception as e:
                    last = e
                    log(f"gemini {model} attempt {attempt + 1} failed: {e}")
                    if "404" in str(e) or "rate limited" in str(e):
                        break  # retired or out of free quota: try the next model straight away
                    time.sleep(10)
        _gemini_down = True
    raise RuntimeError(f"both writers failed: {last}")


def _sources_text(sources, limit=None):
    return "\n\n".join(
        f"[{i}] {s['outlet']}{' (OFFICIAL)' if s['official'] else ''} | {s['title']} | {s['url']}\n"
        f"{s['text'][:limit] if limit else s['text']}" for i, s in enumerate(sources))


MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
TAIL_DATE = re.compile(rf"(?:,)?\s+(?:on\s+(?:{MONTHS}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTHS}\.?),?\s+20\d\d"
                       rf"|in\s+20\d\d|this year)\s*$", re.I)


def tidy_title(t):
    """Drop a filler date at the end of a headline: '... unbanked on Dec 19 2026' -> '... unbanked' (21 Dec 2026)."""
    t = str(t or "").strip()
    m = TAIL_DATE.search(t)
    if not m:
        return t
    y = re.search(r"in\s+(20\d\d)\s*$", m.group(0), re.I)
    if y and y.group(1) != str(now_ist().year):
        return t  # "... eye Rs 100 lakh crore AUM in 2027": a target year is news, keep it
    new = t[:m.start()].rstrip(" ,;:-")
    return new if len(new) >= 30 else t


LENGTH_RULE = ("Length follows the material: 450-800 words in total. A short press release gets a short story.\n"
               "  Never pad, never repeat a point in different words.")
SHORT_RULE = ("The SOURCES are thin (a short post or notice). Write a SHORT story: 250-400 words in total, 2-3\n"
              "  sections. Say what is known, once. Never pad, never repeat a point in different words.")


def write_story(topic, sources, short=False):
    fill = dict(headline=topic["headline"], labels=", ".join(config.SECTION_LABELS),
                length_rule=SHORT_RULE if short else LENGTH_RULE)
    tpl = EXPLAINER_PROMPT if topic.get("format") == "explainer" else PROMPT
    story = ask_json(tpl.format(sources=_sources_text(sources), **fill),
                     tpl.format(sources=_sources_text(sources, 3500), **fill))
    if isinstance(story.get("titles"), list):
        story["titles"] = [tidy_title(t) for t in story["titles"]]
    if topic.get("format") == "explainer":
        story["format"] = "explainer"
        story["table_after"] = 1                       # "Before and after" right after "What changes"
        story["what_it_means_heading"] = "What to do next"
        story["official_url"] = (sources[0].get("url") if sources else "") or topic.get("source_url", "")
        t = story.get("comparison_table")
        if isinstance(t, dict):  # keep only rows whose "Before" the text states
            rows = [r for r in (t.get("rows") or []) if isinstance(r, list) and len(r) >= 3
                    and str(r[1]).strip() not in ("", "—", "-", "–", "N/A", "n/a", "Not stated", "None")]
            story["comparison_table"] = dict(t, rows=rows) if rows else None
    log(f"draft written with {story.get('model')}")
    return story


FIX_PROMPT = """You are the copy editor at ICC BizNews. Below is a draft story (JSON) and the SOURCES it must be
based on. Fix ONLY these problems and return the full corrected story in exactly the same JSON shape:

PROBLEMS
{problems}

RULES
- A number that is not in the SOURCES must be removed or replaced by the exact figure from the SOURCES.
  Never keep or invent an unsupported figure. Update "facts" to match.
- Passages too close to the source wording must be rewritten in fresh words with the same meaning.
- Headline options: 55-75 characters. Description: 120-150 characters, one sentence.
- {expand_rule}
- Sentences flagged as not in the SOURCES (reactions, virality, experts, guesses) must be deleted, not reworded.
- key_points follow the same number rule as the story.
- Keep everything else unchanged.

DRAFT
{draft}

SOURCES
{sources}
"""


EXPAND_RULE = ("If the story is too short or has fewer than 3 sections: expand it to 450-700 words with at least 3\n"
               "  sections, using ONLY further facts, context and background found in the SOURCES (never invent anything).")
SHORT_EXPAND = ("The SOURCES are thin: the story must stay SHORT (250-400 words, 2-3 sections). If it is too long, cut\n"
                "  repetition and anything not in the SOURCES. Never add filler to make it longer.")


def revise(story, problems, sources, short=False):
    keep = {k: story[k] for k in story if k not in ("model", "copied_ratio")}
    draft = json.dumps(keep, ensure_ascii=False)
    rule = SHORT_EXPAND if short else EXPAND_RULE
    fixed = ask_json(FIX_PROMPT.format(problems="\n".join("- " + p for p in problems), draft=draft,
                                       sources=_sources_text(sources), expand_rule=rule),
                     FIX_PROMPT.format(problems="\n".join("- " + p for p in problems), draft=draft,
                                       sources=_sources_text(sources, 3000), expand_rule=rule), budget=180)
    for k in ("format", "table_after", "what_it_means_heading", "official_url", "glance"):  # explainer extras
        if k in story and k not in fixed:
            fixed[k] = story[k]
    log(f"story revised with {fixed.get('model')}")
    return fixed
