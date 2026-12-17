"""Archive audit and cleanup for iccbiznews.com.

Step 1 (audit, read-only): every live post gets clicks/impressions (Search Console), index status (URL Inspection,
max ~1,900 a day to stay under Google's 2,000/day limit), word count, BFSI relevance, foreign images and duplicates.
Each post is put in one group: fix / rewrite / merge / remove. A spreadsheet is committed and emailed.

Step 2: the owner reviews the spreadsheet (and can change the 'action' column) and sets the repository variable
CLEANUP_APPROVED=true.

Step 3 (cleanup, daily batches): remove = revert to draft (reversible), merge = revert + redirect list,
fix = replace foreign images with our own branded photos, rewrite = evergreen rewrite at the same URL.
"""
import csv
import io
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone

import requests

from . import config, google, images, report, writer
from .topics import relevance, section_of
from .util import log, load_json, save_json, now_ist, tokens, jaccard

DIR = "state/audit"
CSV = f"{DIR}/audit.csv"
XLSX = f"{DIR}/audit.xlsx"
INSPECTED = f"{DIR}/inspected.json"
DONE = f"{DIR}/done.json"
STATUS = f"{DIR}/status.json"
INSPECT_PER_DAY = 1900
# Archive rewrites are paused since 17 Dec 2026 (old news is hidden from Google instead). ARCHIVE_REWRITES=on restarts them.
LIMITS = {"remove": 1000, "merge": 100, "fix": 60,
          "rewrite": int(os.getenv("REWRITES_PER_NIGHT") or "23") if os.getenv("ARCHIVE_REWRITES", "").lower() == "on" else 0}
OWN_IMAGE_HOSTS = ("blogger.googleusercontent.com", "bp.blogspot.com", "blogspot.com", "iccbiznews.com",
                   "cdn.jsdelivr.net/gh/clickkernews", "googleusercontent.com")
KNOWN_BACKLINKS = {  # from Search Console > Links (14 Nov 2026)
    "/2024/08/ecos-india-mobility-ipo-allotment-how.html", "/2024/09/aditya-ultra-steel-ipo-sees-strong.html",
    "/2024/09/gala-precision-engineering-marks-strong.html", "/2026/06/turtlemint-ipo-opens-to-muted-demand.html"}
TIME_BOUND = re.compile(r"\b(gmp|allotment|live|today|subscription status|day \d|listing date|q[1-4]|fy\d\d|"
                        r"results|quarter|this week|share price)\b", re.I)


def _path(url):
    return re.sub(r"^https?://(www\.)?iccbiznews\.com", "", (url or "").split("?")[0].split("#")[0])


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def foreign_images(html):
    out = []
    for src in re.findall(r"<img[^>]+src=[\"']([^\"']+)", html or "", re.I):
        low = src.lower()
        if low.startswith("data:"):
            continue
        if not any(h in low for h in OWN_IMAGE_HOSTS):
            out.append(src)
    return out


# ---------------- audit ----------------
def audit():
    status = load_json(STATUS, {})
    posts = google.all_posts(with_bodies=True)
    log(f"live posts: {len(posts)}")
    sc = {}
    for r in google.search_analytics(480, ["page"], 25000):
        p = _path(r["keys"][0])
        cur = sc.setdefault(p, {"clicks": 0, "impressions": 0, "position": 0})
        cur["clicks"] += r.get("clicks", 0)
        cur["impressions"] += r.get("impressions", 0)
        cur["position"] = r.get("position", 0)
    inspected = load_json(INSPECTED, {})
    todo = [p for p in posts if _path(p["url"]) not in inspected and sc.get(_path(p["url"]), {}).get("impressions", 0) == 0]
    log(f"to inspect: {len(todo)} (already {len(inspected)})")
    from concurrent.futures import ThreadPoolExecutor
    started, n = time.time(), 0
    batch = todo[:INSPECT_PER_DAY]
    for i in range(0, len(batch), 60):  # 60 at a time, 6 in parallel: about 6x faster, well under 600/minute
        if time.time() - started > 55 * 60:
            log("time budget for inspections used up; the rest continue tomorrow")
            break
        chunk = batch[i:i + 60]
        with ThreadPoolExecutor(6) as ex:
            results = list(ex.map(lambda p: _safe_inspect(p["url"]), chunk))
        stop = False
        for p, res in zip(chunk, results):
            if isinstance(res, Exception):
                log(f"inspection stopped: {res}")
                stop = True
                continue
            inspected[_path(p["url"])] = res
            n += 1
        save_json(INSPECTED, inspected)
        if n and n % 300 < 60:
            log(f"inspected {n}")
        if stop:
            break
    save_json(INSPECTED, inspected)
    remaining = len([p for p in posts if _path(p["url"]) not in inspected
                     and sc.get(_path(p["url"]), {}).get("impressions", 0) == 0])
    rows = classify(posts, sc, inspected)
    write_sheets(rows)
    complete = remaining == 0
    status.update({"audit_complete": complete, "remaining_inspections": remaining, "posts": len(posts),
                   "updated": now_ist().isoformat()})
    save_json(STATUS, status)
    counts = {}
    for r in rows:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    if complete and not status.get("audit_emailed"):
        status["audit_emailed"] = True
        save_json(STATUS, status)
        body = audit_email(rows, counts)
        report.issue(f"Archive audit ready: {len(rows)} posts, approval needed", body, ["audit", "needs-review"])
    else:
        log(f"audit progress: {remaining} posts still to inspect; counts so far {counts}")
    return rows


def _safe_inspect(url):
    try:
        return google.inspect_full(url)
    except Exception as e:
        return e


PROTECT_DAYS = 120  # posts younger than this are never removed, merged or rewritten


def protected_ids():
    """Posts written by the desk robot are never touched by the archive cleanup."""
    return {str(h.get("post_id")) for h in load_json(config.STATE_FILE, []) if h.get("post_id")}


def _too_new(published):
    try:
        d = datetime.fromisoformat((published or "")[:10])
        return (datetime.now() - d).days < PROTECT_DAYS
    except ValueError:
        return False


def classify(posts, sc, inspected):
    rows = []
    for p in posts:
        path = _path(p["url"])
        html = p.get("content", "")
        text = _text(html)
        s = sc.get(path, {})
        ins = inspected.get(path, {})
        indexed = s.get("impressions", 0) > 0 or ins.get("verdict") == "PASS"
        rel = relevance(p.get("title", "") + " " + text[:3000])
        rows.append({
            "post_id": p["id"], "title": p.get("title", ""), "url": p["url"], "published": p.get("published", "")[:10],
            "words": len(text.split()), "labels": ", ".join(p.get("labels", []) or []),
            "clicks": int(s.get("clicks", 0)), "impressions": int(s.get("impressions", 0)),
            "position": round(s.get("position", 0), 1), "indexed": "yes" if indexed else "no",
            "coverage": ins.get("coverage") or ("has impressions" if s.get("impressions") else "not checked yet"),
            "backlinks": "yes" if path in KNOWN_BACKLINKS else "",
            "foreign_images": len(foreign_images(html)), "relevance": rel, "duplicate_of": "",
            "action": "", "reason": ""})
    # duplicates: same story told more than once -> keep the strongest, merge the rest into it
    by_tok = [(r, set(t for t in tokens(r["title"]) if len(t) > 3)) for r in rows]
    for i, (a, ta) in enumerate(by_tok):
        if a["duplicate_of"] or len(ta) < 4:
            continue
        group = [a] + [b for b, tb in by_tok[i + 1:] if not b["duplicate_of"] and jaccard(ta, tb) >= 0.6]
        if len(group) > 1:
            best = max(group, key=lambda r: (r["clicks"], r["impressions"], r["indexed"] == "yes", r["words"]))
            for r in group:
                if r is not best:
                    r["duplicate_of"] = best["url"]
    robot = protected_ids()
    for r in rows:
        valuable = r["clicks"] > 0 or r["impressions"] >= 10 or r["backlinks"]
        if str(r["post_id"]) in robot or _too_new(r["published"]):
            r["action"], r["reason"] = "keep", "new or desk-robot story: left as it is"
        elif r["duplicate_of"] and not valuable:
            r["action"], r["reason"] = "merge", "duplicate story; redirect to the stronger version"
        elif valuable or (r["indexed"] == "yes" and r["relevance"] >= 3):
            r["action"] = "fix"
            r["reason"] = "brings search traffic or links" if valuable else "indexed and on-topic"
            if r["foreign_images"]:
                r["reason"] += f"; replace {r['foreign_images']} image(s) taken from other websites"
        elif r["coverage"] == "not checked yet":
            r["action"], r["reason"] = "pending", "Google check not done yet; decided after the next audit run"
        elif r["relevance"] >= 6 and not TIME_BOUND.search(r["title"]) and r["words"] >= 150:
            r["action"], r["reason"] = "rewrite", "evergreen BFSI topic, not indexed: rewrite at the same URL"
        else:
            why = []
            if r["relevance"] < 3:
                why.append("off-topic for BFSI")
            if TIME_BOUND.search(r["title"]):
                why.append("time-bound news that has expired")
            if r["words"] < 250:
                why.append(f"thin ({r['words']} words)")
            why.append("not indexed, no clicks, no links")
            r["action"], r["reason"] = "remove", "; ".join(why)
    return rows


def write_sheets(rows):
    os.makedirs(DIR, exist_ok=True)
    cols = list(rows[0].keys()) if rows else []
    with open(CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = "Summary"
        counts = {}
        for r in rows:
            counts[r["action"]] = counts.get(r["action"], 0) + 1
        ws.append(["ICC BizNews archive audit", now_ist().strftime("%d %b %Y")])
        ws.append([])
        ws.append(["Action", "Posts", "What happens"])
        what = {"fix": "kept; foreign images replaced, labels tidied", "rewrite": "rewritten at the same URL",
                "merge": "reverted to draft, redirected to the stronger post", "remove": "reverted to draft (reversible)"}
        for k in ["fix", "rewrite", "merge", "remove"]:
            ws.append([k, counts.get(k, 0), what[k]])
        ws.append([])
        ws.append(["To change a decision: edit the 'action' column in state/audit/audit.csv, then set the "
                   "repository variable CLEANUP_APPROVED to true."])
        for c in ws[3]:
            c.font = Font(bold=True)
        sheet = wb.create_sheet("All posts")
        sheet.append(cols)
        for c in sheet[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0B1F3A")
        for r in rows:
            sheet.append([r[c] for c in cols])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        wb.save(XLSX)
    except Exception as e:
        log(f"xlsx not written: {e}")


def audit_email(rows, counts):
    repo = config.GITHUB_REPO
    lines = ["## Archive audit is ready for your approval", "",
             f"Checked **{len(rows)} live posts** with Search Console data and Google's URL Inspection.", "",
             "| Action | Posts | What will happen |", "|---|---|---|",
             f"| Keep & fix | {counts.get('fix', 0)} | kept; images taken from other websites replaced with our own |",
             f"| Rewrite | {counts.get('rewrite', 0)} | rewritten as fresh evergreen content at the same URL (4 a day) |",
             f"| Merge | {counts.get('merge', 0)} | duplicate: reverted to draft and redirected to the stronger post |",
             f"| Remove | {counts.get('remove', 0)} | reverted to draft (nothing is deleted, all reversible) |", "",
             f"**Spreadsheet:** [audit.xlsx](https://github.com/{repo}/blob/main/{XLSX}) "
             f"(or [audit.csv](https://github.com/{repo}/blob/main/{CSV}))", "",
             "### Biggest removals (sample)"]
    rem = [r for r in rows if r["action"] == "remove"][:15]
    lines += [f"- {r['title']} ({r['reason']})" for r in rem]
    lines += ["", "### To approve",
              "1. Optional: change any row's `action` in audit.csv (fix / rewrite / merge / remove / keep).",
              "2. Go to Settings > Secrets and variables > Actions > Variables and add `CLEANUP_APPROVED` = `true`.",
              "", f"The cleanup then runs every night in batches (up to {LIMITS['remove']} removals, "
                  f"{LIMITS['fix']} image fixes and {LIMITS['rewrite']} rewrites a day) and emails progress."]
    return "\n".join(lines)


# ---------------- cleanup ----------------
REWRITE = """Rewrite this old ICC BizNews article as an evergreen explainer for Indian BFSI readers.
Use ONLY facts in the OLD ARTICLE. Where facts are time-bound, say "as of {date}" (write the date exactly like
that, in words). Original wording only.
Return JSON {{"synopsis": "2 sentences summing up the article",
"html": "the article body as simple HTML: <p>, <h2>, <ul><li>, <strong>; 400-700 words; NO FAQ here",
"faq": [{{"q": "question", "a": "answer"}}, {{"q": "", "a": ""}}, {{"q": "", "a": ""}}],
"description": "120-150 characters"}}

OLD ARTICLE (published {date})
TITLE: {title}
{text}
"""


REWRITE2 = """Rewrite this old ICC BizNews article as an evergreen explainer for Indian BFSI readers.
Use ONLY facts in the OLD ARTICLE. Never invent numbers, names or dates. Where facts are time-bound, say
"as of {date}" (the date exactly like that, in words). Original wording only, plain English, no hype.
Keep the same subject as the title; do not turn it into a different story.
Return ONLY JSON:
{{"synopsis": "2 sentences with the key number",
  "lead": "first paragraph",
  "sections": [{{"heading": "searchable question or clear topic", "paragraphs": [""], "bullets": [""]}}],
  "what_it_means": "paragraph: what it means for borrowers, investors, lenders or policyholders",
  "faq": [{{"q": "", "a": ""}}, {{"q": "", "a": ""}}, {{"q": "", "a": ""}}],
  "key_points": ["", "", ""], "image_caption": "one line about the subject, no numbers",
  "image_alt": "", "description": "120-150 characters"}}
Use 3-5 sections and 400-700 words in total.

OLD ARTICLE (published {date})
TITLE: {title}
{text}
"""


def _assign_reviewers(rows, n):
    """Spread tonight's rewrites over the whole team: section editor first, then whoever has the fewest."""
    from . import team
    quota = -(-n // len(team.TEAM))  # ceiling
    load, out = {m["slug"]: 0 for m in team.TEAM}, {}
    for r in rows:
        sec = section_of((r.get("title") or "") + " " + (r.get("labels") or ""))
        m = team.reviewer_for(sec)
        if load[m["slug"]] >= quota:
            m = min(team.TEAM, key=lambda x: load[x["slug"]])
        load[m["slug"]] += 1
        out[r["post_id"]] = m
    return out


def _rewrite_new_layout(r, post, member, posts, terms):
    """Rewrite one old post in the same layout as new robot stories, with a library cover."""
    from . import gates, library, team
    from .builder import build_html, related, written_by
    from .main import fix_labels
    old_text = _text(post["content"])[:9000]
    pub = datetime.fromisoformat(r["published"][:10])
    pub_words = pub.strftime("%d %B %Y").lstrip("0")
    story = writer.ask_json(REWRITE2.format(date=pub_words, title=post["title"], text=old_text), budget=180)
    story["titles"], story["best_title_index"] = [post["title"]], 0
    src = [{"outlet": "original article", "title": post["title"], "url": r["url"], "text": old_text,
            "official": False}]
    problems = [p for p in gates.check(story, src, [], image_ok=True)
                if p.startswith(("numbers not found", "story too short", "fewer than 3"))]
    if problems:
        story = writer.revise(story, problems, src)
        story["titles"], story["best_title_index"] = [post["title"]], 0
        problems = [p for p in gates.check(story, src, [], image_ok=True)
                    if p.startswith(("numbers not found", "story too short", "fewer than 3"))]
        if problems:
            raise RuntimeError("; ".join(problems))
    old = list(post.get("labels", []) or [])
    have = [l for l in old if l in config.SECTION_LABELS]
    sec = have[0] if have else section_of(post.get("title", "") + " " + " ".join(old))
    labels = fix_labels([l for l in old if l != "Top Story"], sec)
    if "Top Story" in old:
        labels.append("Top Story")
    img = None
    try:  # PIB / Commons photo or a labelled library image (no new AI scenes for the archive)
        from . import cover
        img = cover.make_cover(post["title"], story.get("synopsis", ""), sec, [], f"rw-{r['post_id']}",
                               f"archive/{now_ist():%Y/%m}", allow_ai=False, avoid=library.ever_used())
    except Exception as e:
        log(f"cover step failed: {e}")
    if not img:
        img = library.image_for(post["title"], story.get("synopsis", ""), sec, avoid=library.ever_used())
    footer = (f"Originally published {pub_words}; updated {now_ist():%d %B %Y} "
              f"&middot; {written_by(team.byline(member))}.")
    html = build_html(story, [], img, terms, related(post["title"], labels, posts, k=4),
                      f"{now_ist():%d %B %Y}", footer_html=footer)
    google.update_post(r["post_id"], content=html, labels=labels)
    if img and img.get("library"):
        library.remember(img["library"], r["post_id"], date=r["published"][:10])
    return story


def _house_layout(body, synopsis, faq, footer):
    """Same look as new stories: synopsis box, spaced paragraphs, FAQ cards."""
    from .builder import S_SYN, S_FAQ, S_SMALL, clean, style_html
    parts = []
    m = re.match(r'\s*(<div class="separator"[^>]*>\s*<img[^>]+>\s*</div>)', body)
    if m:  # picture first, then the synopsis
        parts.append(m.group(1))
        body = body[m.end():]
    if synopsis:
        parts.append(f'<p style="{S_SYN}">{clean(synopsis)}</p>')
    parts.append(body)
    faq = [f for f in (faq or []) if f.get("q") and f.get("a")]
    if faq:
        parts.append("<h2>Frequently asked questions</h2>")
        parts += [f'<div style="{S_FAQ}"><strong>{clean(f["q"])}</strong><div style="margin-top:6px">'
                  f'{clean(f["a"])}</div></div>' for f in faq]
    parts.append(f'<p style="{S_SMALL}"><em>{footer}</em></p>')
    return style_html("\n".join(parts))


def fix_images(post):
    html = post["content"]
    bad = foreign_images(html)
    if not bad:
        return html, 0
    sec = section_of(post.get("title", "") + " " + " ".join(post.get("labels", []) or []))
    words = [w for w in re.findall(r"[A-Za-z]{4,}", post.get("title", ""))][:3]
    queries = [" ".join(words), {"insurance": "Indian family", "fintech": "mobile payment India",
                                  "NBFC": "Indian small business", "Indian stock market": "stock market screen"}
               .get(sec, "Mumbai skyline")]
    now = now_ist()
    cand = images.make_image(queries, f"fix-{post['id']}", f"archive/{now:%Y/%m}", sec)
    new = cand.get("hosted_url") if cand else None
    for i, src in enumerate(bad):
        # unwrap links that point to the foreign image, then swap (first) or drop (others) the image
        html = re.sub(r"<a[^>]+href=[\"']" + re.escape(src) + r"[\"'][^>]*>(.*?)</a>", r"\1", html, flags=re.S)
        if i == 0 and new:
            html = html.replace(src, new)
        else:
            html = re.sub(r"<img[^>]+src=[\"']" + re.escape(src) + r"[\"'][^>]*>", "", html)
    return html, len(bad)


def cleanup():
    if os.getenv("CLEANUP_APPROVED", "").lower() != "true":
        log("cleanup not approved yet")
        return
    if not os.path.exists(CSV):
        log("no audit spreadsheet yet")
        return
    rows = list(csv.DictReader(open(CSV, encoding="utf-8")))
    robot = protected_ids()
    rows = [r for r in rows if str(r["post_id"]) not in robot and not _too_new(r.get("published"))]
    done = load_json(DONE, {})
    used = {k: 0 for k in LIMITS}
    redirects, log_lines, new_desc = [], [], []
    tidied = 0
    for pid, d in done.items():  # one-time: posts rewritten before rewrites tidied their labels
        if d.get("action") != "rewrite" or d.get("labels_tidied"):
            continue
        try:
            post = google.get_post(pid)
            from .main import fix_labels
            old = list(post.get("labels", []) or [])
            have = [l for l in old if l in config.SECTION_LABELS]
            sec = have[0] if have else section_of(post.get("title", "") + " " + " ".join(old))
            labels = fix_labels([l for l in old if l != "Top Story"], sec)  # one homepage section only
            if "Top Story" in old:
                labels.append("Top Story")
            if labels != old:
                google.update_post(pid, labels=labels)
                tidied += 1
            d["labels_tidied"] = True
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                d["labels_tidied"] = True  # post no longer exists
            log(f"label tidy failed for {pid}: {e}")
        except Exception as e:
            log(f"label tidy failed for {pid}: {e}")
    if tidied:
        log_lines.append(f"- labels tidied on {tidied} earlier rewritten post(s)")
    from . import team
    from .builder import glossary_map
    todo_rw = [r for r in rows if (r.get("action") or "").strip().lower() == "rewrite" and r["post_id"] not in done]
    reviewers = _assign_reviewers(todo_rw[:LIMITS["rewrite"] + 10], LIMITS["rewrite"])
    by_reviewer = {}
    try:
        recent, terms = google.recent_posts(), glossary_map(google.live_pages())
    except Exception as e:
        log(f"related posts / glossary list unavailable: {e}")
        recent, terms = [], {}
    blogger_full = False
    for r in rows:
        if blogger_full:
            break
        act = (r.get("action") or "").strip().lower()
        if act not in LIMITS or r["post_id"] in done or used[act] >= LIMITS[act]:
            continue
        try:
            if act in ("remove", "merge"):
                google.revert_post(r["post_id"])
                if act == "merge":
                    redirects.append(f"{_path(r['url'])} -> {_path(r['duplicate_of'])}")
            elif act == "fix":
                post = google.get_post(r["post_id"])
                html, n = fix_images(post)
                from .builder import style_html
                from .main import fix_labels
                html = style_html(html)  # paragraph and heading spacing, like new stories
                old = list(post.get("labels", []) or [])
                have = [l for l in old if l in config.SECTION_LABELS]
                sec = have[0] if have else section_of(post.get("title", "") + " " + " ".join(old))
                labels = fix_labels([l for l in old if l != "Top Story"], sec)  # one homepage section only
                if "Top Story" in old:
                    labels.append("Top Story")
                if html != post.get("content") or labels != old:
                    google.update_post(r["post_id"], content=html, labels=labels)
                log_lines.append(f"- fixed: [{r['title']}]({r['url']}) ({n} image(s) replaced)")
            elif act == "rewrite":
                post = google.get_post(r["post_id"])
                member = reviewers.get(r["post_id"]) or team.reviewer_for(section_of(post.get("title", "")))
                story = _rewrite_new_layout(r, post, member, recent, terms)
                if len((story.get("description") or "").strip()) >= 60:
                    new_desc.append(({"post_id": r["post_id"], "title": post["title"], "url": r["url"]},
                                     story["description"]))
                log_lines.append(f"- rewritten: [{r['title']}]({r['url']}) (reviewer: {member['name']})")
                by_reviewer.setdefault(member["name"], []).append((post["title"], r["url"]))
                time.sleep(25)  # stay inside the free AI writer's per-minute limit
            done[r["post_id"]] = {"action": act, "time": now_ist().isoformat()}
            if act == "rewrite":
                done[r["post_id"]]["labels_tidied"] = True
            used[act] += 1
        except Exception as e:
            log(f"{act} failed for {r['url']}: {e}")
            if "429" in str(e):
                log("Blogger's daily limit reached: stopping for tonight")
                blogger_full = True
        if sum(used.values()) % 25 == 0:
            save_json(DONE, done)
    save_json(DONE, done)
    if new_desc:  # hand the writer's search descriptions straight to the Chrome extension's list
        try:
            from . import desc_queue
            items, sha = desc_queue.load()
            have_ids = {i["post_id"] for i in items}
            items += [desc_queue.item(h, d) for h, d in new_desc if str(h["post_id"]) not in have_ids]
            desc_queue.save(items[-3000:], sha)
            log(f"descriptions list: {len(new_desc)} rewritten posts added")
        except Exception as e:
            log(f"descriptions list update failed: {e}")
    left = {k: sum(1 for r in rows if (r.get("action") or "").lower() == k and r["post_id"] not in done) for k in LIMITS}
    if sum(used.values()):
        google.submit_sitemap()
    lines = [f"## Archive cleanup: {now_ist():%d %B %Y}", "",
             "| Action | Done today | Remaining |", "|---|---|---|"]
    lines += [f"| {k} | {used[k]} | {left[k]} |" for k in LIMITS]
    if redirects:
        lines += ["", "### Redirects to add (Blogger > Settings > Custom redirects, permanent)", "```",
                  *redirects, "```"]
    if by_reviewer:
        lines += ["", "### Please check tonight's rewrites (headline, key number, picture)"]
        for name, items in by_reviewer.items():
            lines += ["", f"**{name}**"] + [f"- [{t}]({u})" for t, u in items]
    try:  # old 2024-era glossary/profile pages: rewrite BFSI ones, retire off-topic ones
        from . import old_pages
        lines += ["", *old_pages.run()]
    except Exception as e:
        log(f"old pages skipped: {e}")
    lines += ["", *log_lines[:40]]
    report.issue(f"Archive rewrites {now_ist():%d %b}: {sum(used.values())} done, reviewers inside",
                 "\n".join(lines),
                 ["audit", "cleanup"])



def main():
    status = load_json(STATUS, {})
    if not status.get("audit_complete"):
        audit()
    else:
        cleanup()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        report.issue(f"Archive audit {now_ist():%d %b} FAILED", "```\n" + traceback.format_exc()[-5000:] + "\n```",
                     ["audit", "error"])
        sys.exit(1)
