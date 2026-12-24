"""ICC BizNews Desk: find the BFSI story people are searching for, write it, fix it, illustrate it,
publish it, add a glossary explainer, tell Google, and email a report."""
import html as H
import os
import re
import sys
import traceback
from datetime import timedelta

from . import config, gates, glossary, google, images, report, team
from .builder import build_html, glossary_map, related
from .research import gather_sources
from .topics import find_topics, topic_from_url
from .util import log, load_json, save_json, now_ist, slugify, fix_mojibake
from .writer import write_story, revise

GENERIC_PHOTO = {"insurance": "Indian family", "RBI": "Mumbai skyline", "banking": "bank branch India",
                 "NBFC": "Indian small business", "fintech": "mobile payment India",
                 "Indian stock market": "stock market screen", "mutual funds": "investment chart",
                 "Indian economy": "Mumbai skyline", "IRDAI": "insurance documents"}
SERIOUS = ("numbers not found", "too close to source", "story too short", "fewer than 3 sections",
           "title length", "description length")


def fix_labels(labels, section):
    """Exactly ONE homepage section label per story, so a story never shows in two homepage blocks."""
    sec = {l.lower(): l for l in config.SECTION_LABELS}
    main_label = section if section in config.SECTION_LABELS else None
    out = []
    for l in labels or []:
        l = (l or "").strip()
        if l.lower() in sec:
            main_label = main_label or sec[l.lower()]
            continue  # other section labels are dropped
        if l and l not in out and len(l) <= 40:
            out.append(l)
    return [main_label or "banking"] + out[:4]


SLOTS = [(8, 0), (11, 0), (14, 0), (17, 0), (20, 0)]  # 5 stories a day (17 Dec 2026: fewer, better stories)


def stories_needed(stories_hist):
    """Timed runs (GitHub schedule or the Google timer) fill the slots that are due today: normally 1,
    at most 2 to catch up, and 0 if another run already covered this slot. Manual runs publish what was asked."""
    if os.getenv("DESK_TRIGGER", "manual") not in ("schedule", "timer"):
        return config.STORIES_PER_RUN
    now = now_ist()
    now_min = now.hour * 60 + now.minute
    due = sum(1 for h, m in SLOTS if now_min >= h * 60 + m - 20)
    # stories the owner sent on Telegram are extra: they never use up a daily slot (24 Dec 2026)
    done = len(today(stories_hist, lambda e: e.get("status") == "live" and e.get("trigger") != "tip"))
    return max(0, min(2, due - done))


def _date_words(m):
    from datetime import date
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%d %B %Y").lstrip("0")
    except ValueError:
        return m.group(0)


def repair_cleanup_damage(history):
    """One-time repair: the archive cleanup of 18 Nov wrongly rewrote/removed some desk stories."""
    from .builder import S_SMALL
    from .topics import relevance
    done = load_json("state/audit/done.json", {})
    for h in history:
        pid = str(h.get("post_id") or "")
        d = done.get(pid)
        if h.get("kind", "story") != "story" or h.get("status") != "live" or not d or h.get("repaired"):
            continue
        try:
            act = d.get("action") if isinstance(d, dict) else d
            if act in ("remove", "merge"):
                if relevance(h.get("title", "")) > 0:  # routine notices (e.g. money market data) stay in drafts
                    google.republish_post(pid)
                    log(f"restored: {h.get('title')}")
            elif act == "rewrite":
                html = google.get_post(pid).get("content", "")
                if "<img" not in html and h.get("image"):
                    credit = ""
                    if h.get("image_by"):
                        credit = (f'<p style="margin:0 0 1.4em;font-size:12px;color:#64748b;text-align:right">Photo: '
                                  f'<a href="{h.get("image_credit_url", "")}" rel="nofollow noopener" target="_blank">'
                                  f'{h["image_by"]}</a> / <a href="{h.get("image_site_url", "")}" rel="nofollow noopener" '
                                  f'target="_blank">{h.get("image_site", "")}</a></p>')
                    html = (f'<div class="separator" style="clear:both;text-align:center;margin:0 0 6px">'
                            f'<img src="{h["image"]}" alt="{h.get("title", "")}" width="1200" height="630" '
                            f'style="max-width:100%;height:auto"></div>' + credit + html)
                when = h.get("time", "")[:10]
                when = re.sub(r"(20\d\d)-(\d\d)-(\d\d)", _date_words, when)
                outlets = ", ".join(o.replace("GN:", "") for o in (h.get("outlets") or [])[:5])
                footer = (f'<p style="{S_SMALL}"><em>Sources: {outlets}. Written by the ICC BizNews Desk on {when}. '
                          f'Read our <a href="/p/editorial-policy.html">editorial policy</a> or '
                          f'<a href="/p/corrections-policy.html">report a correction</a>. This article is for '
                          f'information only and is not investment advice.</em></p>')
                html = re.sub(r'<p style="[^"]*"><em>Originally published[^<]*</em></p>', footer, html)
                html = re.sub(r"\b(20\d\d)-(\d\d)-(\d\d)\b", _date_words, html)
                google.update_post(pid, content=html)
                log(f"repaired: {h.get('title')}")
            h["repaired"] = 1
        except Exception as e:
            log(f"repair failed for {h.get('title')}: {e}")


CREDIT_TOP = re.compile(r'<p style="[^"]*text-align:\s*right[^"]*">\s*Photo:\s*(.*?)</p>', re.S)


def move_credits(history):
    """One-time: move the photo credit from under the photo to the end of the post (synopsis first, for SEO)."""
    from .builder import S_CREDIT
    for h in history:
        pid = str(h.get("post_id") or "")
        if h.get("kind", "story") != "story" or h.get("status") != "live" or not pid or h.get("credit_moved"):
            continue
        try:
            html = google.get_post(pid).get("content", "")
            m = CREDIT_TOP.search(html)
            if m:
                html = html[:m.start()] + html[m.end():]
                html = html.rstrip() + f'\n<p style="{S_CREDIT}">Cover photo: {m.group(1).strip()}</p>'
                google.update_post(pid, content=html)
                log(f"credit moved to the end: {h.get('title')}")
            h["credit_moved"] = 1
        except Exception as e:
            log(f"credit move failed for {h.get('title')}: {e}")
            if "404" in str(e):  # story deleted in Blogger: nothing to do
                h["credit_moved"] = 1


SYN_LABEL = re.compile(r"<strong>\s*Synopsis:\s*</strong>\s*", re.I)


def drop_synopsis_label(history):
    """One-time: remove the 'Synopsis:' label so previews and Google's description start with the summary itself."""
    done = load_json("state/audit/done.json", {})
    rewritten = [pid for pid, d in done.items() if isinstance(d, dict) and d.get("action") == "rewrite"]
    flags = load_json("state/synopsis_label_removed.json", [])
    ids = [str(h.get("post_id")) for h in history
           if h.get("kind", "story") == "story" and h.get("status") == "live" and h.get("post_id")] + rewritten
    changed = False
    for pid in dict.fromkeys(ids):
        if pid in flags:
            continue
        try:
            html = google.get_post(pid).get("content", "")
            new = SYN_LABEL.sub("", html, count=1)
            if new != html:
                google.update_post(pid, content=new)
                log(f"synopsis label removed: {pid}")
            flags.append(pid)
            changed = True
        except Exception as e:
            log(f"synopsis label removal failed for {pid}: {e}")
            if "404" in str(e):  # post deleted in Blogger: nothing to do
                flags.append(pid)
                changed = True
    if changed:
        save_json("state/synopsis_label_removed.json", flags)


def tidy_published(history):
    """One-time touch-up of stories already live: spacing, one section label, no empty photo credit."""
    from .builder import style_html
    changed = 0
    for h in history:
        if h.get("kind", "story") != "story" or h.get("status") != "live" or h.get("tidy") or not h.get("post_id"):
            continue
        try:
            post = google.get_post(h["post_id"])
            html = post.get("content", "")
            html = re.sub(r'<p style="font-size:12px;color:#64748b;text-align:right;margin-top:4px">Photo: '
                          r'<a href="">ICC BizNews</a> / <a href="">ICC BizNews</a></p>', "", html)
            html = style_html(html)
            now_on = [l for l in post.get("labels", []) if l != "Top Story"]
            sent = [l for l in h.get("labels") or [] if l != "Top Story"]
            if sent and {l.lower() for l in now_on} != {l.lower() for l in sent}:
                labels = now_on                   # someone changed the labels by hand: their choice stays (24 Dec 2026)
                h["section"] = next((l for l in now_on if l in config.SECTION_LABELS), h.get("section"))
            else:
                labels = fix_labels(now_on, h.get("section"))
            if "Top Story" in post.get("labels", []):
                labels.append("Top Story")
            google.update_post(h["post_id"], content=html, labels=labels)
            h["tidy"] = 1
            h["labels"] = labels
            changed += 1
        except Exception as e:
            log(f"tidy failed for {h.get('title')}: {e}")
    if changed:
        log(f"tidied {changed} published stories")


def backfill_history(history, posts, days=4):
    """Self-repair (added 9 Dec 2026): live posts from the last few days that are missing from the history file
    (a run published them but could not save its history) are added back, so the daily count, the event stages,
    the radar check and the search-description queue see them. Which library image was used cannot be recovered."""
    from . import events
    known = {str(h.get("post_id")) for h in history if h.get("post_id")}
    known_urls = {h.get("url") for h in history if h.get("url")}
    since = (now_ist() - timedelta(days=days)).strftime("%Y-%m-%d")
    new = []
    for p in posts:
        pid = str(p.get("id") or "")
        if not pid or pid in known or p.get("url") in known_urls or (p.get("published") or "")[:10] < since:
            continue
        title = p.get("title") or ""
        labels = p.get("labels") or []
        e = {"kind": "story", "status": "live", "post_id": pid, "url": p.get("url"), "title": title, "topic": title,
             "labels": labels, "section": labels[0] if labels else "", "time": p.get("published") or "",
             "trigger": "backfill", "backfilled": True}
        try:
            ev = events.stage_of(title, p.get("published"))
            if ev:
                e["event"] = ev
        except Exception:
            pass
        if re.match(r"\s*Regulatory Radar", title, re.I):
            e["radar"] = True
        new.append(e)
    if new:
        new.sort(key=lambda e: e["time"])
        history.extend(new)
        log(f"history: added back {len(new)} live post(s) missing from the history file")
    return len(new)


def today(entries, key=None):
    d = f"{now_ist():%Y-%m-%d}"
    return [e for e in entries if e.get("time", "").startswith(d) and (key is None or key(e))]


def request_link(url):
    """Search Console page for this URL, where an editor can press 'Request indexing'."""
    import urllib.parse
    return ("https://search.google.com/search-console/inspect?" +
            urllib.parse.urlencode({"resource_id": config.SC_PROPERTY, "id": url}))


def index_status(history):
    """Stories published 6 hours to 3 days ago that Google has not indexed yet (max 10 checks a run)."""
    from datetime import datetime, timedelta
    lines, checked = [], 0
    now = now_ist()
    for h in reversed(history[-60:]):
        if checked >= 10:
            break
        if h.get("status") != "live" or not h.get("url") or h.get("index") == "Submitted and indexed":
            continue
        try:
            t = datetime.fromisoformat(h.get("time"))
        except Exception:
            continue
        if not (timedelta(hours=6) <= now - t <= timedelta(days=3)):
            continue
        h["index"] = google.inspect(h["url"])
        checked += 1
        if h["index"] != "Submitted and indexed":
            lines.append(f"- {h['title']}: {h['index']} - [Request indexing]({request_link(h['url'])})")
    return lines


def make_story(topic, posts):
    """Write, check and automatically fix one story. Returns (story, sources, image, problems) or None."""
    sources = list(topic.get("preset_sources") or [])
    if topic.get("items"):
        sources += gather_sources(topic)
    asked = bool(topic.get("source_url")) or topic.get("trigger") in ("watch", "cover")  # a link someone asked for
    if not sources or (len(sources) < 2 and not any(s["official"] for s in sources)
                       and len(topic.get("outlets", [])) < 3 and not asked):
        log("not enough readable sources, next topic")
        return None
    stage = (topic.get("event") or {}).get("stage")
    if not stage and topic.get("format") != "explainer":  # explainers have their own check (official.py)
        from . import editor
        since14 = (now_ist() - timedelta(days=14)).strftime("%Y-%m-%d")
        verdict = editor.check(topic, [p["title"] for p in posts if (p.get("published") or "9999")[:10] >= since14])
        if verdict.get("covered") is True:
            log(f"editor: already covered ({verdict.get('covered_by') or 'a recent post'}), next topic")
            topic["duplicate_of"] = verdict.get("covered_by") or "a recent post"
            return None
        if not asked and verdict.get("stale") is True:
            log(f"editor: old event, nothing new ({verdict.get('reason', '')}), next topic")
            return None
        if not asked and verdict.get("bfsi") is False:
            log(f"editor: not BFSI news ({verdict.get('reason', '')}), next topic")
            return None
        if verdict.get("section") in config.SECTION_LABELS and verdict["section"] != topic.get("section"):
            log(f"editor: section {topic.get('section')} -> {verdict['section']}")
            topic["section"] = verdict["section"]
    if topic.get("crowded"):
        topic = {**topic, "headline": topic["headline"] + " (many outlets have already reported this: write an "
                 "explainer that adds what it means for readers, the background and the key numbers, not a plain "
                 "news recap)"}
    short = False
    if topic.get("trigger") == "tip":  # little to write from: a short story, never padded (23 Dec 2026)
        from . import tip
        short = tip.thin(sources)
        if short:
            log("tip: thin sources, short story")
    story = write_story(topic, sources, short=short)
    recent = [p["title"] for p in posts[:80]]
    since3 = (now_ist() - timedelta(days=3)).strftime("%Y-%m-%d")
    recent3 = [p["title"] for p in posts if (p.get("published") or "")[:10] >= since3]
    if stage:
        recent3 = []  # each event stage is written once (checked in events.due); the outcome must not block it
    same = gates.same_event(story["titles"][story.get("best_title_index", 0)], recent3)
    if same:
        log(f"same event as a recent post ({same}), next topic")
        topic["duplicate_of"] = same
        return None
    for rnd in range(3):
        problems = gates.check(story, sources, [] if stage else recent, image_ok=True, short=short)
        if stage == "preview":
            ok = [i for i, t in enumerate(story.get("titles", [])) if gates.is_preview(t)]
            if ok and not gates.is_preview(story["titles"][story.get("best_title_index", 0)]):
                story["best_title_index"] = ok[0]
            elif not ok:
                problems.append("this is a PREVIEW: the event has not happened yet. Every headline option, the "
                                "description and the synopsis must say 'expected', 'likely' or 'ahead of'")
        if any(p.startswith("looks like an existing post") for p in problems):
            log("duplicate of an existing post, next topic")
            return None
        if not problems:
            break
        if rnd == 2:
            log(f"could not fix: {problems}; next topic")
            return None
        log(f"fixing (round {rnd + 1}): {problems}")
        try:
            story = revise(story, problems, sources, short=short)
        except Exception as e:
            log(f"revision failed: {e}")
            return None
    return story, sources


def run():
    if config.PAUSED:
        log("DESK_PAUSED is true: nothing to do.")
        return 0
    if config.START:
        from datetime import datetime
        if now_ist() < datetime.fromisoformat(config.START):
            log(f"scheduled start is {config.START}: nothing to do yet.")
            return 0
    from . import social
    draft_mode = config.MODE != "publish"
    history = load_json(config.STATE_FILE, [])
    stories_hist = [h for h in history if h.get("kind", "story") == "story"]
    trigger = os.getenv("DESK_TRIGGER", "manual")
    topic_url = os.getenv("DESK_TOPIC_URL", "").strip()
    urgent = bool(topic_url)
    if urgent:
        done_before = [h for h in stories_hist if h.get("status") == "live" and
                       (topic_url == h.get("source_url") or topic_url in (h.get("source_urls") or []))]
        if done_before:
            social.desk("ICC Desk: link already covered",
                        f"This link was already covered: [{done_before[-1].get('title')}]({done_before[-1].get('url')})"
                        f"\n\nLink: {topic_url}")
            if trigger == "tip":
                from . import tip
                tip.reply(f"Already on the site: <a href=\"{done_before[-1].get('url')}\">"
                          f"{done_before[-1].get('title')}</a>")
            log("this link was already covered")
            return 0
        if trigger == "watch" and len(today(stories_hist, lambda e: e.get("trigger") == "watch")) >= config.URGENT_PER_DAY:
            social.desk(f"ICC Desk: urgent limit reached ({config.URGENT_PER_DAY} a day)",
                        f"The next scheduled run will consider this item instead.\n\nLink: {topic_url}")
            log("urgent limit for today reached")
            return 0
    posts = google.recent_posts()
    from . import imagestore
    if trigger != "tip":                  # tips stay fast; the next desk run does this
        imagestore.step()                 # move pictures the owner uploaded to Blogger; list new ones
    if backfill_history(history, posts):
        stories_hist = [h for h in history if h.get("kind", "story") == "story"]
    terms = glossary_map(google.live_pages())
    covered = [p["title"] for p in posts] + [h.get("topic", "") for h in stories_hist[-80:]
                                              if h.get("status") == "live"]  # test drafts don't block a topic
    recent_sections = [h.get("section") for h in stories_hist[-2:] if h.get("section")]
    job = os.getenv("DESK_JOB", "story").strip() or "story"
    if urgent and trigger == "tip":       # the tip line (23 Dec 2026): desk/tip.py
        from . import tip
        if topic_url.startswith("write:"):  # the owner's own article from /write (23 Dec 2026): desk/own.py
            from . import own
            t = own.build_topic(topic_url)
            if not t:
                tip.reply("I could not find your article (it may have expired). Send /write and paste it again.")
                log("own: article not found")
                return 0
            if "too_short" in t:
                tip.reply(f"Your article has only {t['too_short']} words after the title. Write at least {own.MIN_WORDS} "
                          "words, then send /write and paste it again.")
                log("own: too short")
                return 0
        else:
            t = tip.build_topic(topic_url)
        if not t:
            tip.reply("I could not read anything from this link. Send it again with one line about what it says.")
            log("tip: nothing readable")
            return 0
        if t.get("opinion"):  # someone's view, not news, and no report or official source carries it (23 Dec 2026)
            tip.reply("Not written: this post is someone's <b>opinion</b>, not news (no new event, decision or data), "
                      "and no news report or official source says it.\nTo write it anyway as a short draft, send the "
                      "link again with the word <b>opinion</b>.")
            log("tip: opinion, not written")
            return 0
        topics = [t]
        index_lines = []
    elif urgent:
        topics = [topic_from_url(topic_url, os.getenv("DESK_TOPIC_TITLE", "").strip(), trigger)]
        index_lines = []
    else:
        from . import events
        topics = find_topics(covered, google, recent_sections)
        topics = events.boost(topics)
        try:
            ev_topics = events.due(stories_hist, force_next_preview=(job == "next-preview"), posts=posts)
        except Exception as e:
            log(f"event calendar skipped: {e}")
            ev_topics = []
        if job == "next-preview":
            topics = ev_topics
        else:
            topics = ev_topics + topics
        index_lines = index_status(history)
        if job in ("story", "explainer"):  # official-document explainers come before ordinary news (17 Dec 2026)
            try:
                from . import official
                ex = official.topics(history)
            except Exception as e:
                log(f"official explainers skipped: {e}")
                ex = []
            if job == "explainer":
                topics = ex
            else:
                topics = [t for t in topics if t.get("event")] + ex + [t for t in topics if not t.get("event")]
    if not draft_mode and not urgent:
        for step in (repair_cleanup_damage, tidy_published, move_credits, drop_synopsis_label):
            try:
                step(history)
            except Exception as e:  # housekeeping must never stop the day's story
                log(f"{step.__name__} skipped: {e}")
        save_json(config.STATE_FILE, history)
    target = 1 if urgent else (stories_needed(stories_hist) if not draft_mode else config.STORIES_PER_RUN)
    log(f"stories to publish this run: {target}")
    published = 0
    blogger_full = False
    if not urgent and job != "next-preview":      # the Radar runs even when the day's stories are done (24 Dec 2026)
        from . import radar
        now_r = now_ist()
        radar_due = job == "radar" or (trigger in ("schedule", "timer") and now_r.weekday() < 5
                                         and now_r.hour >= 20 and not radar.done_today(stories_hist))
        if radar_due:
            try:
                made_r = radar.build(stories_hist, posts, terms, draft_mode)
            except Exception as e:
                if "429" in str(e):
                    blogger_full = True
                log(f"regulatory radar failed: {e}")
                made_r = None
            if made_r:
                entry, story, sources, member, image = made_r
                history.append(entry)
                save_json(config.STATE_FILE, history)
                published += 1
                body = (f"**Reviewer:** {member['name']}, {member['title']}  \n"
                        f"**[Request indexing in Search Console]({request_link(entry['url'])})**\n\n"
                        + report.story_report(entry, story, sources, image, [], index_lines, None))
                if not draft_mode:
                    try:
                        body += "\n" + "\n".join(social.share(story, entry["title"], entry["url"]))
                    except Exception as e:
                        log(f"social skipped: {e}")
                report.issue(f"[{member['name']}] " + ("Published: " if not draft_mode else "Test draft: ")
                             + entry["title"], body, ["desk-report", "published" if not draft_mode else "test"])
                posts.insert(0, {"title": entry["title"], "url": entry["url"], "labels": entry["labels"]})
        if job == "radar":
            target = published
    for topic in topics[:10]:
        if published >= target:
            break
        try:
            if topic.get("own"):
                from . import own
                made = own.make_story(topic)
            else:
                made = make_story(topic, posts)
        except Exception as e:
            log(f"story failed: {e}")
            topic["error"] = str(e)
            made = None
        if not made:
            if topic.get("format") == "explainer" and not draft_mode:
                try:
                    from . import official
                    official.mark(topic, "skipped")  # unreadable, failed checks or already covered: not retried
                except Exception as e:
                    log(f"official mark failed: {e}")
            if trigger == "tip":
                from . import tip
                tip.reply(f"Not written: the site already has this story: <b>{H.escape(topic['duplicate_of'])}</b>"
                          if topic.get("duplicate_of") else
                          "Not written: the AI writers (Gemini and Groq) were busy or down just now. "
                          "Send the same link again in a few minutes." if topic.get("error") else
                          "Not written: I could not find enough readable sources for this, or the checks failed. "
                          "Try another link about the same news (the regulator's page or a news report).")
            if urgent and topic.get("duplicate_of"):
                social.desk("ICC Desk: already covered",
                            f"The robot did not write this link because the site already has a story on the same "
                            f"event: {topic['duplicate_of']}\n\nLink: {topic_url}")
            elif urgent:
                social.desk("ICC Desk: could not write the urgent story",
                            f"The robot could not write a story from this link (sources unreadable or checks failed). "
                            f"See the Actions log, or write it by hand.\n\nLink: {topic_url}")
            continue
        story, sources = made
        hold = []
        draft_only = False  # a story resting only on a social post never goes live from the preview (23 Dec 2026)
        if topic.get("own"):  # the owner's own article: formatted only, never checked or held back
            from . import tip
        elif trigger == "tip":  # published only when confirmed; otherwise a draft the owner checks
            from . import tip
            if tip.social_only(sources):
                draft_only = True
                hold.append("only the social media post says this: no news report or official source found")
            elif not tip.confirmed(sources):
                hold.append("only one report found: no official source or second report yet")
            elif topic.get("unread"):  # the story came from the note alone (the HDFC Bank mix-up, 23 Dec 2026)
                hold.append("I could not open your link and wrote this from your note: check it is the right story")
            if tip.wants("draft"):
                hold.append("you asked for a draft")
            if len(today(stories_hist, lambda e: e.get("trigger") == "tip" and e.get("status") == "live")) >= tip.PER_DAY:
                hold.append(f"today's limit of {tip.PER_DAY} published tips is reached")
            if tip.confirmed(sources):
                story["hide_sources"] = True  # the owner's choice: no "Sources:" line on confirmed tip stories
        if trigger == "tip":
            story["tip"] = True                   # up to 6 glossary links
        title = fix_mojibake(story["titles"][story.get("best_title_index", 0)].strip())
        story["description"] = fix_mojibake(story.get("description", ""))
        labels = fix_labels(story.get("labels"), topic["section"])
        slug_words = " ".join(slugify(story.get("slug_words") or title, 6).split("-"))
        slug = slugify(slug_words, 6) or slugify(title, 6)
        now = now_ist()
        queries = list(story.get("image_queries") or []) + [GENERIC_PHOTO.get(topic["section"], "Mumbai skyline")]
        image = None
        options = []
        try:
            from . import cover
            if trigger == "tip":  # the tip line: up to 3 cover choices for the Telegram preview
                from . import tip
                options = cover.cover_options(title, story.get("synopsis", ""), topic["section"],
                                              f"{slug}-{now:%d%H%M}", f"{now:%Y/%m}", own=tip.owner_photo(),
                                              text=gates.story_text(story))
                image = options[0] if options else None
            else:
                image = cover.make_cover(title, story.get("synopsis", ""), topic["section"], sources,
                                         f"{slug}-{now:%d%H%M}", f"{now:%Y/%m}", text=gates.story_text(story))
        except Exception as e:
            log(f"cover step failed: {e}")
        if not image:
            image = images.make_image(queries, f"{slug}-{now:%d%H%M}", f"{now:%Y/%m}", topic["section"], title,
                                      summary=story.get("synopsis", ""))
        tops_today = today(stories_hist, lambda e: "Top Story" in e.get("labels", []))
        big = topic.get("level") == 1
        if not draft_mode and ((topic["score"] >= config.TOP_STORY_MIN_SCORE and len(tops_today) < 2)
                               or (big and len(tops_today) < 3)):
            labels.append("Top Story")
        member = team.reviewer_for(topic["section"], labels)
        if topic.get("own"):
            from . import own
            member = own.member(topic.get("own_by"), topic["section"])
        rel = related(title, labels, posts, k=4)

        def page_html(img):
            h = build_html(story, sources, img, terms, rel, f"{now:%d %B %Y}", reviewer_html=team.byline(member))
            if trigger == "tip" and tip.wants("embed") and tip.embed_html(topic_url) and "<h2" in h:
                i = h.index("<h2")
                h = h[:i] + tip.embed_html(topic_url) + h[i:]
            if topic.get("own"):
                h = own.links(h, story, terms)  # the owner's [text](url) links
            return h

        html = page_html(image)
        try:
            post = google.publish_post(title, slug_words, html, labels, draft_mode or trigger == "tip")
        except Exception as e:
            if "429" in str(e):
                log("Blogger's daily limit reached: stopping this run")
                blogger_full = True
                break
            raise
        if trigger == "tip" and not draft_mode and not draft_only:  # preview on Telegram, then live by itself
            from . import tip
            auto = not hold
            state = {"image": image}

            def switch(i):
                state["image"] = options[i - 1]
                google.update_post(post["id"], content=page_html(state["image"]))

            confirmed_by = [s["outlet"] for s in sources if s.get("official") or not tip.is_social(s.get("url"))] \
                if tip.confirmed(sources) else []
            tip.preview(post["id"], title, story.get("synopsis", ""), options, 1, confirmed_by,
                        f"{member['name']}, {member['title']}", len(re.sub(r"<[^>]+>", " ", html).split()), auto, hold,
                        f"https://www.blogger.com/blog/post/edit/{config.BLOG_ID}/{post.get('id')}",
                        status="✍️ Your article, word for word" if topic.get("own") else None)
            decision = tip.review(post["id"], auto, options, switch)
            image = state["image"]
            if decision == "publish":
                post = google.publish_draft(post["id"], title, slug_words)
                hold = []
            else:
                draft_mode = True
                if auto:
                    hold.append("you tapped Hold")
                elif not hold:
                    hold.append(f"no tap within {tip.ASK_MIN} minutes")
        elif trigger == "tip":
            draft_mode = True
        entry = {"kind": "story", "topic": topic["headline"], "title": title,
                 "status": "draft" if draft_mode else "live", "url": post.get("url"), "post_id": post.get("id"),
                 "edit_url": f"https://www.blogger.com/blog/post/edit/{config.BLOG_ID}/{post.get('id')}",
                 "labels": labels, "section": topic["section"], "score": topic["score"],
                 "outlets": topic["outlets"], "official": topic["official"], "trend": topic["trend"],
                 "signals": topic.get("signals", []), "time": now.isoformat(),
                 "image": image and image.get("hosted_url"), "model": story.get("model"),
                 "image_by": image and not image.get("fallback") and image.get("by"),
                 "image_site": image and image.get("site"), "image_credit_url": image and image.get("credit_url"),
                 "image_site_url": image and image.get("site_url"), "description": story.get("description"),
                 "reviewer": member["name"], "trigger": trigger if urgent else "slot",
                 "level": topic.get("level"), "source_url": topic.get("source_url"),
                 "source_urls": [x.get("url") for x in sources][:6], "event": topic.get("event")}
        if image and image.get("library"):
            entry["image_library"] = image["library"]
            from . import library
            library.remember(image["library"], post.get("id"))  # drafts too: a draft may be published by hand
        history.append(entry)
        save_json(config.STATE_FILE, history)
        log(f"{entry['status'].upper()}: {title} -> {entry['url']}")
        if topic.get("format") == "explainer" and not draft_mode:
            try:
                from . import official
                official.mark(topic, "written", entry["url"])
            except Exception as e:
                log(f"official mark failed: {e}")

        gl = None
        try:
            if urgent:
                raise RuntimeError("skipped for an urgent story (fast mode)")
            new_today = len(today(history, lambda e: e.get("kind") == "glossary" and e.get("action") == "new"))
            gl = glossary.run(story, post, sources, history, new_today, draft=draft_mode)
            if gl:
                history.append({"kind": "glossary", "time": now_ist().isoformat(), **gl})
                save_json(config.STATE_FILE, history)
        except Exception as e:
            log(f"glossary step failed: {e}")
        body = report.story_report(entry, story, sources, image, [], index_lines, gl)
        warn = gates.forecast_flags(story, sources)
        if warn:
            body = "### Please check\n" + "\n".join(f"- {w}" for w in warn) + "\n\n" + body
        body = (f"**Reviewer:** {member['name']}, {member['title']}  \n"
                f"**[Request indexing in Search Console]({request_link(entry['url'])})** "
                f"(open, then press 'Request indexing'; about 10 a day)\n\n" + body)
        if not draft_mode:
            try:
                from . import social
                body += "\n" + "\n".join(social.share(story, title, entry["url"]))
            except Exception as e:
                log(f"social sharing failed: {e}")
        report.issue(("🔴 URGENT " if urgent and not draft_mode else "") + f"[{member['name']}] " +
                     ("Published: " if not draft_mode else "Test draft: ") + title,
                     (f"**Urgent story from the official-source watcher. {member['name']}, please review within 30 "
                      f"minutes and request indexing.**\n\n" if urgent and not draft_mode and trigger != "tip" else "")
                     + (f"**From the owner's tip line.**\n\n" if trigger == "tip" else "") + body,
                     ["desk-report", "published" if not draft_mode else "test"])
        if trigger == "tip":
            from . import tip
            if hold:
                tip.reply(f"📝 Saved as a <b>draft</b>: {H.escape(title)}\nWhy: {H.escape('; '.join(hold))}.\n"
                          f"<a href=\"{entry['edit_url']}\">Open the draft in Blogger</a>, check it, then press Publish.")
            else:
                tip.reply(f"✅ Published: <a href=\"{entry['url']}\">{H.escape(title)}</a>\n"
                          f"Cover: {H.escape((image or {}).get('kind', 'none'))} · Sources: {len(sources)}\n"
                          f"<a href=\"{request_link(entry['url'])}\">Request indexing</a>")
        index_lines = []
        published += 1
        posts.insert(0, {"title": title, "url": entry["url"], "labels": labels})  # next story in this run can't repeat it

    if blogger_full:
        report.issue(f"Desk run {now_ist():%d %b %H:%M}: Blogger's daily limit reached",
                     "Blogger refused to save new posts (\"Resource has been exhausted\"). This is Blogger's daily "
                     "cap on creating and changing posts and pages, not a fault in the robot. It resets by itself; "
                     "the next run will try again. Nothing needs doing.", ["desk-report"])
    elif not urgent:
        team.ensure(history, refresh=(now_ist().weekday() == 0 and now_ist().hour < 9 and not draft_mode))
        try:  # tracker pages: press releases (every run), webinars (daily), conferences (weekly)
            from . import trackers
            trackers.refresh(draft_mode)
        except Exception as e:
            log(f"trackers skipped: {e}")
    if published and not draft_mode:
        google.submit_sitemap()
    if not draft_mode and trigger != "tip":
        from . import desc_queue
        desc_queue.sync(history)
    if published == 0 and target > 0 and not blogger_full and trigger != "tip":  # tips reply on Telegram instead
        report.issue(f"Desk run {now_ist():%d %b %H:%M}: nothing published",
                     "No topic produced a story that passed the checks after automatic fixing. "
                     "See the Actions log for details. The next run will try again.", ["desk-report", "needs-review"])
    now = now_ist()
    if (now.hour >= 22 or now.hour < 4) and not draft_mode and not urgent:  # the 22:55 run, even when GitHub starts it late
        report.daily_summary(history)
    if now.weekday() == 0 and now.hour < 9 and not draft_mode and not urgent:
        report.weekly_search_report(google)
    save_json(config.STATE_FILE, history)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        traceback.print_exc()
        report.issue(f"Desk run {now_ist():%d %b %H:%M} FAILED", "```\n" + traceback.format_exc()[-5000:] + "\n```",
                     ["desk-report", "error"])
        sys.exit(1)
