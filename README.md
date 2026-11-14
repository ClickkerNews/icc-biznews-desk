# ICC BizNews Desk

Automatic BFSI news desk for [iccbiznews.com](https://www.iccbiznews.com). Twice a day (07:30 and 15:30 IST)
GitHub Actions:

1. finds the Indian banking/NBFC/fintech/insurance story with the most momentum (publisher RSS feeds,
   official RBI/SEBI/PIB feeds, Google News outlet counts, Google Trends India),
2. reads the source articles and writes an original story with Gemini (free tier), facts only from the sources,
3. finds a real photo (Unsplash, then Pixabay, then Wikimedia Commons), keeps faces in frame and adds the
   ICC BizNews branding,
4. publishes to Blogger with title, labels, internal links, glossary links, FAQ and sources,
5. resubmits the sitemap in Search Console,
6. opens a GitHub Issue with the result (GitHub emails it to you).

If a safety check fails (a number not found in the sources, wording too close to a source, a duplicate,
bad title/description length, no image) the story is saved as a **draft** and the Issue says why.

## Controls (Settings > Secrets and variables > Actions > Variables)
| Variable | Meaning |
|---|---|
| `DESK_PAUSED` | `true` stops all posting |
| `DESK_MODE` | `publish` (live) or `draft` (test) |
| `STORIES_PER_RUN` | stories per run (2 runs a day) |

Run by hand: Actions > ICC BizNews Desk > Run workflow.

## Secrets
`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` (from `tools/get_refresh_token.py`),
`GEMINI_API_KEY`, `UNSPLASH_ACCESS_KEY`, `MEDIA_TOKEN` (fine-grained token with Contents read/write on
`ClickkerNews/iccbiznews-media` only), optional `PIXABAY_API_KEY`.

This repository is private. Images go to the public `iccbiznews-media` repository and are served through the
jsDelivr CDN. No secret is ever stored in the code.
