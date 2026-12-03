"""Swap old covers: replace the stock photo or navy card on robot stories with an AI library image.

Only the cover image and its credit line change; the text, web address and date stay the same. Every post
is backed up in state/cover_swap/backup before it is changed. Without approval a run changes 5 posts (a
trial); with the repository variable COVER_SWAP_APPROVED set to "true" it changes COVER_SWAP_LIMIT (20).

Run:  python -m desk.cover_swap
"""
import html as H
import os
import re
import time

from . import config, google, library, report
from .builder import S_CREDIT, LIBRARY_CREDIT
from .util import log, load_json, save_json, now_ist

DIR = "state/cover_swap"
RESULTS = f"{DIR}/results.json"
OLD_HOSTS = ("cdn.jsdelivr.net", "raw.githubusercontent.com", "images.unsplash.com", "pixabay.com",
             "images.pexels.com", "upload.wikimedia.org")
CREDIT_RE = re.compile(r'<p style="[^"]*">Cover (?:photo|image):.*?</p>', re.S)


def _first_img(content):
    m = re.search(r'<img[^>]*src="([^"]+)"', content or "")
    return m.group(1) if m else None


def _summary(content):
    m = re.search(r"<p[^>]*>(.*?)</p>", content or "", re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", H.unescape(m.group(1) if m else ""))).strip()[:400]


def main():
    approved = os.getenv("COVER_SWAP_APPROVED", "").strip().lower() == "true"
    limit = int(os.getenv("COVER_SWAP_LIMIT") or "20") if approved else 5
    history = load_json(config.STATE_FILE, [])
    results = load_json(RESULTS, {})
    todo = [h for h in history if h.get("kind", "story") == "story" and h.get("status") == "live"
            and h.get("post_id") and str(h["post_id"]) not in results]
    todo.sort(key=lambda h: h.get("time", ""), reverse=True)  # newest stories first
    log(f"cover swap: {len(todo)} robot stories not checked yet; changing up to {limit} this run")
    os.makedirs(f"{DIR}/backup", exist_ok=True)
    changed, failed, skipped = [], [], 0
    chosen = set()
    for h in todo:
        if len(changed) >= limit:
            break
        pid = str(h["post_id"])
        try:
            post = google.get_post(pid)
        except Exception as e:
            if "404" in str(e):
                results[pid] = {"title": h.get("title"), "skipped": "post deleted"}
                continue
            failed.append((h, str(e)))
            continue
        content = post.get("content", "")
        old_src = _first_img(content)
        if not old_src or not any(x in old_src for x in OLD_HOSTS):
            results[pid] = {"title": post.get("title"), "skipped": "cover already on Blogger or no cover"}
            skipped += 1
            continue
        title = post.get("title") or h.get("title", "")
        img = library.image_for(title, _summary(content), h.get("section", ""),
                                avoid=library.ever_used() | chosen)
        if not img:
            failed.append((h, "no library image available"))
            continue
        with open(f"{DIR}/backup/{pid}.html", "w", encoding="utf-8") as f:
            f.write(content)
        new = content.replace(old_src, img["hosted_url"], 1)
        line = f'<p style="{S_CREDIT}">{LIBRARY_CREDIT}</p>'
        new = CREDIT_RE.sub(line, new, count=1) if CREDIT_RE.search(new) else new.rstrip() + "\n" + line
        try:
            google.update_post(pid, content=new)
        except Exception as e:
            failed.append((h, str(e)))
            continue
        chosen.add(img["library"])
        published = (post.get("published") or h.get("time") or "")[:10] or None
        library.remember(img["library"], pid, date=published)  # dated by the story, so new stories aren't blocked
        h.update({"image": img["hosted_url"], "image_by": None, "image_site": "ICC BizNews",
                  "image_library": img["library"], "image_credit_url": "", "image_site_url": "",
                  "cover_swapped": now_ist().isoformat()})
        results[pid] = {"title": title, "url": post.get("url") or h.get("url"), "old": old_src,
                        "new": img["hosted_url"], "image": img["library"], "time": now_ist().isoformat()}
        changed.append(results[pid])
        log(f"swapped: {title[:60]} -> {img['library']}")
        save_json(RESULTS, results)
        save_json(config.STATE_FILE, history)
        time.sleep(1)
    save_json(RESULTS, results)
    save_json(config.STATE_FILE, history)

    left = len([h for h in todo if str(h["post_id"]) not in results])
    lines = [f"Covers changed in this run: {len(changed)}. Robot stories still to check: {left}.", ""]
    if changed:
        lines.append("## Changed")
        for r in changed:
            lines += [f"- [{r['title']}]({r['url']}) -> **{r['image']}**  ",
                      f"  ![new]({r['new']}) &nbsp; was: ![old]({r['old']})"]
        lines.append("")
    if failed:
        lines += ["## Could not change"] + [f"- {h.get('title')}: {e}" for h, e in failed] + [""]
    if skipped:
        lines.append(f"{skipped} stories already had a Blogger-hosted cover and were left alone.")
    if not approved:
        lines.append("\nThis was a trial (5 posts at most). If these look right, set the repository variable "
                     "COVER_SWAP_APPROVED to true and run 'Swap old covers' again: it then changes 20 posts a run. "
                     "Every changed post is backed up in state/cover_swap/backup.")
    report.issue(f"Cover swap {now_ist():%d %b %H:%M}: {len(changed)} changed, {left} to go",
                 "\n".join(lines), ["desk-report", "cover-swap"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
