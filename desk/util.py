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


_MOJI = re.compile("[\u00c2\u00c3\u00e2][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013-\u2122]+")


def fix_mojibake(text):
    """Repair UTF-8 text that was read as Latin-1/cp1252 (e.g. 'â‚¹100' -> '₹100', 'NiÃ±o' -> 'Niño')."""
    if not text or not _MOJI.search(text):
        return text

    def one(m):
        s = m.group(0)
        for enc in ("cp1252", "latin-1"):
            try:
                return s.encode(enc).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        return s
    return _MOJI.sub(one, text)
