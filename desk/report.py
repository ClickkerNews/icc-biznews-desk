"""Post the run report as a GitHub Issue (GitHub emails it and pushes it to the GitHub mobile app)."""
import os

import requests

from . import config
from .util import log


def issue(title, body, labels):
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


def story_report(entry, story, sources, image, problems, index_lines):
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
    if index_lines:
        lines += ["", "### Google indexing of earlier robot stories", *index_lines]
    lines += ["", "_To unpublish: open the Blogger link above, then Revert to draft. "
                  "To pause the robot: Settings, Secrets and variables, Actions, Variables, set DESK_PAUSED to true._"]
    return "\n".join(lines)
