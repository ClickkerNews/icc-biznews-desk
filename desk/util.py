import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone, timedelta

IST = timezone(timedelta(hours=5, minutes=30))


def log(msg):
    print(f"[{datetime.now(IST):%H:%M:%S}] {msg}", flush=True)


def tokens(text):
    text = unicodedata.normalize("NFKD", text or "").lower()
    return re.findall(r"[a-z0-9][a-z0-9.%]*", text)


def jaccard(a, b):
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def slugify(text, max_words=7):
    words = [w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
             if w not in {"a", "an", "the", "of", "to", "in", "on", "for", "and", "with", "its"}]
    return "-".join(words[:max_words])


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def need_env(name):
    v = os.getenv(name, "").strip()
    if not v:
        log(f"missing secret {name}")
        sys.exit(2)
    return v


def now_ist():
    return datetime.now(IST)
