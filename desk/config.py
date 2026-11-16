"""Settings for the ICC BizNews Desk robot. Change values here, not in the code."""
import os

BLOG_ID = "5309869344449401587"
SITE = "https://www.iccbiznews.com"
SC_PROPERTY = "sc-domain:iccbiznews.com"

# How many stories each scheduled run publishes (2 runs a day -> 2 stories/day).
STORIES_PER_RUN = int(os.getenv("STORIES_PER_RUN", "1"))

# "publish" = go live automatically; "draft" = save as draft only (test mode).
MODE = os.getenv("DESK_MODE", "publish").strip().lower()

# Scheduled runs before this moment do nothing (ISO time, e.g. 2026-11-15T10:50:00+05:30). Empty = no limit.
START = os.getenv("DESK_START", "").strip()

# Kill switch: set the GitHub repository variable DESK_PAUSED to "true" to stop posting.
PAUSED = os.getenv("DESK_PAUSED", "false").strip().lower() == "true"

GEMINI_MODELS = [m for m in os.getenv(
    "GEMINI_MODELS", "").split(",") if m.strip()]  # empty = pick the newest free flash model automatically

# Score a story must reach to also get the homepage "Top Story" label.
TOP_STORY_MIN_SCORE = float(os.getenv("TOP_STORY_MIN_SCORE", "6"))

# Section labels used by the homepage blocks (must match existing Blogger labels).
SECTION_LABELS = ["banking", "NBFC", "fintech", "insurance", "IRDAI", "RBI",
                  "Regulatory Compliance", "Indian stock market", "Indian economy", "mutual funds"]

# Publisher RSS feeds used to find what is moving right now (outlet count = momentum).
NEWS_FEEDS = {
    "Economic Times BFSI": "https://economictimes.indiatimes.com/industry/banking/finance/rssfeeds/13358259.cms",
    "Economic Times Markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "Livemint Money": "https://www.livemint.com/rss/money",
    "Livemint Markets": "https://www.livemint.com/rss/markets",
    "Livemint Companies": "https://www.livemint.com/rss/companies",
    "Business Standard Finance": "https://www.business-standard.com/rss/finance-103.rss",
    "Business Standard Markets": "https://www.business-standard.com/rss/markets-106.rss",
    "BusinessLine Money & Banking": "https://www.thehindubusinessline.com/money-and-banking/feeder/default.rss",
    "BusinessLine Markets": "https://www.thehindubusinessline.com/markets/feeder/default.rss",
    "Moneycontrol Business": "https://www.moneycontrol.com/rss/business.xml",
    "NDTV Profit": "https://feeds.feedburner.com/ndtvprofit-latest",
}

# Official sources: a story backed by one of these gets a big boost and is used as the primary fact source.
OFFICIAL_FEEDS = {
    "RBI press releases": "https://www.rbi.org.in/pressreleases_rss.xml",
    "RBI notifications": "https://www.rbi.org.in/notifications_rss.xml",
    "SEBI": "https://www.sebi.gov.in/sebirss.xml",
    "PIB Finance": "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3",
}

GOOGLE_NEWS_QUERIES = ["RBI", "SEBI", "IRDAI", "NBFC", "UPI NPCI", "bank results India",
                       "insurance India", "mutual fund India", "fintech India", "Sensex Nifty"]

TRENDS_RSS = "https://trends.google.com/trending/rss?geo=IN"

# Words that make a topic relevant to an Indian BFSI audience (weight).
BFSI_TERMS = {
    "rbi": 3, "repo": 3, "sebi": 3, "irdai": 3, "npci": 3, "upi": 3, "nbfc": 3, "bank": 2, "banks": 2,
    "banking": 2, "lender": 2, "loan": 2, "loans": 2, "credit": 2, "deposit": 2, "deposits": 2, "npa": 3,
    "insurance": 2, "insurer": 2, "premium": 2, "mutual fund": 2, "sip": 2, "amc": 2, "fintech": 2,
    "payments": 2, "ipo": 1, "sensex": 1, "nifty": 1, "inflation": 2, "gdp": 2, "rupee": 1, "bond": 1,
    "yield": 1, "q2": 1, "q3": 1, "q4": 1, "q1": 1, "profit": 1, "nii": 3, "nim": 3, "gst": 1,
    "microfinance": 3, "gold loan": 3, "home loan": 2, "hdfc": 1, "sbi": 2, "icici": 1, "axis": 1,
    "kotak": 1, "lic": 2, "pension": 2, "pfrda": 3, "ibc": 3, "nclt": 2, "rbi governor": 3,
}
NEGATIVE_TERMS = ["cricket", "bollywood", "movie", "film", "celebrity", "horoscope", "football",
                  "election rally", "murder", "crime", "weather",
                  # routine RBI/SEBI notices that are not news for readers
                  "money market operations", "uapa", "sanctions list", "auction result", "auction of",
                  "treasury bills", "t-bills", "weekly statistical supplement", "reserve money for the week",
                  "lending and deposit rates of scheduled", "cut-off", "underwriting auction", "state government securities",
                  "variable rate repo", "variable rate reverse repo", "vrr auction", "vrrr auction",
                  "certificates of registration", "directions under section 35a", "foreign exchange turnover",
                  "sovereign gold bond scheme - premature redemption price"]

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/130.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/rss+xml,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}

# Names that must never appear on a cover photo (stock sites often mislabel bank buildings and logos).
BRAND_WORDS = ["sbi", "state bank", "hdfc", "icici", "axis", "kotak", "paytm", "phonepe", "google pay",
               "gpay", "mobikwik", "bajaj", "lic", "pnb", "bank of baroda", "canara", "yes bank", "indusind",
               "idfc", "rbi", "reserve bank", "sebi", "irdai", "npci", "bse", "nse", "logo", "visa", "mastercard",
               "amazon", "flipkart", "jio", "airtel", "tata", "reliance", "adani", "infosys", "wipro"]

STATE_FILE = "state/history.json"
GITHUB_REPO = os.getenv("GITHUB_REPOSITORY", "ClickkerNews/icc-biznews-desk")  # private: code, reports
MEDIA_REPO = os.getenv("MEDIA_REPO", "ClickkerNews/iccbiznews-media")         # public: images only
MEDIA_BRANCH = "main"
