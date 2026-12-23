"""Cover test (new version 23 Dec 2026): makes covers for the latest stories with the robot's REAL cover brief
(desk/cover.py: plan, scene rules, text check, photo editor). Publishes nothing and changes no post. Everything is
saved in review/cover-test/ for the owner to look at.  Run: python -m desk.cover_test  (STORY_DATE = one day only)"""
import glob
import json
import os

from . import config, cover
from .util import load_json, log

OUT = "review/cover-test"


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in glob.glob(f"{OUT}/*"):
        os.remove(f)
    day = os.getenv("STORY_DATE", "").strip()
    rows = [h for h in load_json(config.STATE_FILE, []) if h.get("kind", "story") == "story" and not h.get("radar")
            and h.get("title") and (not day or h.get("time", "").startswith(day))][-6:]
    out = []
    for i, h in enumerate(rows, 1):
        r = {"title": h["title"], "pictures": []}
        try:
            p = cover.plan(h["title"], h.get("description") or "")
        except Exception as e:
            log(f"cover test: no plan for {h['title']} ({e})")
            p = {}
        for n, key in enumerate(("prompt", "prompt_alt"), 1):
            c = cover._ai_one(p.get(key), h["title"], p.get("object") or "scene")
            name = f"{i:02d}-{n}.jpg" if c else None
            if c:
                with open(f"{OUT}/{name}", "wb") as f:
                    data = cover._jpeg(cover.add_mark(c["img"]))
                    f.write(data if isinstance(data, bytes) else data.getvalue())
            r["pictures"].append({"prompt": p.get(key), "file": name, "score": c and c.get("score")})
        log(f"cover test: {h['title'][:60]} -> {[x['file'] for x in r['pictures']]}")
        out.append(r)
    json.dump(out, open(f"{OUT}/results.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
