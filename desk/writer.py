"""Write the story with Gemini (free tier) from the source texts only."""
import json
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
- 600-900 words in total across lead, sections and "what it means".
- Every number you use must appear in "facts" with the index of the source it came from.

SEO
- Give 5 different headline options, 55-75 characters each, main keyword first, include the key number
  when there is one, curiosity without clickbait, factually exact. Pick the strongest one.
- Description: one sentence, 120-150 characters, keyword plus the key figure.
- slug_words: 4-6 lowercase keywords for the URL, separated by spaces.
- labels: 3-5 labels. Use these section labels first where they fit: {labels}. Add 1-2 specific ones
  (company or regulator name).
- image_queries: 3 short stock-photo searches (2-4 words each) for a REAL photo that fits the story
  without logos or identifiable brands, e.g. "Mumbai skyline", "bank branch India", "stock market screen",
  "Indian family", "rupee notes". Most fitting first.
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
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json",
                                 "maxOutputTokens": 16384}}
    r = requests.post(url, params={"key": key}, json=body, timeout=180)
    if r.status_code == 429:
        raise RuntimeError("rate limited")
    r.raise_for_status()
    data = r.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)


def write_story(topic, sources):
    key = need_env("GEMINI_API_KEY")
    src_txt = "\n\n".join(
        f"[{i}] {s['outlet']}{' (OFFICIAL)' if s['official'] else ''} | {s['title']} | {s['url']}\n{s['text']}"
        for i, s in enumerate(sources))
    prompt = PROMPT.format(headline=topic["headline"], labels=", ".join(config.SECTION_LABELS), sources=src_txt)
    last = None
    for model in config.GEMINI_MODELS:
        for attempt in range(3):
            try:
                story = _call(model.strip(), prompt, key)
                story["model"] = model.strip()
                log(f"draft written with {model}")
                return story
            except Exception as e:
                last = e
                log(f"gemini {model} attempt {attempt + 1} failed: {e}")
                time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"Gemini failed: {last}")
