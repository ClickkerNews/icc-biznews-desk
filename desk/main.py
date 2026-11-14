"""ICC BizNews Desk: find the hottest BFSI story, write it, illustrate it, publish it, tell Google."""
import os
import sys
import traceback

from . import config, gates, google, images, report
from .builder import build_html, glossary_map, related
from .research import gather_sources
from .topics import find_topics
from .util import log, load_json, save_json, now_ist, slugify
from .writer import write_story

GENERIC_PHOTO = {"insurance": "Indian family", "RBI": "Mumbai skyline", "banking": "bank branch India",
                 "NBFC": "Indian small business", "fintech": "mobile payment India",
                 "Indian stock market": "stock market screen", "mutual funds": "investment chart",
                 "Indian economy": "Mumbai skyline", "IRDAI": "insurance documents"}


def fix_labels(labels):
    section = {l.lower(): l for l in config.SECTION_LABELS}
    out = []
    for l in labels or []:
        l = (l or "").strip()
        if not l:
            continue
        l = section.get(l.lower(), l)
        if l not in out and len(l) <= 40:
            out.append(l)
    if not any(l in config.SECTION_LABELS for l in out):
        out.insert(0, "banking")
    return out[:6]


def index_status(history):
    lines = []
    for h in history[-6:]:
        if h.get("status") == "live" and h.get("url") and h.get("index") != "Submitted and indexed":
            h["index"] = google.inspect(h["url"])
            lines.append(f"- {h['title']}: {h['index']}")
    return lines


def run():
    if config.PAUSED:
        log("DESK_PAUSED is true: nothing to do.")
        return 0
    history = load_json(config.STATE_FILE, [])
    posts = google.recent_posts()
    pages = google.live_pages()
    terms = glossary_map(pages)
    covered = [p["title"] for p in posts] + [h["topic"] for h in history[-60:]]
    topics = find_topics(covered)
    if not topics:
        report.issue(f"Desk run {now_ist():%d %b %H:%M}: no suitable topic", "No BFSI topic passed the filters.",
                     ["desk-report"])
        return 0
    index_lines = index_status(history)
    published = 0
    for topic in topics[:6]:
        if published >= config.STORIES_PER_RUN:
            break
        sources = gather_sources(topic)
        if len(sources) < 2 and not any(s["official"] for s in sources):
            log("not enough readable sources, next topic")
            continue
        try:
            story = write_story(topic, sources)
            title = story["titles"][story.get("best_title_index", 0)].strip()
        except Exception as e:
            log(f"writing failed: {e}")
            continue
        labels = fix_labels(story.get("labels"))
        slug_words = " ".join(slugify(story.get("slug_words") or title, 6).split("-"))
        slug = slugify(slug_words, 6) or slugify(title, 6)
        now = now_ist()
        queries = list(story.get("image_queries") or []) + [GENERIC_PHOTO.get(labels[0], "Mumbai skyline")]
        image = images.make_image(queries, f"{slug}-{now:%d%H%M}", f"{now:%Y/%m}")
        problems = gates.check(story, sources, [p["title"] for p in posts[:80]],
                               bool(image and image.get("hosted_url")))
        draft = config.MODE != "publish" or bool(problems)
        if not draft and topic["score"] >= config.TOP_STORY_MIN_SCORE and "Top Story" not in labels:
            labels.append("Top Story")
        rel = related(title, labels, posts)
        html = build_html(story, sources, image, terms, rel, f"{now:%d %B %Y}")
        post = google.publish_post(title, slug_words, html, labels, draft)
        entry = {"topic": topic["headline"], "title": title, "status": "draft" if draft else "live",
                 "url": post.get("url"), "post_id": post.get("id"),
                 "edit_url": f"https://www.blogger.com/blog/post/edit/{config.BLOG_ID}/{post.get('id')}",
                 "labels": labels, "score": topic["score"], "outlets": topic["outlets"],
                 "official": topic["official"], "trend": topic["trend"], "time": now.isoformat(),
                 "image": image and image.get("hosted_url"), "problems": problems, "model": story.get("model")}
        history.append(entry)
        save_json(config.STATE_FILE, history)
        log(f"{entry['status'].upper()}: {title} -> {entry['url']}")
        body = report.story_report(entry, story, sources, image, problems, index_lines)
        report.issue(("Published: " if not draft else "Draft (check): ") + title, body,
                     ["desk-report", "published" if not draft else "needs-review"])
        index_lines = []
        published += 1
    if any(h["status"] == "live" for h in history[-config.STORIES_PER_RUN:]):
        google.submit_sitemap()
    save_json(config.STATE_FILE, history)
    if published == 0:
        report.issue(f"Desk run {now_ist():%d %b %H:%M}: nothing published",
                     "Topics were found but none had enough readable sources or the writer failed. "
                     "See the Actions log for details.", ["desk-report", "needs-review"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        traceback.print_exc()
        report.issue(f"Desk run {now_ist():%d %b %H:%M} FAILED", "```\n" + traceback.format_exc()[-5000:] + "\n```",
                     ["desk-report", "error"])
        sys.exit(1)
