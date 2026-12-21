"""One-off: remove links that point to pages taken off the site (21 Dec 2026).

The 970 pages in state/prune_done.json are drafts now, so a link to one of them is a dead end for readers and for
Google. This finds every live post and page that still links to one and keeps the link's words but drops the link.
mode=check : lists what would change (changes nothing).
mode=apply : saves each changed post/page once and records it in state/unlink_done.json.
Run: python -m desk.unlink_gone check | apply
"""
import re
import sys
import time

import requests

from . import google
from .util import log, load_json, save_json

GONE = "state/prune_done.json"
DONE = "state/unlink_done.json"
LINK = re.compile(r"<a\b[^>]*?\bhref\s*=\s*([\"'])(.*?)\1[^>]*>(.*?)</a\s*>", re.I | re.S)


def _path(href):
    return re.sub(r"^https?://(www\.)?iccbiznews\.com", "", (href or "").strip()).split("?")[0].split("#")[0]


def strip_dead(html, gone):
    """(new_html, number of links removed): each link to a removed page becomes its plain words."""
    n = 0

    def fix(m):
        nonlocal n
        if _path(m.group(2)) in gone:
            n += 1
            return m.group(3)
        return m.group(0)

    return LINK.sub(fix, html or ""), n


def main(mode):
    gone = set(load_json(GONE, {}).keys())
    done = load_json(DONE, {})
    log(f"{len(gone)} removed pages")
    items = [("post", p) for p in google.all_posts(with_bodies=True)] + \
            [("page", p) for p in google.live_pages_full()]
    changed = links = 0
    for kind, it in items:
        new, n = strip_dead(it.get("content", ""), gone)
        if not n:
            continue
        changed += 1
        links += n
        path = _path(it.get("url"))
        if mode != "apply":
            log(f"would fix {kind} ({n} links): {path}")
            continue
        try:
            if kind == "post":
                google.update_post(it["id"], content=new)
            else:
                google.update_page(it["id"], new)
            done[path] = {"id": it["id"], "kind": kind, "links": n}
            save_json(DONE, done)
            log(f"fixed {kind} ({n} links): {path}")
            time.sleep(0.5)
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            if code in (403, 429):
                log(f"Blogger limit reached ({code}); stopping, run again later")
                break
            log(f"fix failed for {path}: {e}")
    log(f"{mode}: {changed} posts/pages with {links} dead links" + (" fixed" if mode == "apply" else " to fix"))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "check")
