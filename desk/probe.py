"""One-off check: how does the Blogger API store a post's Search description?"""
import json
import os

import requests

from . import google
from .util import log

pid = os.getenv("PROBE_POST_ID", "617751701877122378")
r = requests.get(f"{google.BLOG}/posts/{pid}", headers=google._h(), timeout=30,
                 params={"view": "ADMIN", "fetchBody": "false"})
j = r.json()
log(f"status {r.status_code}; fields: {sorted(j.keys())}")
log("customMetaData: " + json.dumps(j.get("customMetaData"))[:600])
for k, v in j.items():
    if isinstance(v, str) and "leverage ratio for D-SIBs and 3.5%" in v:
        log(f"description found in field '{k}'")
