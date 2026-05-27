#!/usr/bin/env python3
"""
Halal Tech Daily — Content Aggregation & Newsletter Sender
Fetches from HN, TechCrunch, Ars Technica, Lobste.rs, Inc42, The Verge, Wired,
Rest of World, Muslim Tech Wire, Fintechnews Middle East.
Filters for halal-friendly content, summarizes, formats HTML email, sends via Resend.
"""

import requests
import json
import time
import re
import os
import sqlite3
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
from email.utils import formatdate
from dotenv import load_dotenv

load_dotenv()

# --- Daily Hadith Collection ---
# General hadiths about knowledge, wisdom, and good character — fits tech audience
HADITHS = [
    {
        "text": "The seeking of knowledge is obligatory upon every Muslim.",
        "source": "Ibn Majah",
        "ref": "Sunan Ibn Majah 224",
    },
    {
        "text": "Whoever takes a path in search of knowledge, Allah will make easy for them a path to Paradise.",
        "source": "At-Tirmidhi",
        "ref": "Jami` at-Tirmidhi 2646",
    },
    {
        "text": "The best of you are those who learn and teach the Quran.",
        "source": "Al-Bukhari",
        "ref": "Sahih al-Bukhari 5027",
    },
    {
        "text": "Whoever goes out seeking knowledge is in the cause of Allah until they return.",
        "source": "At-Tirmidhi",
        "ref": "Jami` at-Tirmidhi 2646",
    },
    {
        "text": "Ask Allah for beneficial knowledge, and seek refuge from knowledge that does not benefit.",
        "source": "An-Nasa'i",
        "ref": "Sunan an-Nasa'i 5538",
    },
    {
        "text": "The world is cursed, and cursed is what is in it — except the remembrance of Allah, what isgood adjacent to Him, and the scholar and the student.",
        "source": "At-Tirmidhi",
        "ref": "Jami` at-Tirmidhi 2322",
    },
    {
        "text": "The believer is not stung from the same hole twice.",
        "source": "Al-Bukhari & Muslim",
        "ref": "Sahih al-Bukhari 6133, Sahih Muslim 2998",
    },
    {
        "text": "The strongest among you is the one who controls his anger.",
        "source": "Al-Bukhari",
        "ref": "Sahih al-Bukhari 6114",
    },
    {
        "text": "Even the smallest deed done consistently is beloved to Allah.",
        "source": "Al-Bukhari & Muslim",
        "ref": "Sahih al-Bukhari 6464, Sahih Muslim 783",
    },
    {
        "text": "Leave that which makes you doubt for that which does not make you doubt.",
        "source": "At-Tirmidhi",
        "ref": "Jami` at-Tirmidhi 2518",
    },
    {
        "text": "Verily, Allah is beautiful and loves beauty.",
        "source": "Muslim",
        "ref": "Sahih Muslim 91",
    },
    {
        "text": "Make things easy and do not make them difficult. Give glad tidings and do not repel people.",
        "source": "Al-Bukhari & Muslim",
        "ref": "Sahih al-Bukhari 69, Sahih Muslim 1734",
    },
    {
        "text": "The most beloved of deeds to Allah are those that are most consistent, even if they are small.",
        "source": "Al-Bukhari & Muslim",
        "ref": "Sahih al-Bukhari 6464, Sahih Muslim 782",
    },
    {
        "text": "Whoever relieves a believer of a hardship in this world, Allah will relieve him of a hardship on the Day of Judgment.",
        "source": "Muslim",
        "ref": "Sahih Muslim 2699",
    },
    {
        "text": "The wise person is the one who holds himself accountable and works for what comes after death.",
        "source": "At-Tirmidhi",
        "ref": "Jami` at-Tirmidhi 2459",
    },
]


def get_daily_hadith():
    """Return a hadith based on the current day of year (rotates daily)."""
    day_of_year = datetime.now(IST).timetuple().tm_yday
    idx = day_of_year % len(HADITHS)
    return HADITHS[idx]


# --- Config ---
RESEND_API_KEY = os.environ["RESEND_API_KEY"]
FROM_EMAIL = os.environ["FROM_EMAIL"]
DB_PATH = "/home/ec2-user/newsletter/subscribers.db"
IST = timezone(timedelta(hours=5, minutes=30))

# --- Halal content filter ---
HARAM_TITLE_KEYWORDS = [
    # Crypto & speculation
    "crypto", "bitcoin", "nft", "memecoin", "shitcoin", "airdrop",
    "token sale", "ico", "yield farming",
    # Gambling
    "gambling", "betting", "casino", "sportsbook", "bet365", "draftkings",
    "fanduel", "lottery", "slot machine",
    # Adult content
    "porn", "xxx", "onlyfans",
    # Movies & TV shows
    "movie review", "tv show", "netflix", "disney+", "hbo", "prime video",
    "streaming series", "season premier", "trailer", "box office",
]

def is_halal_friendly(title, summary=""):
    text = (title + " " + summary).lower()
    for kw in HARAM_TITLE_KEYWORDS:
        if kw in text:
            return False
    return True

# --- Source: Hacker News ---
def fetch_hn(limit=20):
    try:
        resp = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
        ids = resp.json()[:limit]
        stories = []
        for sid in ids:
            try:
                item = requests.get(
                    f"https://hacker-news.firebaseio.com/v0/item/{sid}.json", timeout=5
                ).json()
                if item and item.get("title") and item.get("url"):
                    if is_halal_friendly(item["title"]):
                        stories.append({
                            "title": item["title"],
                            "url": item["url"],
                            "score": item.get("score", 0),
                            "source": "Hacker News",
                        })
            except Exception:
                continue
            time.sleep(0.1)
        return stories
    except Exception as e:
        print(f"HN fetch error: {e}")
        return []

# --- Source: RSS feeds ---
def fetch_rss(url, source_name, limit=10):
    try:
        import feedparser
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; HalalTechDaily/1.0; +https://halaltechdaily.xyz)",
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        }
        resp = requests.get(url, timeout=15, headers=headers)
        feed = feedparser.parse(resp.content)
        articles = []
        for entry in feed.entries[:limit]:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            summary_raw = entry.get("summary", "") or entry.get("description", "")
            summary = re.sub(r'<[^>]+>', '', summary_raw).strip()[:200]
            if title and link and is_halal_friendly(title, summary):
                articles.append({"title": title, "url": link, "summary": summary, "source": source_name})
        return articles
    except Exception as e:
        print(f"RSS fetch error ({source_name}): {e}")
        return []

# --- Summarize ---
def summarize_article(article):
    summary = article.get("summary", "")
    if summary:
        clean = summary[:150].strip()
        return clean + "..." if len(summary) > 150 else clean
    source = article.get("source", "")
    return f"Discussion on {source}"

# --- Categorize ---
def categorize(title):
    t = title.lower()
    if any(w in t for w in ["ai", "machine learning", "llm", "gpt", "neural", "deep learning", "model", "openai", "anthropic", "gemini", "agent"]):
        return "🤖 AI & Agents"
    if any(w in t for w in ["startup", "funding", "raised", "series", "vc", "investor", "valuation", "unicorn", "acquired", "ipo"]):
        return "🚀 Startups & Funding"
    if any(w in t for w in ["india", "indian", "bengaluru", "mumbai", "delhi", "desi", "uae", "dubai", "gcc", "saudi", "malaysia", "indonesia"]):
        return "🌍 MENA & Asia Tech"
    if any(w in t for w in ["python", "javascript", "rust", "go ", "golang", "react", "angular", "docker", "kubernetes", "api", "framework", "library", "open source", "github", "database", "sql"]):
        return "🛠️ Dev Tools & Engineering"
    if any(w in t for w in ["security", "hack", "breach", "vulnerability", "exploit", "ransomware", "cyber", "encryption"]):
        return "🔒 Security"
    if any(w in t for w in ["apple", "google", "microsoft", "meta", "amazon", "tesla", "nvidia", "samsung"]):
        return "🏢 Big Tech"
    if any(w in t for w in ["cloud", "aws", "azure", "gcp", "serverless", "infra", "devops"]):
        return "☁️ Cloud & Infrastructure"
    return "📰 General Tech"

# --- Build HTML email ---
def build_email(articles, date_str):
    # Group by category; separate Muslim tech articles for spotlight section
    hadith = get_daily_hadith()
    categories = defaultdict(list)
    muslim_tech_articles = []
    for article in articles:
        src = article.get("source", "")
        if src in ("Muslim Tech Wire", "Fintechnews ME"):
            muslim_tech_articles.append(article)
        categories[categorize(article["title"])].append(article)

    sections_html = ""
    article_num = 0
    for cat, cat_articles in categories.items():
        articles_html = ""
        for a in cat_articles[:5]:
            article_num += 1
            summary = summarize_article(a)
            source = a.get("source", "")
            articles_html += f"""
            <tr>
                <td style="padding: 16px 0; border-bottom: 1px solid #1a1a1a;">
                    <table width="100%" cellpadding="0" cellspacing="0">
                        <tr><td style="padding-bottom: 6px;">
                            <span style="color: #4ade80; font-size: 12px; font-weight: 600; font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">{article_num}.</span>
                            <a href="{a['url']}" style="color: #f0f0f0; text-decoration: none; font-size: 16px; font-weight: 600; line-height: 1.5; font-family: Georgia, 'Times New Roman', serif;">{a['title']}</a>
                        </td></tr>
                        <tr><td style="color: #999; font-size: 14px; line-height: 1.6; padding-bottom: 8px; font-family: Georgia, 'Times New Roman', serif;">{summary}</td></tr>
                        <tr><td style="color: #555; font-size: 11px; font-weight: 500; text-transform: uppercase; letter-spacing: 0.5px; font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">{source}</td></tr>
                    </table>
                </td>
            </tr>"""
        sections_html += f"""
        <tr><td style="padding: 24px 0 8px 0;">
            <h2 style="color: #4ade80; font-size: 14px; font-weight: 700; margin: 0; text-transform: uppercase; letter-spacing: 1px; border-bottom: 2px solid #4ade80; display: inline-block; padding-bottom: 4px; font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">{cat}</h2>
        </td></tr>{articles_html}"""

    # Muslim Tech Spotlight
    spotlight_html = ""
    if muslim_tech_articles:
        spotlight_items = ""
        for a in muslim_tech_articles[:4]:
            summary = summarize_article(a)
            source = a.get("source", "")
            spotlight_items += f"""
            <tr><td style="padding: 14px 0; border-bottom: 1px solid #1a1a1a;">
                <a href="{a['url']}" style="color: #f0f0f0; text-decoration: none; font-size: 15px; font-weight: 600; line-height: 1.5; font-family: Georgia, 'Times New Roman', serif;">{a['title']}</a>
                <p style="color: #888; font-size: 13px; margin-top: 4px; line-height: 1.5; font-family: Georgia, 'Times New Roman', serif;">{summary}</p>
                <span style="color: #555; font-size: 11px; font-weight: 500; text-transform: uppercase; letter-spacing: 0.5px; font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">{source}</span>
            </td></tr>"""
        spotlight_html = f"""
        <tr><td style="padding: 28px 0 8px 0;">
            <h2 style="color: #fbbf24; font-size: 14px; font-weight: 700; margin: 0; text-transform: uppercase; letter-spacing: 1px; border-bottom: 2px solid #fbbf24; display: inline-block; padding-bottom: 4px; font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">🌙 Muslim Tech Spotlight</h2>
            <p style="color: #666; font-size: 12px; margin-top: 4px; font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">News from the Muslim tech ecosystem</p>
        </td></tr>{spotlight_items}"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Content-Type" content="text/html; charset=UTF-8">
</head>
<body style="margin:0; padding:0; background:#0d0d0d; font-family:Georgia,'Times New Roman',serif; -webkit-font-smoothing:antialiased; color:#e0e0e0;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#0d0d0d;">
    <tr><td align="center" style="padding:24px 12px;">
    <table width="600" cellpadding="0" cellspacing="0" style="background:#111; border-radius:10px; overflow:hidden;">

        <!-- Header -->
        <tr><td style="padding:36px 40px 14px; text-align:center; background:#0f0f0f; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
            <h1 style="color:#4ade80; font-size:28px; font-weight:700; margin:0; letter-spacing:-0.5px;">☀️ Halal Tech Daily</h1>
            <p style="color:#666; font-size:13px; margin-top:8px;">{date_str} &middot; No crypto, no gambling, no noise</p>
        </td></tr>

        <!-- Divider -->
        <tr><td style="padding:0 40px;"><div style="height:1px; background:linear-gradient(to right, transparent, #333, transparent);"></div></td></tr>

        <!-- Articles -->
        <tr><td style="padding:8px 40px 20px;">
            <table width="100%" cellpadding="0" cellspacing="0">{sections_html}</table>
        </td></tr>

        <!-- Muslim Tech Spotlight -->
        <tr><td style="padding:0 40px 20px;">
            <table width="100%" cellpadding="0" cellspacing="0">{spotlight_html}</table>
        </td></tr>

        <!-- Hadith -->
        <tr><td style="padding:0 40px 20px;">
            <div style="background:#0f1f0f; border-left:3px solid #4ade80; padding:16px 20px; border-radius:6px;">
                <p style="color:#888; font-size:12px; margin:0; line-height:1.7;">
                    🌙 <em>"{hadith['text']}"</em> &mdash; {hadith['source']} ({hadith['ref']})<br><br>
                    Curated through an ethical lens. No gambling, no crypto shilling, no clickbait. Building the ummah&rsquo;s future, one newsletter at a time.
                </p>
            </div>
        </td></tr>

        <!-- Footer -->
        <tr><td style="padding:20px 40px; text-align:center; border-top:1px solid #1a1a1a; background:#0f0f0f; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
            <p style="color:#555; font-size:12px; line-height:1.8; margin:0;">
                You subscribed at <a href="https://halaltechdaily.xyz" style="color:#4ade80; text-decoration:none;">halaltechdaily.xyz</a><br>
                <a href="https://halaltechdaily.xyz/unsubscribe" style="color:#666; text-decoration:none;">Unsubscribe</a> &middot;
                <a href="https://halaltechdaily.xyz" style="color:#666; text-decoration:none;">Visit Site</a>
            </p>
        </td></tr>

    </table>
    </td></tr>
</table>
</body>
</html>"""

# --- Send via Resend ---
def send_email(to, subject, html):
    import re as _re
    plain_text = _re.sub(r'<[^>]+>', '', html)
    plain_text = _re.sub(r'\n{3,}', '\n\n', plain_text).strip()

    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
        json={
            "from": f"Halal Tech Daily <{FROM_EMAIL}>",
            "to": [to],
            "subject": subject,
            "html": html,
            "text": plain_text,
            "headers": {
                "List-Unsubscribe": "<https://halaltechdaily.xyz/unsubscribe>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                "Precedence": "bulk",
                "X-Entity-Ref-ID": f"htd-{datetime.now(IST).strftime('%Y%m%d')}",
            },
        },
    )
    if resp.ok:
        print(f"  ✓ Sent to {to}")
    else:
        print(f"  ✗ Failed to {to}: {resp.status_code} {resp.text}")
    return resp.ok

# --- Get subscribers ---
def get_subscribers():
    if not os.path.exists(DB_PATH):
        return []
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT email FROM subscribers WHERE confirmed = 1").fetchall()
    conn.close()
    return [r["email"] for r in rows]

# --- Main pipeline ---
def run_pipeline():
    now = datetime.now(IST)
    date_str = now.strftime("%A, %B %d, %Y")
    print(f"\n{'='*60}\nHalal Tech Daily — {date_str}\n{'='*60}")

    all_articles = []
    sources = [
        ("Hacker News", lambda: fetch_hn(limit=20)),
        ("TechCrunch", lambda: fetch_rss("https://techcrunch.com/feed/", "TechCrunch", 8)),
        ("Ars Technica", lambda: fetch_rss("https://feeds.arstechnica.com/arstechnica/index", "Ars Technica", 8)),
        ("Lobste.rs", lambda: fetch_rss("https://lobste.rs/rss", "Lobste.rs", 8)),
        ("Inc42", lambda: fetch_rss("https://inc42.com/feed/", "Inc42", 6)),
        ("The Verge", lambda: fetch_rss("https://www.theverge.com/rss/index.xml", "The Verge", 6)),
        ("Wired", lambda: fetch_rss("https://www.wired.com/feed/rss", "Wired", 6)),
        ("Rest of World", lambda: fetch_rss("https://restofworld.org/feed/", "Rest of World", 4)),
        ("Muslim Tech Wire", lambda: fetch_rss("https://www.muslimtechwire.com/rss.xml", "Muslim Tech Wire", 4)),
        ("Fintechnews ME", lambda: fetch_rss("https://fintechnews.ae/feed/", "Fintechnews ME", 4)),
    ]

    for name, fetcher in sources:
        print(f"  → {name}...")
        articles = fetcher()
        all_articles.extend(articles)
        print(f"    Got {len(articles)} articles")

    # Deduplicate
    seen = set()
    unique = []
    for a in all_articles:
        url = a["url"].rstrip("/")
        if url not in seen:
            seen.add(url)
            unique.append(a)

    # Round-robin across sources
    source_queues = defaultdict(deque)
    for a in unique:
        source_queues[a.get("source", "Unknown")].append(a)

    ordered = []
    src_names = [s[0] for s in sources]
    while len(ordered) < 20:
        added = False
        for src in src_names:
            if source_queues[src] and len(ordered) < 20:
                ordered.append(source_queues[src].popleft())
                added = True
        if not added:
            break

    top_articles = ordered[:20]
    print(f"\n📊 Selected {len(top_articles)} articles from {len(unique)} unique")

    if not top_articles:
        print("No articles found. Skipping.")
        return

    print("\n✉️  Building email...")
    html = build_email(top_articles, date_str)
    subject = f"☀️ Halal Tech Daily — {date_str}"

    subscribers = get_subscribers()
    print(f"\n📬 Sending to {len(subscribers)} subscriber(s)...")

    if not subscribers:
        preview_path = "/home/ec2-user/newsletter/preview.html"
        with open(preview_path, "w") as f:
            f.write(html)
        print(f"No subscribers. Preview saved to {preview_path}")
        return

    sent = 0
    for email in subscribers:
        if send_email(email, subject, html):
            sent += 1
        time.sleep(0.3)

    print(f"\n✅ Done! Sent to {sent}/{len(subscribers)} subscribers.")


if __name__ == "__main__":
    run_pipeline()
