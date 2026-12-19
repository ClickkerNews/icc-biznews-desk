"""One-off content prune (17 Dec 2026, from the owner-approved review file).

The list (ITEMS below): {"path": "/2023/06/x.html", "kind": "post"|"page", "redirect_to": "/..." or None}.
mode=check  : finds every item on Blogger and prints what would happen (changes nothing).
mode=apply  : reverts each live item to draft (reversible: Blogger > Posts/Pages > open > Publish) and records it in
              state/prune_done.json with its id, so it can be republished later.
Redirects for merged/duplicate items are printed at the end; they are added by hand in Blogger > Settings >
Custom redirects (Blogger has no API for them).
Run: python -m desk.prune check | apply [list file]
A list file (e.g. state/prune_hide.txt: one path per line, "#" lines are notes) replaces ITEMS. 20 Dec 2026: the 930
pages hidden from Google on 17 Dec leave the site, so Blogger's sitemap lists only pages we want indexed.
"""
import sys
import time

import requests

from . import google
from .util import log, load_json, save_json

DONE = "state/prune_done.json"

# 40 items: 37 posts (34 very short, 3 duplicate stories) and 3 glossary pages that repeat another page's term
ITEMS = [
    {"path": "/2026/12/rbi-rate-hike-home-loan-emi_0591547086.html", "kind": "post", "redirect_to": "/2026/12/rbi-rate-hike-home-loan-emi.html", "why": "same story as another post"},
    {"path": "/2026/11/rbi-securitisation-amendment-2026.html", "kind": "post", "redirect_to": "/2026/12/rbi-aif-securitisation-amendment-2026.html", "why": "same story as another post"},
    {"path": "/2026/11/rbi-domestic-money-transfer-directions.html", "kind": "post", "redirect_to": "/2026/12/rbi-domestic-money-transfer-directions.html", "why": "same story as another post"},
    {"path": "/2024/10/rbi-mpc-announcements-gdp-growth.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/08/indusind-bank-receives-rbi-approval-to.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/08/top-fd-schemes-for-senior-citizens-in.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/06/yes-bank-restructuring-leads-to-layoffs.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/05/icici-securities-ups-yes-bank-stock.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/04/rbi-to-introduce-license-framework-for.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/04/rbl-bank-appoints-ex-south-indian-bank.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/04/canara-bank-axis-bank-what-gaurang-shah.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/04/rbi-defers-implementing-new-rules-for.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/02/paytm-payments-bank-says-no-fema.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/02/x-reacts-with-hilarious-memes-as-paytm.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/01/the-paytm-credit-card-on-upi.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/01/at-age-of-29-with-monthly-income-of-rs.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/01/study-bank-valuations-may-surge-by-7.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2024/01/chinas-central-bank-holds-medium-term.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/12/mitsubishi-ufj-financial-group-to-build.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/12/opting-out-of-insurance-policy-expect.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/11/unemployment-at-record-low-labour.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/11/forex-reserves-rise-by-257-bn-despite.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/10/rbi-gives-nod-to-ashok-vaswani-as-ceo.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/10/adani-group-all-set-to-secure-one-of.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/10/what-is-required-sip-investment-to.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/10/rbi-monetary-policy-rbi-retains.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/10/gst-council-to-decide-on-taxing.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/09/reserve-bank-of-india-net-purchased-35.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/09/93-of-rs-2000-notes-worth-rs-332.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/08/yes-bank-has-established.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/07/sri-lankan-central-bank-further-reduces.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/07/inflation-is-moving-in-different.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/06/s-global-has-revised-down-its-growth.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/06/turkeys-lira-hits-fresh-record-lows.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/06/fitch-raises-indias-gdp-forecast-to-63.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/06/government-appoints-swaminathan.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/2023/06/hdfc-credila-to-be-sold-to-private.html", "kind": "post", "redirect_to": None, "why": "very short"},
    {"path": "/p/merchant-discount-rate-mdr.html", "kind": "page", "redirect_to": "/p/merchant-discount-rate-upi-mdr.html", "why": "same term as /p/merchant-discount-rate-upi-mdr.html"},
    {"path": "/p/monetary-policy-committee-mpc.html", "kind": "page", "redirect_to": "/p/monetary-policy-committee-rbi.html", "why": "same term as /p/monetary-policy-committee-rbi.html"},
    {"path": "/p/google.html", "kind": "page", "redirect_to": "/p/google_9.html", "why": "same term as /p/google_9.html"}
]


def _post_by_path(path):
    r = requests.get(f"{google.BLOG}/posts/bypath", headers=google._h(), timeout=30,
                     params={"path": path, "fields": "id,title,url,status"})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def _pages_by_path():
    out, tok = {}, None
    for _ in range(40):
        params = {"status": "live", "fetchBodies": "false", "maxResults": 100, "fields": "items(id,title,url),nextPageToken"}
        if tok:
            params["pageToken"] = tok
        r = requests.get(f"{google.BLOG}/pages", headers=google._h(), timeout=30, params=params)
        r.raise_for_status()
        j = r.json()
        for p in j.get("items", []):
            out["/" + p["url"].split("/", 3)[3]] = p
        tok = j.get("nextPageToken")
        if not tok:
            break
    return out


def main(mode, list_file=None):
    if list_file:
        with open(list_file, encoding="utf-8") as f:
            items = [{"path": l.strip(), "kind": "page" if l.strip().startswith("/p/") else "post"}
                     for l in f if l.strip() and not l.startswith("#")]
    else:
        items = ITEMS
    log(f"{len(items)} items from {list_file or 'the built-in list'}")
    done = load_json(DONE, {})
    pages = _pages_by_path() if any(i["kind"] == "page" for i in items) else {}
    n_ok = n_skip = n_missing = 0
    for it in items:
        path = it["path"]
        if path in done:
            n_skip += 1
            continue
        found = pages.get(path) if it["kind"] == "page" else _post_by_path(path)
        if not found or (it["kind"] == "post" and found.get("status") not in (None, "LIVE")):
            log(f"not live / not found: {path}")
            n_missing += 1
            continue
        if mode != "apply":
            log(f"would revert {it['kind']} {found['id']}: {path}")
            n_ok += 1
            continue
        try:
            kind = "posts" if it["kind"] == "post" else "pages"
            r = requests.post(f"{google.BLOG}/{kind}/{found['id']}/revert", headers=google._h(), timeout=30)
            if r.status_code in (403, 429):  # Blogger's limit: stop cleanly, the next run carries on
                log(f"Blogger limit reached ({r.status_code}); stopping, run again later")
                break
            r.raise_for_status()
            time.sleep(0.3)
            done[path] = {"id": found["id"], "kind": it["kind"], "title": found.get("title", ""),
                          "redirect_to": it.get("redirect_to")}
            save_json(DONE, done)
            log(f"reverted to draft: {path}")
            n_ok += 1
        except Exception as e:
            log(f"revert failed for {path}: {e}")
    log(f"{mode}: {n_ok} {'reverted' if mode == 'apply' else 'ready'}, {n_skip} done earlier, {n_missing} not found")
    red = [(i["path"], i["redirect_to"]) for i in items if i.get("redirect_to")]
    if red:
        log("Custom redirects to add in Blogger (permanent):")
        for a, b in red:
            log(f"  {a} -> {b}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "check", sys.argv[2] if len(sys.argv) > 2 else None)
