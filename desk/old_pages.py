"""Nightly clean-up of the ~420 old (2024-era) glossary/profile pages that are not in the house explainer
format. They are thin, generic and partly off-topic (company profiles outside BFSI, bios of people), which can
pull down the whole site with Google and AdSense.

Every page is sorted once (AI, from its title) into:
  term          a BFSI concept, product, regulator, institution or scheme  -> REWRITE in the icc-gx format
  bfsi_company  a bank, NBFC, insurer, AMC, exchange, payments/fintech firm -> REWRITE as a company explainer
  other         companies outside BFSI, people, general topics             -> RETIRE (revert to draft)
Pages that get search traffic (>= KEEP_CLICKS clicks in 6 months) are never retired automatically: they are listed
for the editor. Rewrites use Wikipedia (CC BY-SA, credited in Sources) as background; every number must be in the
source, and text copied from the source (8-word sequences) is rejected. URLs never change.
Per night: REWRITE_PER_NIGHT rewrites and RETIRE_PER_NIGHT retirements; stops on Blogger's daily limit.
"""
import os
import re

import requests

from . import glossary, google, writer
from .util import log, load_json, save_json, now_ist, tokens

STATE = "state/old_pages.json"
REWRITE_PER_NIGHT = int(os.getenv("PAGE_REWRITES_PER_NIGHT") or "5")
RETIRE_PER_NIGHT = int(os.getenv("PAGE_RETIRES_PER_NIGHT") or "10")
KEEP_CLICKS = 10
UA = {"User-Agent": "ICCBizNewsDesk/1.0 (https://www.iccbiznews.com; manzinetworks@gmail.com)"}
PROTECT = re.compile(r"/p/(about-us|contact-us|privacy|disclaimer|editorial-policy|corrections-policy|our-team|"
                     r"bfsi-glossary|calculators|[a-z-]*calculator|news-press-releases|webinars|bfsi-conferences|"
                     r"advertise|terms|cookie|sitemap|team)", re.I)

CLASSIFY = """Sort these page titles from an Indian banking and finance news site. For each, answer with one kind:
"term" = a banking/finance/insurance/markets/economics concept, product, ratio, regulator, government financial
institution, law or scheme (e.g. Operating Cash Flow, NaBFID, GIFT City, DGTR, Market capitalization)
"bfsi_company" = a specific bank, NBFC, insurer, asset manager, stock exchange, depository, payments or fintech firm
"other" = any other company (energy, telecom, retail, shipbuilding ...), any PERSON, or a general topic
Return ONLY JSON: {{"kinds": {{"<number>": "term|bfsi_company|other"}}}}

TITLES
{titles}"""

COMPANY_RULE = ("- This page is about a COMPANY or institution: explain what it is, its business, how it is "
                "regulated and why it matters to BFSI readers. Do not set worth_it false just because it is a "
                "company name.")


def _wiki(term):
    q = re.sub(r"\s*\(.*?\)\s*", " ", term).strip()
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=30,
                     params={"action": "query", "list": "search", "srsearch": q, "srlimit": 1, "format": "json"})
    hits = r.json().get("query", {}).get("search", [])
    if not hits:
        return []
    title = hits[0]["title"]
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=30,
                     params={"action": "query", "prop": "extracts", "explaintext": 1, "titles": title,
                             "format": "json", "redirects": 1})
    pages = r.json().get("query", {}).get("pages", {})
    text = next(iter(pages.values()), {}).get("extract", "")
    if len(text) < 400:
        return []
    return [{"outlet": "Wikipedia", "title": title, "official": False,
             "url": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_"), "text": text[:7000]}]


def _copied(g, sources):
    body = " ".join([g.get("definition", "")] + g.get("what", []) + g.get("why", []) + [g.get("regulation", "")] +
                    [f.get("a", "") for f in g.get("faq", [])])

    def sh(t, k=8):
        w = tokens(re.sub(r"<[^>]+>", " ", t))
        return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}
    mine = sh(body)
    theirs = set().union(*[sh(s["text"]) for s in sources]) if sources else set()
    return len(mine & theirs) / max(1, len(mine))


def _build_queue(st):
    pages = google.live_pages_full()
    clicks = {}
    try:
        for row in google.search_analytics(180, ["page"], limit=5000):
            clicks[row["keys"][0].replace("http://", "https://")] = int(row.get("clicks", 0))
    except Exception as e:
        log(f"old pages: Search Console unavailable ({e}); every page counts as 0 clicks")
    rows = []
    for p in pages:
        url = (p.get("url") or "").replace("http://", "https://")
        if 'class="icc-gx"' in (p.get("content") or "") or PROTECT.search(url):
            continue
        if p.get("title", "").strip().lower() in glossary.SKIP_PAGES:
            continue
        rows.append({"id": p["id"], "title": p.get("title", ""), "url": url, "clicks": clicks.get(url, 0)})
    for i in range(0, len(rows), 40):  # sort them by kind, 40 titles per AI call
        chunk = rows[i:i + 40]
        try:
            out = writer.ask_json(CLASSIFY.format(titles="\n".join(f"{n}. {r['title']}" for n, r in
                                                                    enumerate(chunk))), budget=60)
            kinds = out.get("kinds", {})
        except Exception:
            kinds = {}
        for n, r in enumerate(chunk):
            r["kind"] = kinds.get(str(n), "unsure")
    st["queue"] = rows
    st["built"] = now_ist().isoformat()
    log(f"old pages: {len(rows)} to handle "
        f"({sum(r['kind'] == 'other' for r in rows)} off-topic, {sum(r['kind'] in ('term', 'bfsi_company') for r in rows)} to rewrite)")


def _rewrite(r, date_str, known):
    sources = _wiki(r["title"])
    if not sources:
        return "no source"
    prompt = glossary.PROMPT
    if r["kind"] == "bfsi_company":
        prompt = prompt.replace("- If the term is too narrow, a company name, or there is not enough to say, set "
                                "\"worth_it\": false.", COMPANY_RULE)
    g = writer.ask_json(prompt.format(term=r["title"], story="our BFSI Glossary", categories=glossary.CATEGORIES,
                                      sources=writer._sources_text(sources, 6000)), budget=150)
    if not g.get("worth_it", True) or not g.get("definition"):
        return "not worth a page"
    missing = glossary._check_numbers(g, sources)
    if missing:
        return f"numbers not in source: {missing[:4]}"
    cp = _copied(g, sources)
    if cp > 0.08:
        return f"too close to Wikipedia wording ({cp:.0%})"
    if glossary._words(g) < 300:
        return "too short"
    g["title"] = r["title"]
    html = glossary.build_page(g, sources, "", "", date_str, known)
    google.update_page(r["id"], html)
    return "rewritten"


def _unlink_from_hub(urls):
    if not urls:
        return
    hub = next((p for p in google.live_pages_full() if (p.get("url") or "").endswith(glossary.HUB_PATH)), None)
    if not hub:
        return
    html = hub.get("content") or ""
    new = html
    for u in urls:
        path = re.sub(r"^https?://[^/]+", "", u)
        new = re.sub(r"<li>\s*<a[^>]+href=\"(?:https?://[^\"]*)?" + re.escape(path) + r"\"[^>]*>.*?</a>\s*</li>", "",
                     new, flags=re.S)
        new = re.sub(r"<a[^>]+href=\"(?:https?://[^\"]*)?" + re.escape(path) + r"\"[^>]*>(.*?)</a>", r"\1", new,
                     flags=re.S)
    if new != html:
        google.update_page(hub["id"], new)


def run():
    """Called by the nightly audit job. Returns report lines. Never raises."""
    st = load_json(STATE, {})
    lines = []
    try:
        if not st.get("queue"):
            _build_queue(st)
            save_json(STATE, st)
        done = st.setdefault("done", {})
        todo = [r for r in st["queue"] if r["id"] not in done]
        date_str = f"{now_ist():%d %B %Y}"
        try:  # related-term chips link only to pages already in the house format
            known = {glossary._norm(re.sub(r"\s*\(.*?\)\s*$", "", p.get("title", ""))): p.get("url", "")
                     for p in google.live_pages_full() if 'class="icc-gx"' in (p.get("content") or "")}
        except Exception:
            known = {}
        retired, rewritten, flagged = [], 0, []
        retire = sorted([r for r in todo if r["kind"] == "other" and r["clicks"] < KEEP_CLICKS],
                        key=lambda r: r["clicks"])[:RETIRE_PER_NIGHT]
        for r in retire:
            rr = requests.post(f"{google.BLOG}/pages/{r['id']}/revert", headers=google._h(), timeout=30)
            if rr.status_code == 429:
                lines.append("Blogger's daily limit reached; continuing tomorrow.")
                break
            if rr.status_code < 300:
                done[r["id"]] = {"action": "retired", "title": r["title"], "url": r["url"], "date": date_str}
                retired.append(r)
        rewrite = sorted([r for r in todo if r["kind"] in ("term", "bfsi_company")],
                         key=lambda r: -r["clicks"])[:REWRITE_PER_NIGHT * 2]
        for r in rewrite:
            if rewritten >= REWRITE_PER_NIGHT:
                break
            try:
                res = _rewrite(r, date_str, known)
            except Exception as e:
                if "429" in str(e):
                    lines.append("Blogger's daily limit reached; continuing tomorrow.")
                    break
                res = f"failed ({str(e)[:80]})"
            if res == "rewritten":
                rewritten += 1
                done[r["id"]] = {"action": "rewritten", "title": r["title"], "url": r["url"], "date": date_str}
                lines.append(f"- Rewritten: [{r['title']}]({r['url']})")
            else:
                r["tries"] = r.get("tries", 0) + 1
                if r["tries"] >= 2:  # could not be rewritten well twice: leave it for the editor
                    done[r["id"]] = {"action": "editor", "title": r["title"], "url": r["url"], "why": res}
                    flagged.append(f"- [{r['title']}]({r['url']}): {res}")
        for r in todo:
            if r["kind"] == "other" and r["clicks"] >= KEEP_CLICKS and r["id"] not in done:
                done[r["id"]] = {"action": "editor", "title": r["title"], "url": r["url"],
                                 "why": f"off-topic but {r['clicks']} search clicks in 6 months"}
                flagged.append(f"- [{r['title']}]({r['url']}): off-topic but {r['clicks']} search clicks; "
                               "keep, rewrite or unpublish?")
        try:
            _unlink_from_hub([r["url"] for r in retired])
        except Exception as e:
            log(f"old pages: hub clean-up failed ({e})")
        left = len([r for r in st["queue"] if r["id"] not in done])
        head = [f"### Old glossary pages: {rewritten} rewritten, {len(retired)} unpublished, {left} left"]
        if retired:
            head += ["Unpublished (off-topic, no search traffic; reverted to draft, can be restored in Blogger):"] + \
                    [f"- {r['title']}" for r in retired]
        if flagged:
            head += ["", "Needs an editor's decision:"] + flagged
        lines = head + lines
        save_json(STATE, st)
    except Exception as e:
        log(f"old pages: skipped ({e})")
        lines.append(f"Old pages job skipped: {e}")
    return lines
