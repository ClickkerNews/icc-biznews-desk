"""Move post pictures from GitHub (jsDelivr, ClickkerNews/iccbiznews-media) to Blogger's own image hosting.

Blogger's API cannot upload images, so this works with one manual step (same method as bijlinews.com):
 1. The robot keeps a list of every picture in a live post that is still served from the media repo
    (state/img_queue.json). Each desk run adds the pictures of the newest posts; once a day it checks all posts.
 2. Once a day (workflow images.yml) the desk gets an email with the waiting pictures attached (newest first,
    at most 40 files / 18 MB per email) and a button to the Blogger draft "Image store (do not publish)".
 3. The owner downloads the attachments, opens that draft, Insert image -> Upload from computer -> selects all
    -> Insert, then Update. Never Publish.
 4. At the start of every desk run the robot reads the Image store draft, finds each uploaded picture by
    comparing the pictures themselves (64-bit dHash, Blogger may rename files), and replaces the GitHub
    address in the post with the Blogger address (size s1600). Posts keep working with the GitHub address until then.

Run by hand: python -m desk.imagestore email | swap | scan
"""
import html as H
import io
import os
import re
import smtplib
import sys
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests
from PIL import Image

from . import config
from .util import log, load_json, save_json, now_ist

QUEUE = "state/img_queue.json"
STORE_LABEL = "image-store"
STORE_TITLE = "Image store (do not publish)"
JSD = re.compile(r"https://cdn\.jsdelivr\.net/gh/" + re.escape(config.MEDIA_REPO) +
                 r"@[0-9a-f]{7,40}/[^\"'\s<>)]+?\.(?:jpe?g|png|webp)", re.I)
BLOGGER_IMG = re.compile(r'(?:src|href)="(https://(?:blogger\.googleusercontent\.com|\d\.bp\.blogspot\.com)/[^"]+)"')
MAX_FILES, MAX_BYTES = 50, 18_000_000
HASH_PER_RUN = 60


def _q():
    q = load_json(QUEUE, {})
    q.setdefault("items", {})      # url -> {posts: [ids], title, date, hash, done, blogger_url}
    q.setdefault("store_seen", [])  # Blogger addresses in the Image store already compared
    return q


def _api():
    from . import google
    return google


def _today():
    return now_ist().strftime("%Y-%m-%d")


# ---------- 1. find the pictures still on GitHub ----------
def _add_posts(q, posts):
    added = 0
    for p in posts:
        for u in dict.fromkeys(JSD.findall(p.get("content") or "")):
            it = q["items"].get(u)
            if it is None:
                q["items"][u] = {"posts": [p["id"]], "title": p.get("title", ""),
                                 "date": (p.get("published") or "")[:10], "hash": None, "done": ""}
                added += 1
            elif p["id"] not in it["posts"]:
                it["posts"].append(p["id"])
                if it.get("done"):            # picture used again in a new post: move that post too
                    it["done"] = ""
    return added


def _recent_with_bodies(n=40):
    g = _api()
    r = requests.get(f"{g.BLOG}/posts", headers=g._h(), timeout=60,
                     params={"maxResults": n, "fetchBodies": "true", "status": "live",
                             "fields": "items(id,title,url,published,content)"})
    r.raise_for_status()
    return r.json().get("items", [])


def scan(q, full=False):
    posts = _api().all_posts(with_bodies=True) if full else _recent_with_bodies()
    added = _add_posts(q, posts)
    if full:
        q["full_scan"] = _today()
    if added:
        log(f"images to Blogger: {added} new picture(s) waiting")
    return added


def _dhash(im):
    g = im.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.getdata())
    return sum(1 << i for i in range(64) if px[(i // 8) * 9 + i % 8] > px[(i // 8) * 9 + i % 8 + 1])


def _hash_missing(q, limit=HASH_PER_RUN):
    n = 0
    for u, it in q["items"].items():
        if it.get("hash") is None and not it.get("done") and n < limit:
            try:
                it["hash"] = _dhash(Image.open(io.BytesIO(requests.get(u, timeout=30).content)))
            except Exception as e:
                log(f"images to Blogger: could not read {u.rsplit('/', 1)[-1]} ({e})")
            n += 1


def waiting(q):
    return sorted([(u, it) for u, it in q["items"].items() if not it.get("done")],
                  key=lambda x: x[1].get("date", ""), reverse=True)


# ---------- 2. the Image store draft ----------
def _sized(url, size):
    if re.search(r"/(s\d+|w\d+-h\d+)[^/]*/[^/]+$", url):
        return re.sub(r"/(s\d+|w\d+-h\d+)[^/]*/([^/]+)$", rf"/{size}/\2", url)
    if "=" in url.rsplit("/", 1)[-1]:
        return url.rsplit("=", 1)[0] + "=" + size
    return url


def store(create=True):
    g = _api()
    r = requests.get(f"{g.BLOG}/posts", headers=g._h(), timeout=60,
                     params={"status": "draft", "labels": STORE_LABEL, "fetchBodies": "true", "maxResults": 5})
    r.raise_for_status()
    items = [p for p in r.json().get("items", []) if STORE_LABEL in (p.get("labels") or [])]
    if items:
        return items[0]
    if not create:
        return None
    body = ("<p>This draft only holds pictures for the site. NEVER publish it. Upload the pictures from the "
            "daily email here (Insert image, Upload from computer, select all, Insert), then press Update.</p>")
    r = requests.post(f"{g.BLOG}/posts", headers=g._h(), params={"isDraft": "true"}, timeout=60,
                      json={"title": STORE_TITLE, "content": body, "labels": [STORE_LABEL]})
    r.raise_for_status()
    return r.json()


def edit_url(post):
    return f"https://www.blogger.com/blog/post/edit/{config.BLOG_ID}/{post['id']}"


# ---------- 3. swap posts to the Blogger address ----------
def swap(q):
    todo = [(u, it) for u, it in waiting(q) if it.get("hash") is not None]
    if not todo:
        return 0
    st = store(create=False)
    if not st:
        return 0
    seen = set(q["store_seen"])
    fresh = [u for u in dict.fromkeys(BLOGGER_IMG.findall(st.get("content", ""))) if u not in seen]
    if not fresh:
        return 0
    g, moved = _api(), 0
    for bu in fresh:
        try:
            h = _dhash(Image.open(io.BytesIO(requests.get(_sized(bu, "s400"), timeout=30).content)))
        except Exception:
            continue                      # try again next run
        q["store_seen"].append(bu)
        match = None
        for u, it in todo:
            if not it.get("done") and bin(h ^ it["hash"]).count("1") <= 6:
                match = (u, it)
                break
        if not match:
            continue
        u, it = match
        new = _sized(bu, "s1600")
        left = []
        for pid in it["posts"]:
            try:
                r = requests.get(f"{g.BLOG}/posts/{pid}", headers=g._h(), timeout=60)
                if r.status_code == 404:
                    continue                  # post deleted
                r.raise_for_status()
                content = r.json().get("content", "")
                if u in content:
                    g.update_post(pid, content=content.replace(u, new))
            except Exception as e:
                log(f"images to Blogger: post {pid} not updated ({e})")
                left.append(pid)
        if left:
            it["posts"] = left
            continue
        it["done"], it["blogger_url"] = _today(), new
        moved += 1
        log(f"images to Blogger: moved '{it['title'][:60]}'")
    # keep the list small: drop moved pictures after 30 days
    cutoff = (now_ist().date().toordinal() - 30)
    for u in [u for u, it in q["items"].items()
              if it.get("done") and it["done"][:4].isdigit()
              and _ordinal(it["done"]) < cutoff]:
        del q["items"][u]
    return moved


def _ordinal(d):
    from datetime import date
    try:
        return date.fromisoformat(d[:10]).toordinal()
    except Exception:
        return 0


def step():
    """Called at the start of every desk run. Never breaks the run."""
    try:
        q = _q()
        moved = swap(q)
        scan(q, full=q.get("full_scan") != _today())
        _hash_missing(q)
        save_json(QUEUE, q)
        return moved
    except Exception as e:
        log(f"images to Blogger: skipped this run ({e})")
        return 0


# ---------- the daily email ----------
def email():
    q = _q()
    todo = waiting(q)
    if not todo:
        log("images to Blogger: nothing waiting, no email")
        return
    user, pw = os.getenv("GMAIL_USER", ""), os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    to = os.getenv("REPORT_TO", "") or user
    if not user or not pw:
        log("images to Blogger: email not set up")
        return
    st = store(create=True)
    msg = MIMEMultipart()
    size, rows, names = 0, [], set()
    for u, it in todo:
        try:
            data = requests.get(u, timeout=60).content
        except Exception:
            continue
        if len(rows) >= MAX_FILES or size + len(data) > MAX_BYTES:
            break
        name = u.rsplit("/", 1)[-1]
        while name in names:
            name = "x-" + name
        names.add(name)
        part = MIMEApplication(data, _subtype="jpeg" if name.lower().endswith(("jpg", "jpeg")) else "octet-stream")
        part.add_header("Content-Disposition", "attachment", filename=name)
        msg.attach(part)
        size += len(data)
        rows.append(f"<li>{H.escape(it['title'])} <span style='color:#888'>({it.get('date', '')})</span></li>")
    more = len(todo) - len(rows)
    msg["Subject"] = f"[ICC BizNews] Pictures to upload to Blogger: {len(rows)} today" + (f" ({more} more waiting)" if more > 0 else "")
    msg["From"], msg["To"] = f"ICC BizNews Desk <{user}>", to
    body = f"""<div style="font-family:Arial,sans-serif;max-width:640px;font-size:15px">
<p style="font-size:17px;font-weight:700">{len(rows)} picture(s) to upload to Blogger today (about 2 minutes)</p>
<ol><li>Download all the pictures attached to this email.</li>
<li><a href="{edit_url(st)}" style="background:#d4a843;color:#0b1f3a;padding:6px 12px;border-radius:6px;text-decoration:none;font-weight:700">Open the Image store draft</a></li>
<li>Insert image &rarr; Upload from computer &rarr; select all the pictures &rarr; Insert, then press <b>Update</b>.
<b>Never press Publish.</b></li></ol>
<p>The robot does the rest on its next run: each story switches to the Blogger copy of its picture.
Until then the stories keep working with the GitHub copy.</p>
<p><b>Stories:</b></p><ul>{''.join(rows)}</ul>
{f'<p>{more} more picture(s) will come in the next email(s).</p>' if more > 0 else ''}</div>"""
    msg.attach(MIMEText(body, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(user, pw)
        s.sendmail(user, [a.strip() for a in to.split(",") if a.strip()], msg.as_string())
    log(f"images to Blogger: email sent with {len(rows)} picture(s), {more} still waiting")


if __name__ == "__main__":
    cmd = (sys.argv[1:] or [""])[0]
    if cmd == "email":
        email()
    elif cmd in ("swap", "scan"):
        q = _q()
        print(swap(q) if cmd == "swap" else scan(q, full=True))
        _hash_missing(q, limit=500)
        save_json(QUEUE, q)
    else:
        print(__doc__)
