"""Share each new story where it brings readers back to iccbiznews.com: Telegram (automatic),
X (one-tap link in the email) and WhatsApp (daily ready-to-paste message)."""
import html as H
import os
import urllib.parse

import requests

from . import writer
from .util import log

HOOK_PROMPT = """You write the social media teaser for an ICC BizNews story. The goal is a CLICK to the website.

STORY TITLE: {title}
STORY SUMMARY: {synopsis}
KEY POINTS: {points}

Rules:
- Use ONLY facts from the title, summary and key points. Never invent anything.
- Create curiosity: say what changed and who is affected, but hold back the key detail
  (the exact number, the deadline, the list of banks...) so readers open the story to learn it.
- No clickbait lies, no ALL CAPS, at most one emoji.
- "telegram": 1-2 sentences, max 220 characters.
- "x": max 200 characters, may end with 1-2 relevant hashtags such as #RBI #Banking.
Return ONLY JSON: {{"telegram": "", "x": ""}}"""


def utm(url, source):
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}utm_source={source}&utm_medium=social&utm_campaign=icc_desk"


def hooks(story, title):
    points = "; ".join(p for sec in story.get("sections", [])[:3] for p in sec.get("paragraphs", [])[:1])[:1200]
    try:
        out = writer.ask_json(HOOK_PROMPT.format(title=title, synopsis=story.get("synopsis", ""), points=points),
                              budget=60)
        return {"telegram": (out.get("telegram") or "").strip()[:300], "x": (out.get("x") or "").strip()[:230]}
    except Exception as e:
        log(f"social teaser failed: {e}")
        return {"telegram": story.get("synopsis", "")[:220], "x": title[:200]}


def telegram(text, title, url):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHANNEL", "").strip()
    if not token or not chat:
        log("telegram not set up (TELEGRAM_BOT_TOKEN secret / TELEGRAM_CHANNEL variable)")
        return False
    link = utm(url, "telegram")
    msg = (f"<b>{H.escape(title)}</b>\n\n{H.escape(text)}\n\n"
           f'👉 <a href="{H.escape(link)}">Read the full story on ICC BizNews</a>')
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30, json={
            "chat_id": chat, "text": msg, "parse_mode": "HTML",
            "link_preview_options": {"url": link, "prefer_large_media": True}})
        ok = r.ok and r.json().get("ok")
        log("posted to Telegram" if ok else f"telegram failed: {r.text[:200]}")
        return bool(ok)
    except Exception as e:
        log(f"telegram failed: {e}")
        return False


def desk(html_text):
    """Message to the editors' Telegram group (ICC Desk). Never raises."""
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_DESK_CHAT", "").strip()
    if not token or not chat:
        log("desk alert not sent (TELEGRAM_DESK_CHAT variable not set)")
        return False
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30, json={
            "chat_id": chat, "text": html_text[:4000], "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True}})
        return bool(r.ok and r.json().get("ok"))
    except Exception as e:
        log(f"desk alert failed: {e}")
        return False


def x_intent(text, url):
    return "https://x.com/intent/post?" + urllib.parse.urlencode({"text": text, "url": utm(url, "x")})


def share(story, title, url):
    """Returns report lines for the story email."""
    h = hooks(story, title)
    tg = telegram(h["telegram"], title, url)
    return ["", "### Social media",
            f"- Telegram: {'posted automatically' if tg else 'not posted (Telegram not set up yet)'}",
            f"- **[Post on X with one tap]({x_intent(h['x'], url)})** (check the text, then press Post)",
            f"- Teaser used: {h['telegram']}"]


def whatsapp_digest(stories):
    """Ready-to-paste WhatsApp Channel message with today's top stories."""
    top = sorted(stories, key=lambda h: ("Top Story" not in h.get("labels", []), -float(h.get("score") or 0)))[:5]
    if not top:
        return []
    msg = ["📰 *ICC BizNews: today's top banking & finance stories*", ""]
    for i, h in enumerate(top, 1):
        msg += [f"{i}. {h['title']}", utm(h["url"], "whatsapp"), ""]
    msg.append("Follow ICC BizNews for daily BFSI news: https://www.iccbiznews.com")
    return ["", "### WhatsApp Channel message (copy and paste into your channel)", "```", *msg, "```"]
