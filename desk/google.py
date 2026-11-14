"""Blogger and Search Console API calls (OAuth refresh token from GitHub Secrets)."""
import urllib.parse

import requests

from . import config
from .util import log, need_env

_token = None


def token():
    global _token
    if _token:
        return _token
    r = requests.post("https://oauth2.googleapis.com/token", timeout=30, data={
        "client_id": need_env("GOOGLE_CLIENT_ID"), "client_secret": need_env("GOOGLE_CLIENT_SECRET"),
        "refresh_token": need_env("GOOGLE_REFRESH_TOKEN"), "grant_type": "refresh_token"})
    if r.status_code != 200:
        log(f"Google sign-in failed: {r.text[:300]}")
        r.raise_for_status()
    _token = r.json()["access_token"]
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
    r = requests.get(f"{BLOG}/pages", headers=_h(), timeout=30,
                     params={"status": "live", "fetchBodies": "false", "fields": "items(title,url)"})
    r.raise_for_status()
    return r.json().get("items", [])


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
    for sm in [f"{config.SITE}/sitemap.xml", f"{config.SITE}/sitemap-pages.xml"]:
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
