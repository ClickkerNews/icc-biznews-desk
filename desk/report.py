"""Send every report by email (Gmail) and also keep a copy as a GitHub Issue."""
import html as H
import os
import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

from . import config
from .util import log


def _md_to_html(md):
    out, pre = [], False
    for line in md.splitlines():
        if line.strip().startswith("```"):
            out.append("</pre>" if pre else '<pre style="white-space:pre-wrap;background:#f5f5f5;padding:10px;'
                                             'border-radius:6px;font-size:13px">')
            pre = not pre
            continue
        if pre:
            out.append(H.escape(line))
            continue
        t = H.escape(line)
        t = re.sub(r"!\[[^\]]*\]\(([^)]+)\)", r'<img src="\1" style="max-width:560px;width:100%;border-radius:6px">', t)
        t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        if t.startswith("### "):
            t = f"<h3>{t[4:]}</h3>"
        elif t.startswith("## "):
            t = f"<h2>{t[3:]}</h2>"
        elif t.startswith("- "):
            t = f"&bull; {t[2:]}<br>"
        elif t.strip():
            t += "<br>"
        out.append(t)
    return '<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.6">' + "\n".join(out) + "</div>"


def email(title, body):
    user, pw = os.getenv("GMAIL_USER", ""), os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not user or not pw:
        log("email not set up (GMAIL_USER / GMAIL_APP_PASSWORD secrets missing)")
        return False
    to = os.getenv("REPORT_TO", "") or user
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = f"[ICC BizNews] {title}", f"ICC BizNews Desk <{user}>", to
    msg.attach(MIMEText(body, "plain", "utf-8"))
    msg.attach(MIMEText(_md_to_html(body), "html", "utf-8"))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(user, pw)
            s.sendmail(user, [a.strip() for a in to.split(",") if a.strip()], msg.as_string())
        log("report emailed")
        return True
    except Exception as e:
        log(f"email failed: {e}")
        return False


def issue(title, body, labels):
    email(title, body)
    token = os.getenv("GITHUB_TOKEN", "")
    if not token:
        log("no GITHUB_TOKEN; report below\n" + body)
        return None
    r = requests.post(f"https://api.github.com/repos/{config.GITHUB_REPO}/issues", timeout=30,
                      headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                      json={"title": title, "body": body[:65000], "labels": labels})
    if r.status_code >= 300:
        log(f"issue failed: {r.status_code} {r.text[:300]}")
        return None
    return r.json().get("html_url")


def story_report(entry, story, sources, image, problems, index_lines, gl=None):
    title = entry["title"]
    status = "PUBLISHED" if entry["status"] == "live" else "SAVED AS DRAFT"
    link = entry.get("url") if entry["status"] == "live" else entry.get("edit_url")
    lines = [f"## {status}: [{title}]({link})", ""]
    if image and image.get("hosted_url"):
        lines += [f"![cover]({image['hosted_url']})", ""]
    lines += [f"**Description:** {story.get('description')}",
              f"**Labels:** {', '.join(entry['labels'])}",
              f"**Momentum score:** {entry['score']} from {len(entry['outlets'])} outlets "
              f"(official source: {'yes' if entry['official'] else 'no'}, Google Trends match: "
              f"{'yes' if entry['trend'] else 'no'})",
              f"**Search signals:** {', '.join(entry.get('signals') or []) or 'news momentum only'}",
              f"**Written by:** {story.get('model')}",
              f"**Copied wording:** {story.get('copied_ratio', 0):.1%} of 8-word phrases (limit 8%)",
              f"**Edit in Blogger:** {entry.get('edit_url')}", ""]
    if problems:
        lines += ["### Why it was saved as a draft", *[f"- {p}" for p in problems],
                  "", "Fix it in Blogger and press Publish, or delete the draft.", ""]
    lines += ["### Headline options", *[f"{i + 1}. {t}{'  **(used)**' if i == story.get('best_title_index', 0) else ''}"
                                      for i, t in enumerate(story.get("titles", []))], ""]
    lines += ["### Fact sheet (check these first)", "| Figure | What it refers to | Source |", "|---|---|---|"]
    for f in story.get("facts", []):
        i = f.get("source_index", 0)
        s = sources[i] if isinstance(i, int) and 0 <= i < len(sources) else None
        src = f"[{s['outlet']}]({s['url']})" if s else "?"
        lines.append(f"| {f.get('figure', '')} | {f.get('claim', '')} | {src} |")
    lines += ["", "### Sources", *[f"- [{s['outlet']}]({s['url']}): {s['title']}" for s in sources]]
    if image:
        lines += ["", f"Photo: {image.get('by')} / {image.get('site')} ({image.get('credit_url')}), "
                      f"search '{image.get('query')}'"]
    if gl:
        verb = {"new": "New glossary page", "refreshed": "Refreshed glossary page",
                "draft": "Glossary page (saved as draft, test mode)"}.get(gl.get("action"), "Glossary")
        lines += ["", f"### {verb}", f"[{gl.get('title')}]({gl.get('url')})"
                  + (f" (added to the BFSI Glossary under {gl['category']})" if gl.get("action") == "new" else "")]
    if index_lines:
        lines += ["", "### Google indexing of earlier robot stories", *index_lines]
    lines += ["", "_To unpublish: open the Blogger link above, then Revert to draft. "
                  "To pause the robot: Settings, Secrets and variables, Actions, Variables, set DESK_PAUSED to true._"]
    return "\n".join(lines)


def daily_summary(history):
    from datetime import timedelta
    from .util import now_ist
    day = now_ist() - timedelta(hours=5)  # a late-starting 22:55 run (after midnight) still reports the right day
    d = f"{day:%Y-%m-%d}"
    todays = [h for h in history if h.get("time", "").startswith(d)]
    stories = [h for h in todays if h.get("kind", "story") == "story"]
    gls = [h for h in todays if h.get("kind") == "glossary"]
    lines = [f"## ICC BizNews Desk: {day:%A %d %B %Y}", "",
             f"**{len(stories)} stories** and **{len(gls)} glossary updates** today.", "", "### Stories"]
    for h in stories:
        lines.append(f"- [{h['title']}]({h.get('url') or h.get('edit_url')}) ({h.get('section')}, "
                     f"{'Top Story, ' if 'Top Story' in h.get('labels', []) else ''}written by {h.get('model')})")
    if gls:
        lines += ["", "### Glossary"] + [f"- {g.get('action')}: [{g.get('title')}]({g.get('url')})" for g in gls]
    idx = [h for h in history[-15:] if h.get("index")]
    if idx:
        lines += ["", "### Google indexing (recent stories)"] + [f"- {h['title']}: {h['index']}" for h in idx]
    try:
        from .social import whatsapp_digest
        lines += whatsapp_digest([h for h in stories if h.get("status") == "live" and h.get("url")])
    except Exception as e:
        log(f"whatsapp digest failed: {e}")
    issue(f"Daily summary {day:%d %b %Y}: {len(stories)} stories", "\n".join(lines), ["desk-summary"])


def weekly_search_report(google):
    from .util import now_ist
    try:
        totals = google.search_analytics(7, ["date"], 10)
        pages = google.search_analytics(7, ["page"], 500)
        queries = google.search_analytics(7, ["query"], 50)
    except Exception as e:
        issue("Weekly Search Console report failed", f"{e}", ["desk-report", "error"])
        return
    clicks = sum(r.get("clicks", 0) for r in totals)
    impr = sum(r.get("impressions", 0) for r in totals)
    near = sorted([r for r in pages if 8 <= r.get("position", 99) <= 20],
                  key=lambda r: -r.get("impressions", 0))[:10]
    lines = [f"## Search Console: week to {now_ist():%d %B %Y}", "",
             f"**Clicks:** {clicks:.0f} &middot; **Impressions:** {impr:.0f}", "", "### Top queries",
             "| Query | Clicks | Impressions | Position |", "|---|---|---|---|"]
    lines += [f"| {r['keys'][0]} | {r['clicks']:.0f} | {r['impressions']:.0f} | {r['position']:.1f} |"
              for r in sorted(queries, key=lambda r: -r.get("impressions", 0))[:15]]
    lines += ["", "### Close to page 1 (position 8-20): worth improving",
              "| Page | Impressions | Position |", "|---|---|---|"]
    lines += [f"| {r['keys'][0]} | {r['impressions']:.0f} | {r['position']:.1f} |" for r in near] or ["| none yet | | |"]
    issue(f"Weekly Search Console report {now_ist():%d %b}", "\n".join(lines), ["desk-report", "weekly"])
