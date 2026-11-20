"""On-demand: add more Search descriptions to the extension's list right now (no story is written)."""
import os
import sys

from . import config, desc_queue
from .util import load_json, log

if __name__ == "__main__":
    count = os.getenv("DESC_COUNT") or "50"
    os.environ["DESC_ARCHIVE_PER_RUN"] = str(max(1, min(500, int(count))))
    log(f"preparing up to {os.environ['DESC_ARCHIVE_PER_RUN']} more descriptions")
    desc_queue.sync(load_json(config.STATE_FILE, []))
    sys.exit(0)
