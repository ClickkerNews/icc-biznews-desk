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

# Urgent stories started by the official-source watcher, per day (they count within the daily total).
URGENT_PER_DAY = int(os.getenv("URGENT_PER_DAY") or "2")

# ---------- cover images ----------
# The AI image library is the unpublished Blogger post "AI image library - do not publish" (this id).
LIBRARY_POST_ID = os.getenv("LIBRARY_POST_ID", "2218800863100612555").strip()
# Images in the draft that must never be used (file names without .jpg). Add more with commas in the
# repository variable LIBRARY_SKIP, e.g. "markets-04,legal-02".
LIBRARY_SKIP = ["stock-picks", "nifty-down-2", "stake-sale"] + \
    [s for s in os.getenv("LIBRARY_SKIP", "").split(",") if s.strip()]
# The same library image is not used again for this many days.
LIBRARY_REPEAT_DAYS = int(os.getenv("LIBRARY_REPEAT_DAYS") or "30")
# Stock photos (Unsplash, Pixabay, Wikimedia) are off. Set the variable STOCK_PHOTOS to "true" to use them
# again when no library image is available.
STOCK_PHOTOS = os.getenv("STOCK_PHOTOS", "false").strip().lower() == "true"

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
                       "insurance India", "mutual fund India", "fintech India"]  # no "Sensex Nifty": daily market reports stopped 17 Dec 2026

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
    "monetary policy": 3, "reserve bank": 3, "mpc": 3, "penalty": 2, "kyc": 2, "nbfcs": 3,
    "co-operative bank": 2, "cooperative bank": 2, "small finance bank": 3, "payments bank": 3,
    "payment bank": 3, "directions": 1, "circular": 1, "licence": 1, "license": 1, "crr": 3,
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

# Reader-focused glossary terms, written one per run when the day's story offers no new term.
# Each source's "text" is a short fact sheet checked by hand against that source; the AI may only use
# numbers that appear in it. Re-check these when rules change (last checked 2 December 2026).
CONSUMER_TERMS = [
    {"term": "Credit Score (CIBIL Score)", "also": ["Credit Score", "CIBIL Score"],
     "sources": [
        {"outlet": "Reserve Bank of India", "official": True,
         "title": "Frequency of reporting of credit information by credit institutions to credit information companies",
         "url": "https://website.rbi.org.in/web/rbi/-/notifications/frequency-of-reporting-of-credit-information-by-credit-institutions-to-credit-information-companies",
         "text": "RBI directed credit institutions to report credit information to credit information companies "
                 "(credit bureaus) every fortnight, that is on the 15th and the last day of each month, with "
                 "effect from 1 January 2025, instead of monthly. India has four credit information companies: "
                 "TransUnion CIBIL, Experian, Equifax and CRIF High Mark. RBI rules require each credit "
                 "information company to give every individual one free full credit report, including the "
                 "credit score, once in a calendar year."},
        {"outlet": "Business Standard", "official": False,
         "title": "RBI shortens frequency of bank reports to credit information companies",
         "url": "https://www.business-standard.com/finance/personal-finance/rbi-shortens-frequency-of-bank-reports-to-credit-information-companies-124080800668_1.html",
         "text": "A credit score is a three-digit number worked out by a credit bureau from a person's repayment "
                 "history; a higher score indicates lower credit risk. Faster reporting means repayments and new loans show up in a "
                 "borrower's credit report sooner."}]},
    {"term": "Health Insurance Waiting Period", "also": ["Waiting Period"],
     "sources": [
        {"outlet": "Business Today", "official": False,
         "title": "IRDAI reduces pre-existing disease waiting period from 4 to 3 years",
         "url": "https://www.businesstoday.in/personal-finance/insurance/story/irdai-reduces-pre-existing-disease-waiting-period-from-4-to-3-years-here-is-what-existing-policyholders-should-know-425325-2024-04-12",
         "text": "IRDAI's April 2024 health insurance rules cut the maximum waiting period for pre-existing "
                 "diseases from 4 years to 3 years. The moratorium period, after which an insurer cannot "
                 "reject a claim for non-disclosure except for proven fraud, was cut from 8 years to 5 years "
                 "of continuous coverage. The maximum waiting period for specified diseases was also set at "
                 "3 years. Insurers can no longer refuse health cover only on the basis of age."}]},
    {"term": "Gold Loan Loan-to-Value (LTV) Ratio", "also": ["Gold Loan LTV"],
     "sources": [
        {"outlet": "Business Standard", "official": False,
         "title": "Gold loan LTV raised to 85 per cent for loans up to Rs 2.5 lakh: RBI",
         "url": "https://www.business-standard.com/finance/news/gold-loan-ltv-raised-to-85-percent-up-to-rs-2-5-lakh-rbi-125060601173_1.html",
         "text": "Under the RBI's 2025 directions on lending against gold and silver collateral, the maximum "
                 "loan-to-value ratio is 85% for gold loans up to Rs 2.5 lakh, 80% for loans above Rs 2.5 lakh "
                 "and up to Rs 5 lakh, and 75% for loans above Rs 5 lakh. The LTV is the loan amount as a "
                 "share of the value of the gold pledged."},
        {"outlet": "EY India", "official": False, "title": "RBI gold loan guidelines 2025: impact assessment",
         "url": "https://ey.com/en_in/insights/strategy-transactions/rbi-gold-loan-guidelines-2025-impact-assessment-and-key-changes",
         "text": "The directions apply to banks and NBFCs and set common rules on valuation of gold, LTV, "
                 "repayment and return of pledged gold."}]},
    {"term": "NRE and NRO Accounts", "also": ["NRE Account", "NRO Account"],
     "sources": [
        {"outlet": "Reserve Bank of India", "official": True,
         "title": "FAQs: Accounts in India by Non-residents",
         "url": "https://www.rbi.org.in/scripts/FAQView.aspx?Id=52",
         "text": "Non-resident Indians can hold Non-Resident External (NRE) rupee accounts, funded from income "
                 "earned abroad, and Non-Resident Ordinary (NRO) rupee accounts, used for income earned in "
                 "India such as rent, dividends or pension. Balances in NRE accounts, principal and interest, "
                 "are freely repatriable. Interest on NRE accounts is exempt from income tax in India, while "
                 "interest on NRO accounts is taxable. Funds in NRO accounts can be repatriated up to USD 1 "
                 "million per financial year, subject to payment of applicable taxes."}]},
    {"term": "Free-Look Period", "also": ["Free Look Period"],
     "sources": [
        {"outlet": "Business Today", "official": False,
         "title": "IRDAI issues guidelines on policyholders' protection rights for life and health plans",
         "url": "https://www.businesstoday.in/personal-finance/insurance/story/insurance-policy-irdai-issues-guidelines-on-holders-protection-rights-for-life-health-plans-check-details-444666-2024-09-05",
         "text": "Under IRDAI's 2024 rules on protection of policyholders' interests, the free-look period for "
                 "life and health insurance policies is 30 days from receipt of the policy document, up from "
                 "15 days earlier. During the free-look period a policyholder who does not agree with the terms "
                 "can return the policy and get a refund of the premium, less proportionate risk premium for "
                 "the period of cover, medical examination costs and stamp duty."}]},
]
