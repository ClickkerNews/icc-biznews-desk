"""Photo audit for robot stories: Gemini looks at each cover photo, the owner gets a report, and once
PHOTO_FIX_APPROVED is "true" the flagged photos are replaced (new photo under the current rules, or the
branded card). Every post is backed up before it is changed.

Run:  python -m desk.photo_audit
"""
import html as H
import io
import os
import re
import time

import requests

from . import config, google, images, report, vision, writer
from .util import log, load_json, save_json, now_ist, slugify

DIR = "state/photo_audit"
RESULTS = f"{DIR}/results.json"
FIX_LIMIT = int(os.getenv("PHOTO_FIX_LIMIT", "15"))   # fixes per run, to stay inside free API limits

QUERIES = """Give 3 short stock-photo searches (2-4 words each) for a GENERIC real photo for this Indian BFSI
news headline. Never name a company, bank, regulator or person. Prefer Indian settings; never foreign landmarks
or flags. Examples: "rupee notes", "bank branch India", "Mumbai skyline", "stock market screen",
"insurance documents", "mobile payment India".
Headline: "{title}"
Return ONLY JSON: {{"queries": ["", "", ""]}}"""

CREDIT_RE = re.compile(r'<p style="[^"]*">Cover (?:photo|image):.*?</p>', re.S)


def _stories(history):
    return [h for h in history if h.get("kind", "story") == "story" and h.get("status") == "live" and h.get("post_id")]


def _first_img(content):
    m = re.search(r'<img[^>]*src="([^"]+)"', content or "")
    return m.group(1) if m else None


def audit(history, results):
    todo = [h for h in _stories(history) if str(h["post_id"]) not in results]
    log(f"photo audit: {len(todo)} stories to check ({len(results)} already checked)")
    misses = 0
    for h in todo:
        pid = str(h["post_id"])
        if h.get("image_site") == "ICC BizNews":  # branded card: nothing to judge
            results[pid] = {"title": h["title"], "url": h.get("url"), "ok": True, "seen": "branded card",
                            "problems": [], "checked": now_ist().isoformat()}
            continue
        try:
            post = google.get_post(pid)
            src = _first_img(post.get("content"))
            if not src:
                results[pid] = {"title": h["title"], "url": h.get("url"), "ok": False, "seen": "no image",
                                "problems": ["post has no cover image"], "checked": now_ist().isoformat()}
                continue
            r = requests.get(src, timeout=40)
            r.raise_for_status()
            v = vision.check(r.content, post.get("title") or h["title"])
        except Exception as e:
            log(f"audit failed for {pid}: {e}")
            continue
        if v is None:
            misses += 1
            if misses >= 3:
                log("no vision model answered 3 times in a row: stopping, the rest continue next run")
                break
            log("no vision model answered: waiting a minute, then the next story")
            time.sleep(60)
            continue
        misses = 0
        results[pid] = {"title": post.get("title") or h["title"], "url": h.get("url"), "ok": v["ok"],
                        "seen": v.get("seen", ""), "problems": v["problems"], "src": src,
                        "checked": now_ist().isoformat()}
        log(f"{'OK ' if v['ok'] else 'BAD'} {h['title'][:60]} | {v.get('seen', '')}")
        save_json(RESULTS, results)
        time.sleep(2)  # stay well inside the free per-minute limits
    save_json(RESULTS, results)


def fix_one(pid, res, history):
    post = google.get_post(pid)
    content = post["content"]
    old_src = _first_img(content)
    if not old_src:
        return "no image in post"
    entry = next((h for h in history if str(h.get("post_id")) == pid), {})
    title = post.get("title") or res["title"]
    try:
        q = writer.ask_json(QUERIES.format(title=title), budget=60).get("queries") or []
    except Exception:
        q = []
    q = [x for x in q if x] + ["Mumbai skyline"]
    section = entry.get("section") or "banking"
    now = now_ist()
    slug = slugify(title, 6) + f"-fix{now:%d%H%M}"
    img = images.make_image(q, slug, f"{now:%Y/%m}", section, title)
    if img and img.get("library"):
        from . import library
        from .builder import S_CREDIT, LIBRARY_CREDIT
        os.makedirs(f"{DIR}/backup", exist_ok=True)
        with open(f"{DIR}/backup/{pid}.html", "w", encoding="utf-8") as f:
            f.write(content)
        new = content.replace(old_src, img["hosted_url"], 1)
        line = f'<p style="{S_CREDIT}">{LIBRARY_CREDIT}</p>'
        new = CREDIT_RE.sub(line, new, count=1) if CREDIT_RE.search(new) else new.rstrip() + "\n" + line
        google.update_post(pid, content=new)
        library.remember(img["library"], pid)
        if entry:
            entry.update({"image": img["hosted_url"], "image_by": None, "image_site": "ICC BizNews",
                          "image_library": img["library"], "image_credit_url": "", "image_site_url": "",
                          "photo_fixed": now.isoformat()})
        res.update({"fixed": now.isoformat(), "new_src": img["hosted_url"], "new_credit": f"library: {img['library']}"})
        return None
    if not img or not img.get("hosted_url"):
        return "could not host a new image"
    os.makedirs(f"{DIR}/backup", exist_ok=True)
    with open(f"{DIR}/backup/{pid}.html", "w", encoding="utf-8") as f:
        f.write(content)
    new = content.replace(old_src, img["hosted_url"], 1)
    if img.get("fallback"):
        new = CREDIT_RE.sub("", new, count=1)
        credit = "branded card"
    else:
        link = (f'<a href="{H.escape(img["credit_url"] or "")}" rel="nofollow noopener" target="_blank">'
                f'{H.escape(img["by"])}</a> / <a href="{H.escape(img["site_url"] or "")}" rel="nofollow noopener" '
                f'target="_blank">{H.escape(img["site"])}</a>')
        if img.get("licence"):
            link += f" ({H.escape(img['licence'])})"
        from .builder import S_CREDIT
        line = f'<p style="{S_CREDIT}">Cover photo: {link}</p>'
        new = CREDIT_RE.sub(line, new, count=1) if CREDIT_RE.search(new) else new + "\n" + line
        credit = f"{img['by']} / {img['site']}"
    google.update_post(pid, content=new)
    if entry:
        entry.update({"image": img["hosted_url"], "image_by": None if img.get("fallback") else img.get("by"),
                      "image_site": img.get("site"), "image_credit_url": img.get("credit_url"),
                      "image_site_url": img.get("site_url"), "photo_fixed": now.isoformat()})
    res.update({"fixed": now.isoformat(), "new_src": img["hosted_url"], "new_credit": credit})
    return None


def main():
    history = load_json(config.STATE_FILE, [])
    results = load_json(RESULTS, {})
    audit(history, results)
    bad = {pid: r for pid, r in results.items() if not r.get("ok") and not r.get("fixed")}
    approved = os.getenv("PHOTO_FIX_APPROVED", "").strip().lower() == "true"
    fixed, failed = [], []
    if approved:
        for pid, res in list(bad.items())[:FIX_LIMIT]:
            try:
                err = fix_one(pid, res, history)
            except Exception as e:
                err = str(e)
            if err:
                failed.append((res, err))
                log(f"fix failed for {pid}: {err}")
            else:
                fixed.append(res)
                log(f"fixed: {res['title'][:60]} -> {res['new_credit']}")
            save_json(RESULTS, results)
            save_json(config.STATE_FILE, history)
    still = [r for r in results.values() if not r.get("ok") and not r.get("fixed")]
    checked = len(results)
    lines = [f"Photos checked so far: {checked} robot stories. Problems still open: {len(still)}.", ""]
    if fixed:
        lines += ["## Fixed in this run"] + [f"- [{r['title']}]({r['url']}) -> {r['new_credit']}" for r in fixed] + [""]
    if failed:
        lines += ["## Could not fix"] + [f"- [{r['title']}]({r['url']}): {e}" for r, e in failed] + [""]
    if still:
        lines += ["## Photos that need replacing"]
        for r in still:
            lines.append(f"- [{r['title']}]({r['url']})  \n  Shows: {r.get('seen', '')}  \n  Problem: "
                         f"{'; '.join(r.get('problems') or [])}")
            if r.get("src"):
                lines.append(f"  \n  ![current photo]({r['src']})")
        lines.append("")
    if not approved:
        lines.append("Nothing was changed. To let the robot replace these photos, set the repository variable "
                     "PHOTO_FIX_APPROVED to true and run the Photo audit workflow again. Each post is backed up "
                     "in state/photo_audit/backup before it is changed.")
    report.issue(f"Photo audit {now_ist():%d %b %H:%M}: {len(still)} to fix" + (f", {len(fixed)} fixed" if fixed else ""),
                 "\n".join(lines), ["desk-report", "photo-audit"])
    save_json(RESULTS, results)
    save_json(config.STATE_FILE, history)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
