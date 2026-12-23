"""Blogger and Search Console API calls (OAuth refresh token from GitHub Secrets)."""
import urllib.parse

import time

import requests

from . import config
from .util import log, need_env

_token = None


_token_time = 0


def token(force=False):
    global _token, _token_time
    import time
    if _token and not force and time.time() - _token_time < 45 * 60:  # Google tokens last 60 minutes
        return _token
    r = requests.post("https://oauth2.googleapis.com/token", timeout=30, data={
        "client_id": need_env("GOOGLE_CLIENT_ID"), "client_secret": need_env("GOOGLE_CLIENT_SECRET"),
        "refresh_token": need_env("GOOGLE_REFRESH_TOKEN"), "grant_type": "refresh_token"})
    if r.status_code != 200:
        log(f"Google sign-in failed: {r.text[:300]}")
        r.raise_for_status()
    _token = r.json()["access_token"]
    _token_time = time.time()
    return _token


def _h():
    return {"Authorization": f"Bearer {token()}"}


BLOG = f"https://www.googleapis.com/blogger/v3/blogs/{config.BLOG_ID}"


def recent_posts(n=150):
    out, page = [], None
    while len(out) < n:
        params = {"maxResults": 50, "fetchBodies": "false", "status": "live",
                  "fields": "nextPageToken,items(id,title,url,labels,published)"}
        if page:
            params["pageToken"] = page
        r = requests.get(f"{BLOG}/posts", headers=_h(), params=params, timeout=30)
        r.raise_for_status()
        j = r.json()
        out += j.get("items", [])
        page = j.get("nextPageToken")
        if not page:
            break
    return out


def live_pages():
    items, token = [], None
    for _ in range(40):
        params = {"status": "live", "fetchBodies": "false", "maxResults": 100, "fields": "items(title,url),nextPageToken"}
        if token:
            params["pageToken"] = token
        r = requests.get(f"{BLOG}/pages", headers=_h(), timeout=30, params=params)
        r.raise_for_status()
        j = r.json()
        items += j.get("items", [])
        token = j.get("nextPageToken")
        if not token:
            break
    return items


def publish_post(title, slug_words, html, labels, draft):
    """Blogger builds the URL from the title at first publish, so publish with the slug words as the title,
    then rename to the real headline. The URL stays short and keyword-rich."""
    body = {"kind": "blogger#post", "title": slug_words.title() if not draft else title,
            "content": html, "labels": labels}
    r = requests.post(f"{BLOG}/posts", headers=_h(), params={"isDraft": str(draft).lower()},
                      json=body, timeout=60)
    if r.status_code >= 300:
        log(f"Blogger insert failed: {r.text[:400]}")
        r.raise_for_status()
    post = r.json()
    if not draft:
        r2 = requests.patch(f"{BLOG}/posts/{post['id']}", headers=_h(), json={"title": title}, timeout=60)
        r2.raise_for_status()
        post = r2.json()
    return post


def submit_sitemap():
    site = urllib.parse.quote(config.SC_PROPERTY, safe="")
    results = {}
    # The Atom feed lists only the newest posts, so Google re-reads it often and finds new stories sooner
    # (Google accepts RSS/Atom feeds as sitemaps and recommends them alongside the XML sitemap).
    for sm in [f"{config.SITE}/sitemap.xml", f"{config.SITE}/sitemap-pages.xml",
               f"{config.SITE}/feeds/posts/default"]:
        url = f"https://www.googleapis.com/webmasters/v3/sites/{site}/sitemaps/{urllib.parse.quote(sm, safe='')}"
        try:
            r = requests.put(url, headers=_h(), timeout=30)
            results[sm] = r.status_code
        except Exception as e:
            results[sm] = str(e)
    log(f"sitemap resubmit: {results}")
    return results


def inspect(url):
    """Read-only: is this URL on Google yet? (used in the next run's report)"""
    try:
        r = requests.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", headers=_h(),
                          json={"inspectionUrl": url, "siteUrl": config.SC_PROPERTY}, timeout=30)
        r.raise_for_status()
        res = r.json()["inspectionResult"]["indexStatusResult"]
        return res.get("coverageState", "unknown")
    except Exception as e:
        return f"check failed ({e})"


# ---------- pages (glossary explainers) ----------
def live_pages_full():
    """Every live page, following Blogger's page-by-page listing (the site has hundreds of glossary pages)."""
    items, token = [], None
    for _ in range(40):
        params = {"status": "live", "fetchBodies": "true", "maxResults": 100,
                  "fields": "items(id,title,url,content,updated),nextPageToken"}
        if token:
            params["pageToken"] = token
        r = requests.get(f"{BLOG}/pages", headers=_h(), timeout=60, params=params)
        r.raise_for_status()
        j = r.json()
        items += j.get("items", [])
        token = j.get("nextPageToken")
        if not token:
            break
    return items


def get_page(page_id):
    r = requests.get(f"{BLOG}/pages/{page_id}", headers=_h(), timeout=30)
    r.raise_for_status()
    return r.json()


def publish_page(title, slug_words, html, draft=False):
    """Same slug trick as posts: first publish with the slug words as title, then set the real title."""
    r = requests.post(f"{BLOG}/pages", headers=_h(), params={"isDraft": str(draft).lower()}, timeout=60,
                      json={"kind": "blogger#page", "title": title if draft else slug_words.title(),
                            "content": html})
    if r.status_code >= 300:
        log(f"page insert failed: {r.text[:300]}")
        r.raise_for_status()
    page = r.json()
    if draft:
        return page
    r2 = requests.patch(f"{BLOG}/pages/{page['id']}", headers=_h(), json={"title": title}, timeout=60)
    r2.raise_for_status()
    return r2.json()


def update_page(page_id, html):
    r = requests.patch(f"{BLOG}/pages/{page_id}", headers=_h(), json={"content": html}, timeout=60)
    r.raise_for_status()
    return r.json()


# ---------- posts ----------
def get_post(post_id):
    r = requests.get(f"{BLOG}/posts/{post_id}", headers=_h(), timeout=30)
    r.raise_for_status()
    return r.json()


def update_post(post_id, **fields):
    r = requests.patch(f"{BLOG}/posts/{post_id}", headers=_h(), json=fields, timeout=60)
    r.raise_for_status()
    return r.json()


def republish_post(post_id):
    r = requests.post(f"{BLOG}/posts/{post_id}/publish", headers=_h(), timeout=30)
    r.raise_for_status()
    return r.json()


def publish_draft(post_id, title, slug_words):
    """Publish a draft with the short slug URL (same trick as publish_post), then restore the real title."""
    requests.patch(f"{BLOG}/posts/{post_id}", headers=_h(), json={"title": slug_words.title()}, timeout=60).raise_for_status()
    requests.post(f"{BLOG}/posts/{post_id}/publish", headers=_h(), timeout=60).raise_for_status()
    r = requests.patch(f"{BLOG}/posts/{post_id}", headers=_h(), json={"title": title}, timeout=60)
    r.raise_for_status()
    return r.json()


def revert_post(post_id):
    r = requests.post(f"{BLOG}/posts/{post_id}/revert", headers=_h(), timeout=30)
    r.raise_for_status()
    return r.json()


def all_posts(with_bodies=True):
    """Every live post (used by the archive audit). 500 per request, so ~8 requests for the archive."""
    out, page = [], None
    while True:
        params = {"maxResults": 500, "fetchBodies": str(with_bodies).lower(), "status": "live",
                  "fields": "nextPageToken,items(id,title,url,labels,published,updated,content)"}
        if page:
            params["pageToken"] = page
        r = requests.get(f"{BLOG}/posts", headers=_h(), params=params, timeout=120)
        r.raise_for_status()
        j = r.json()
        out += j.get("items", [])
        page = j.get("nextPageToken")
        if not page:
            return out


# ---------- Search Console data ----------
def search_analytics(days, dimensions, limit=1000, start=None, end=None):
    from datetime import date, timedelta
    end = end or (date.today() - timedelta(days=2))
    start = start or (end - timedelta(days=days))
    site = urllib.parse.quote(config.SC_PROPERTY, safe="")
    rows, offset = [], 0
    while True:
        r = requests.post(f"https://www.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query",
                          headers=_h(), timeout=60,
                          json={"startDate": str(start), "endDate": str(end), "dimensions": dimensions,
                                "rowLimit": min(limit, 25000), "startRow": offset})
        r.raise_for_status()
        batch = r.json().get("rows", [])
        rows += batch
        if len(batch) < min(limit, 25000) or len(rows) >= limit:
            return rows
        offset += len(batch)


def inspect_full(url):
    """Read-only URL Inspection (Google allows 2,000 a day per property)."""
    for attempt in range(2):
        r = requests.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", headers=_h(),
                          json={"inspectionUrl": url, "siteUrl": config.SC_PROPERTY}, timeout=30)
        if r.status_code != 401:
            break
        token(force=True)
    if r.status_code == 429:
        raise RuntimeError("inspection quota reached")
    r.raise_for_status()
    res = r.json()["inspectionResult"]["indexStatusResult"]
    return {"verdict": res.get("verdict"), "coverage": res.get("coverageState"),
            "last_crawl": res.get("lastCrawlTime")}
