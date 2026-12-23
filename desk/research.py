"""Read the source articles for a chosen topic."""
import requests
import trafilatura

from . import config
from .util import fix_mojibake, log


def _pdf_text(data):
    import io
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in reader.pages[:25])


def fetch_text(url):
    try:
        r = requests.get(url, headers=config.HTTP_HEADERS, timeout=30)
        r.raise_for_status()
        if url.lower().split("?")[0].endswith(".pdf") or "pdf" in r.headers.get("content-type", "").lower():
            return fix_mojibake(_pdf_text(r.content).strip())  # circulars (NSE, BSE, SEBI) are PDFs (23 Dec 2026)
        # bytes, not r.text: requests assumes Latin-1 when the server sends no charset, which turns
        # "₹" into "â‚¹"; trafilatura reads the page's own charset from the bytes
        text = trafilatura.extract(r.content, include_comments=False, include_tables=True, favor_precision=True)
        return fix_mojibake((text or "").strip())
    except Exception as e:
        log(f"source failed: {url} ({e})")
        return ""


def gather_sources(topic, limit=5):
    seen, sources = set(), []
    cands = [i for i in topic["items"] if i.get("link") and not i.get("gn")]
    cands.sort(key=lambda i: (not i["official"], i["age"]))
    for it in cands:
        if it["link"] in seen or len(sources) >= limit:
            continue
        seen.add(it["link"])
        text = fetch_text(it["link"])
        if len(text) < 400:
            continue
        sources.append({"outlet": it["outlet"], "title": it["title"], "url": it["link"],
                        "official": it["official"], "text": text[:9000]})
    log(f"usable sources: {len(sources)} for '{topic['headline']}'")
    return sources
