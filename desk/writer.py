"""Write the story with Gemini (free tier) from the source texts only."""
import json
import re
import time

import requests

from . import config
from .util import log, need_env

PROMPT = """You are a senior business journalist at ICC BizNews (iccbiznews.com), an Indian BFSI news site
for bankers, NBFC, fintech and insurance professionals and investors.

Write ONE original news story about this topic: "{headline}"

STRICT RULES
- Use ONLY facts found in the SOURCES below. Never invent numbers, quotes, names or dates. If a detail is
  not in the sources, leave it out.
- Write in your own words. Do not copy sentences from the sources. No more than one short quote overall.
- Plain, precise, neutral Indian English. Use "Rs" and "crore"/"lakh". No hype, no emojis, no "LIVE".
- Length follows the material: 450-800 words in total. A short press release gets a short story.
  Never pad, never repeat a point in different words.
- Write numbers the way a newspaper does: "Rs 9 lakh" not "Rs 9.00 lakh", "6 November 2026" not
  "November 06, 2026".
- Every number you use must appear in "facts" with the index of the source it came from.

SEO
- Give 5 different headline options, 55-75 characters each, main keyword first, include the key number
  when there is one, curiosity without clickbait, factually exact. Pick the strongest one.
- Description: one sentence, 120-150 characters, keyword plus the key figure.
- slug_words: 4-6 lowercase keywords for the URL, separated by spaces.
- labels: 3-5 labels. Use these section labels first where they fit: {labels}. Add 1-2 specific ones,
  short (1-3 words), e.g. "MobiKwik", "HDFC Bank", "UPI".
- image_queries: 3 short stock-photo searches (2-4 words each) for a GENERIC real photo that fits the
  story. NEVER name a company, bank, regulator or person in these searches (stock sites mislabel them).
  Good: "mobile payment India", "rupee notes", "bank branch India", "Mumbai skyline", "stock market screen",
  "Indian family", "insurance documents", "smartphone wallet app". Most fitting first.
- image_alt: descriptive alt text with the keyword (max 125 characters).
- glossary_terms: BFSI terms used in the story that deserve an explainer link (e.g. NPA, repo rate, CASA).

Return ONLY JSON in exactly this shape:
{{"titles": ["", "", "", "", ""], "best_title_index": 0, "description": "", "slug_words": "",
  "labels": [""], "synopsis": "2 sentences with the key number",
  "lead": "first paragraph: what happened, who, when, the number",
  "sections": [{{"heading": "searchable question or clear topic", "paragraphs": [""], "bullets": [""]}}],
  "what_it_means": "paragraph: what it means for borrowers, investors, lenders or policyholders",
  "faq": [{{"q": "", "a": ""}}, {{"q": "", "a": ""}}, {{"q": "", "a": ""}}],
  "facts": [{{"figure": "exact number as written in the story, e.g. 21% or Rs 7,632 crore",
              "claim": "what the number refers to", "source_index": 0}}],
  "image_queries": ["", "", ""], "image_alt": "", "glossary_terms": [""]}}
Use 3-5 sections. Bullets may be an empty list. You may use <strong> inside text for key figures.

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
                             timeout=(20, 120))  # 120 s of silence = give up; slow but steady is fine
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
    return json.loads("".join(text))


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


def write_story(topic, sources):
    key = need_env("GEMINI_API_KEY")
    src_txt = "\n\n".join(
        f"[{i}] {s['outlet']}{' (OFFICIAL)' if s['official'] else ''} | {s['title']} | {s['url']}\n{s['text']}"
        for i, s in enumerate(sources))
    prompt = PROMPT.format(headline=topic["headline"], labels=", ".join(config.SECTION_LABELS), sources=src_txt)
    last = None
    models = []
    for m in config.GEMINI_MODELS + ["gemini-flash-latest"] + available_models(key):
        m = m.strip()
        if m and m not in models:
            models.append(m)
    for model in models[:6]:
        for attempt in range(2):
            try:
                story = _call(model.strip(), prompt, key)
                story["model"] = model.strip()
                log(f"draft written with {model}")
                return story
            except Exception as e:
                last = e
                log(f"gemini {model} attempt {attempt + 1} failed: {e}")
                if "404" in str(e):
                    break  # model name retired: try the next one straight away
                time.sleep(15)
    raise RuntimeError(f"Gemini failed: {last}")
