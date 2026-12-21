"""Editor's check before a news story is written (21 Dec 2026).

One AI call per candidate topic, before any writing, answers what a news editor would ask:
  covered  - did we already report this same event in the last 14 days (in any wording)?
  stale    - is the event itself more than 3 days old with nothing new in the sources?
  bfsi     - is it banking / NBFC / fintech / payments / insurance / mutual funds / market regulation /
             Indian economy news? (an IPO, result or deal counts only for a financial company)
  section  - the right homepage section for it.
On any error the answer is {} and the story goes ahead as before (the word checks still apply).
"""
import re

from . import config
from .util import log, now_ist

PROMPT = """You are the news editor of ICC BizNews (iccbiznews.com), an Indian BFSI news site: banking, NBFCs,
fintech and payments, insurance, mutual funds and investing, RBI / SEBI / IRDAI / PFRDA regulation, and the Indian
economy as it affects them. Today is {today}.

Decide about this candidate story BEFORE anyone writes it.

CANDIDATE HEADLINE: {headline}
WHAT THE SOURCES SAY (age in hours):
{summaries}

OUR HEADLINES FROM THE LAST 14 DAYS:
{headlines}

Answer:
1. covered: has one of OUR headlines already reported this same event or decision (same subject, same development),
   even in different words (e.g. "repo rate at 6% after hike" and "repo rate lifted to 6%")? A genuinely new
   development on the same subject (a final rule after a draft, a new decision, new official figures) is NOT covered.
2. stale: did the event itself (decision, meeting, announcement, release) happen more than 3 days before today, with
   nothing new in these sources? Minutes or commentary on an old decision count as stale unless they add real news.
3. bfsi: is it about banking, NBFCs, fintech/payments, insurance, mutual funds/investing, financial-market
   regulation, or the Indian economy (rates, inflation, GDP, rupee policy, government finances)? A company IPO,
   result, fundraise or deal counts ONLY if the company is a bank, NBFC, insurer, AMC, broker, exchange, fintech or
   payments firm. Liquor, power, retail, EV, real-estate developer or other non-financial companies do not count.
4. section: the single best section from this list: {sections}

Return ONLY JSON: {{"covered": false, "covered_by": "", "stale": false, "bfsi": true, "section": "", "reason": ""}}"""


def check(topic, recent_titles):
    """The editor's verdict for a news topic, or {} when the check could not run."""
    try:
        from .writer import ask_json
        items = topic.get("items") or []
        lines = []
        for i in items[:5]:
            summ = re.sub(r"<[^>]+>", " ", i.get("summary") or "")
            summ = re.sub(r"\s+", " ", summ).strip()[:300]
            age = i.get("age")
            lines.append(f"- ({round(age) if isinstance(age, (int, float)) else '?'}h) {i.get('title', '')}: {summ}")
        for s in (topic.get("preset_sources") or [])[:2]:
            text = re.sub(r"\s+", " ", s.get("text", ""))[:400]
            lines.append(f"- (official) {s.get('title', '')}: {text}")
        heads = "\n".join(f"- {t}" for t in recent_titles[:120] if t) or "- (none)"
        out = ask_json(PROMPT.format(today=f"{now_ist():%d %B %Y}", headline=topic.get("headline", ""),
                                     summaries="\n".join(lines) or "- (no summary)", headlines=heads,
                                     sections=", ".join(config.SECTION_LABELS)), budget=60)
        return out if isinstance(out, dict) else {}
    except Exception as e:
        log(f"editor check failed (story goes ahead): {e}")
        return {}
