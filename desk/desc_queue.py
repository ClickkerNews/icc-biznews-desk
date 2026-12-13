"""List of Blogger 'Search description' texts for the ICC Description Filler Chrome extension.

Blogger's API cannot set a post's Search description, so the robot writes the ready-made text to
descriptions.json in the public media repo; the extension fills it in through the Blogger editor."""
import base64
import json
import os
import re

import requests

from . import config, google, writer
from .util import log, now_ist, load_json, save_json, fix_mojibake

PATH = "descriptions.json"
DONE_FILE = "state/desc_done.json"  # posts that already have their own description: never queued again
API = f"https://api.github.com/repos/{config.MEDIA_REPO}/contents/{PATH}"

SHORTEN = """Write a Google search description (meta description) for this ICC BizNews article.
120-150 characters, one sentence, plain text, facts only from the text below, include the main subject.
Return ONLY JSON: {{"description": ""}}

TITLE: {title}
TEXT: {text}"""


def _headers():
    return {"Authorization": f"Bearer {os.getenv('MEDIA_TOKEN', '')}", "Accept": "application/vnd.github+json"}


def load():
    r = requests.get(API, headers=_headers(), timeout=30, params={"ref": config.MEDIA_BRANCH})
    if r.status_code == 404:
        return [], None
    r.raise_for_status()
    j = r.json()
    return json.loads(base64.b64decode(j["content"]).decode("utf-8")), j["sha"]


def save(items, sha):
    body = {"message": "descriptions list update", "branch": config.MEDIA_BRANCH,
            "content": base64.b64encode(json.dumps(items, ensure_ascii=False, indent=1).encode("utf-8")).decode()}
    if sha:
        body["sha"] = sha
    r = requests.put(API, headers=_headers(), timeout=30, json=body)
    r.raise_for_status()


def clean(desc):
    desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", desc or "")).strip()
    if len(desc) > 150:
        desc = desc[:147].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return fix_mojibake(desc)


def item(h, desc):
    return {"post_id": str(h["post_id"]), "title": fix_mojibake(h.get("title", "")), "url": h.get("url", ""),
            "edit_url": f"https://www.blogger.com/blog/post/edit/{config.BLOG_ID}/{h['post_id']}",
            "description": clean(desc), "added": now_ist().isoformat(timespec="minutes")}


def _from_post(h):
    """For older stories: build a description from the published synopsis."""
    html = google.get_post(str(h["post_id"])).get("content", "")
    m = re.search(r'<p style="[^"]*background:#f5f1e8[^"]*">(.*?)</p>', html, re.S)
    text = re.sub(r"<[^>]+>", " ", m.group(1) if m else html)[:1500]
    text = re.sub(r"^\s*Synopsis:\s*", "", text)
    try:
        out = writer.ask_json(SHORTEN.format(title=h.get("title", ""), text=text), budget=60)
        return out.get("description") or text
    except Exception:
        return text


def _archive(items, have):
    """Older posts we are keeping (traffic first): a few per run, as set by DESC_ARCHIVE_PER_RUN."""
    import csv
    import time
    n = int(os.getenv("DESC_ARCHIVE_PER_RUN") or "20")  # unset = 20 a run (about 100 a day)
    path, done_path = "state/audit/audit.csv", "state/audit/done.json"
    if n <= 0 or not os.path.exists(path):
        return 0
    done = json.load(open(done_path)) if os.path.exists(done_path) else {}
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8"))
            if str(r.get("post_id")) not in have and (r.get("action") == "fix" or
                                                     (r.get("action") == "rewrite" and r.get("post_id") in done))]
    rows.sort(key=lambda r: (-int(r.get("clicks") or 0), -int(r.get("impressions") or 0)))
    added = 0
    for r in rows[:n]:
        try:
            h = {"post_id": r["post_id"], "title": r.get("title", ""), "url": r.get("url", "")}
            desc = _from_post(h)
            if desc and len(desc) >= 60:
                items.append(item(h, desc))
                have.add(str(r["post_id"]))
                added += 1
            time.sleep(3)
        except Exception as e:
            log(f"descriptions list: archive post skipped ({r.get('title')}): {e}")
    return added


DEFAULT_MARK = None
GONE = "__gone__"  # the post is no longer on the live site (unpublished, reverted to draft or deleted)


def _live_description(url):
    """The search description the live page carries now ('' if the page has none of its own)."""
    global DEFAULT_MARK
    if DEFAULT_MARK is None:
        try:
            home = requests.get(f"{config.SITE}/", timeout=20).text
            m = re.search(r'<meta content=["\']([^"\']*)["\'] name=["\']description["\']', home) or \
                re.search(r'<meta name=["\']description["\'] content=["\']([^"\']*)["\']', home)
            DEFAULT_MARK = (m.group(1) if m else "").strip()
        except Exception:
            DEFAULT_MARK = ""
    r = requests.get(url, timeout=20)
    if r.status_code == 404:
        return GONE
    html = r.text
    m = re.search(r'<meta content=["\']([^"\']*)["\'] name=["\']description["\']', html) or \
        re.search(r'<meta name=["\']description["\'] content=["\']([^"\']*)["\']', html)
    d = (m.group(1) if m else "").strip()
    return "" if not d or d == DEFAULT_MARK else d


def prune(items, limit=None):
    """Drop list entries whose post already has its own search description (filled earlier, or edited by
    hand in Blogger), so the Description Filler can never overwrite a description someone changed."""
    import time
    cur_file = "state/desc_prune_cursor.json"
    first = not os.path.exists(cur_file)
    limit = limit or (len(items) if first else int(os.getenv("DESC_PRUNE_PER_RUN") or "60"))
    # newest entries are always checked; older ones in turns (a moving window), so every entry is rechecked
    start = load_json(cur_file, {"at": 0}).get("at", 0)
    n = len(items)
    newest = set(range(max(0, n - 15), n))
    window = {(start + k) % n for k in range(min(limit, n))} if n else set()
    to_check = newest | window
    save_json(cur_file, {"at": (start + limit) % n if n else 0})
    keep, dropped = [], []
    for idx, it in reversed(list(enumerate(items))):
        if idx not in to_check or not it.get("url"):
            keep.append(it)
            continue
        try:
            live = _live_description(it["url"])
        except Exception:
            keep.append(it)
            continue
        if live == GONE:
            dropped.append(str(it.get("post_id")))
            log(f"descriptions list: dropped (post is not on the live site) {it.get('title', '')[:60]}")
        elif live:
            dropped.append(str(it.get("post_id")))
            log(f"descriptions list: dropped (post already has a description) {it.get('title', '')[:60]}")
        else:
            keep.append(it)
        time.sleep(0.5)
    keep.reverse()
    return keep, dropped


def sync(history):
    """Make sure every live robot story is on the list (new ones carry the writer's description)."""
    if not os.getenv("MEDIA_TOKEN"):
        return
    try:
        items, sha = load()
        done = set(load_json(DONE_FILE, []))
        have = {i["post_id"] for i in items} | done
        added = 0
        for h in history:
            if h.get("kind", "story") != "story" or h.get("status") != "live" or not h.get("post_id"):
                continue
            if str(h["post_id"]) in have:
                continue
            try:
                desc = h.get("description") or _from_post(h)
            except Exception as e:  # e.g. a story that was deleted in Blogger
                log(f"descriptions list: skipped {h.get('title')}: {e}")
                continue
            if desc:
                items.append(item(h, desc))
                have.add(str(h["post_id"]))
                added += 1
        added += _archive(items, have)
        items, dropped = prune(items)
        if dropped:
            save_json(DONE_FILE, sorted(done | set(dropped)))
        if added or dropped:
            save(items[-3000:], sha)
            log(f"descriptions list: {added} added, {len(dropped)} dropped")
    except Exception as e:
        log(f"descriptions list failed: {e}")
    try:
        sync_pages()
    except Exception as e:
        log(f"page descriptions failed: {e}")


# ---------------------------------------------------------------- Blogger pages (glossary, team, policy pages)
# Same idea as posts: the robot writes a Search description for every live page that has none (or only its title)
# and puts it on page_descriptions.json in the media repo; the Description Filler extension types it into Blogger.
# Pages found to have a real description are remembered in page_desc_checked.json so they are not fetched again.
PAGES_FILE = "page_descriptions.json"
CHECKED_FILE = "page_desc_checked.json"

PAGE_PROMPT = """Write a Google search description (meta description) for this page on ICC BizNews, a business and
banking news site. 120-150 characters, one sentence, plain text, facts only from the text below, start with the
page's subject. Return ONLY JSON: {{"description": ""}}

PAGE TITLE: {title}
PAGE TEXT: {text}"""


def _media_load(path, default):
    api = f"https://api.github.com/repos/{config.MEDIA_REPO}/contents/{path}"
    r = requests.get(api, headers=_headers(), timeout=30, params={"ref": config.MEDIA_BRANCH})
    if r.status_code == 404:
        return default, None
    r.raise_for_status()
    j = r.json()
    return json.loads(base64.b64decode(j["content"]).decode("utf-8")), j["sha"]


def _media_save(path, data, sha, message):
    api = f"https://api.github.com/repos/{config.MEDIA_REPO}/contents/{path}"
    body = {"message": message, "branch": config.MEDIA_BRANCH,
            "content": base64.b64encode(json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")).decode()}
    if sha:
        body["sha"] = sha
    r = requests.put(api, headers=_headers(), timeout=30, json=body)
    r.raise_for_status()


def _page_item(p, desc):
    return {"post_id": "page-" + str(p["id"]), "kind": "page", "title": fix_mojibake(p.get("title", "")),
            "url": p.get("url", ""),
            "edit_url": f"https://www.blogger.com/blog/page/edit/{config.BLOG_ID}/{p['id']}",
            "description": clean(desc), "added": now_ist().isoformat(timespec="minutes")}


def _page_needs(p):
    """'' if the live page already has its own real description; otherwise why it needs one."""
    live = _live_description(p["url"])
    if live == GONE:
        return GONE
    title = (p.get("title") or "").strip()
    if live and live != title and len(live) >= 40:     # same rule as the extension: title-only or <40 = missing
        return ""
    return "weak" if live else "none"


def _page_desc(p):
    text = re.sub(r"<!--.*?-->|<(script|style)[^>]*>.*?</\1>", " ", p.get("content") or "", flags=re.S)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()[:1500]
    if len(text) < 80:            # an empty or near-empty page: nothing true to describe
        log(f"page descriptions: page text too short ({len(text)} characters)")
        return ""
    lengths = []
    for target in ("120-150 characters", "110-140 characters (strictly under 140)",
                   "90-120 characters (strictly under 120)"):
        # never cut a sentence: a description that is too long (or too short) is asked for again, shorter
        out = writer.ask_json(PAGE_PROMPT.replace("120-150 characters", target).format(
            title=p.get("title", ""), text=text), budget=60)
        raw = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", (out or {}).get("description") or "")).strip()
        if 60 <= len(raw) <= 150:
            return fix_mojibake(raw)
        lengths.append(len(raw))
    log(f"page descriptions: AI answers had {lengths} characters (need 60-150)")
    return ""


def sync_pages(limit=None):
    """Add descriptions for live pages that have none; drop listed pages that have one now. Returns (added, dropped)."""
    import time
    limit = int(limit if limit is not None else (os.getenv("DESC_PAGES_PER_RUN") or "10"))
    if not os.getenv("MEDIA_TOKEN") or limit <= 0:
        return 0, 0
    items, sha = _media_load(PAGES_FILE, [])
    start = {i["post_id"]: i.get("description") for i in items}     # to merge our changes on save
    checked, csha = _media_load(CHECKED_FILE, [])
    checked = set(checked)
    listed = {i["post_id"] for i in items}
    # 1) listed pages that got their description (filled by the extension or by hand), or were removed: drop them
    import random
    to_check = set(range(len(items))) if limit >= 100 else set(random.sample(range(len(items)), min(25, len(items))))
    to_check |= {n for n, it in enumerate(items) if str(it.get("description", "")).endswith("...")}
    keep, dropped = [], 0
    for n, it in enumerate(items):
        if n not in to_check:          # an hourly run re-checks 25 listed pages; the button run checks all
            keep.append(it)
            continue
        if str(it.get("description", "")).endswith("..."):   # a cut-off description: drop it, it is written again
            dropped += 1
            continue
        try:
            pid = it["post_id"].replace("page-", "")
            need = _page_needs({"url": it["url"], "title": it.get("title", ""), "id": pid})
        except Exception:
            keep.append(it)
            continue
        if need == "":
            checked.add(pid)
            dropped += 1
        elif need == GONE:
            dropped += 1
        else:
            keep.append(it)
        time.sleep(0.3)
    items = keep
    listed = {i["post_id"] for i in items}
    # 2) new or unchecked pages: check the live page; write a description where it is missing
    added, looked = 0, 0
    try:
        pages = google.live_pages_full()
    except Exception as e:
        log(f"page descriptions: page list failed: {e}")
        pages = []
    for p in pages:
        if looked >= limit:
            break
        pid = str(p.get("id") or "")
        if not pid or not p.get("url") or pid in checked or "page-" + pid in listed:
            continue
        looked += 1
        try:
            need = _page_needs(p)
            if need == "":
                checked.add(pid)
                continue
            if need == GONE:
                continue
            desc = _page_desc(p)
            if desc:
                items.insert(0, _page_item(p, desc))
                listed.add("page-" + pid)
                added += 1
            else:
                log(f"page descriptions: no description written for {p.get('title', '')[:60]}")
            time.sleep(2)
        except Exception as e:
            log(f"page descriptions: skipped {p.get('title', '')[:60]}: {e}")
    if added or dropped:
        # another run (the hourly desk) may have saved the list meanwhile: merge our changes into the newest copy
        new_items = {i["post_id"]: i for i in items if start.get(i["post_id"]) != i.get("description")}
        gone = set(start) - {i["post_id"] for i in items}
        for attempt in range(4):
            cur, cur_sha = _media_load(PAGES_FILE, [])
            merged = list(new_items.values()) + [i for i in cur if i["post_id"] not in gone
                                                 and i["post_id"] not in new_items]
            try:
                _media_save(PAGES_FILE, merged, cur_sha, "page descriptions list update")
                items = merged
                break
            except requests.HTTPError as e:
                if attempt == 3 or e.response is None or e.response.status_code not in (409, 422):
                    raise
                time.sleep(3)
    for attempt in range(4):
        cur, cur_sha = _media_load(CHECKED_FILE, [])
        both = set(cur) | checked
        if both == set(cur):
            break
        try:
            _media_save(CHECKED_FILE, sorted(both), cur_sha, "pages with their own description")
            break
        except requests.HTTPError as e:
            if attempt == 3 or e.response is None or e.response.status_code not in (409, 422):
                raise
            time.sleep(3)
    log(f"page descriptions: {added} added, {dropped} dropped, {looked} pages checked, {len(items)} waiting")
    return added, dropped
