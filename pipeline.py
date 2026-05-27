#!/usr/bin/env python3
"""
Halal Tech Daily — Content Aggregation & Newsletter Sender
Fetches from HN, TechCrunch, Ars Technica, Lobste.rs, Entrackr, Inc42
Filters for halal-friendly content, summarizes, formats HTML email, sends via Resend.
"""

import requests
import json
import time
import re
import os
import sqlite3
from datetime import datetime, timezone, timedelta
from email.utils import formatdate

# --- Config ---
RESEND_API_KEY = "re_51hMG1dn_BCzEWEr9SKLNQNVF7HbfroqB"
FROM_EMAIL = "newsletter@halaltechdaily.xyz"
DB_PATH = "/home/ec2-user/newsletter/subscribers.db"
IST = timezone(timedelta(hours=5, minutes=30))

# --- Halal content filter — exclude these topics ---
HARAM_KEYWORDS = [
    # Gambling & betting
    "gambling", "betting", "casino", "poker", "sportsbook", "wager", "bet365",
    "draftkings", "fanduel", "gamble", "lottery", "slot machine",
    # Crypto shilling / speculation
    "crypto", "cryptocurrency", "bitcoin", "ethereum", "altcoin", "defi",
    "nft", "token sale", "ico", "airdrop", "memecoin", "shitcoin",
    "crypto exchange", "binance", "coinbase", "crypto trading",
    # Adult content
    "porn", "xxx", "adult content", "nsfw", "onlyfans",
    # Alcohol
    "alcohol", "beer", "wine", "liquor", "brewery", "distillery",
    # Interest-based finance (riba)
    "high-yield savings", "yield farming", "lending protocol",
    "interest rate", "bonds", "fixed income",
    # Weapons
    "firearms", "guns", "ammunition", "weapon",
]

HARAM_TITLE_KEYWORDS = [
    "crypto", "bitcoin", "nft", "gambling", "betting", "casino",
    "porn", "xxx", "onlyfans", "memecoin", "shitcoin", "airdrop",
    "token sale", "ico", "yield farming",
]

def is_halal_friendly(title, summary=""):
    """Check if article is halal-friendly."""
    text = (title + " " + summary).lower()
    for keyword in HARAM_TITLE_KEYWORDS:
        if keyword in text:
            return False
    return True

# --- Source: Hacker News ---
def fetch_hn(limit=15):
    """Fetch top stories from Hacker News."""
    try:
        resp = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
        ids = resp.json()[:limit]
        stories = []
        for story_id in ids:
            try:
                item = requests.get(
                    f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json",
                    timeout=5
                ).json()
                if item and item.get("title") and item.get("url"):
                    title = item["title"]
                    if is_halal_friendly(title):
                        stories.append({
                            "title": title,
                            "url": item["url"],
                            "score": item.get("score", 0),
                            "source": "Hacker News",
                            "comments_url": f"https://news.ycombinator.com/item?id={story_id}"
                        })
            except Exception:
                continue
            time.sleep(0.1)  # Rate limit
        return stories
    except Exception as e:
        print(f"HN fetch error: {e}")
        return []

# --- Source: RSS feeds ---
def fetch_rss(url, source_name, limit=10):
    """Fetch articles from an RSS feed using feedparser (robust parsing)."""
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
                articles.append({
                    "title": title,
                    "url": link,
                    "summary": summary,
                    "source": source_name
                })
        return articles
    except Exception as e:
        print(f"RSS fetch error ({source_name}): {e}")
        return []

# --- Summarize articles ---
def summarize_article(article):
    """Generate a 1-2 line summary for an article."""
    title = article["title"]
    source = article.get("source", "")
    summary = article.get("summary", "")

    if summary:
        # Clean up existing summary
        clean = summary[:150].strip()
        if len(summary) > 150:
            clean += "..."
        return clean

    # For HN stories without summaries, use title-based context
    return f"Discussion on {source}"

# --- Categorize ---
def categorize(title):
    """Categorize an article."""
    t = title.lower()
    if any(w in t for w in ["ai", "machine learning", "llm", "gpt", "neural", "deep learning", "model", "openai", "anthropic", "gemini"]):
        return "🤖 AI & ML"
    if any(w in t for w in ["startup", "funding", "raised", "series", "vc", "investor", "valuation", "unicorn"]):
        return "🚀 Startups"
    if any(w in t for w in ["india", "indian", "bengaluru", "mumbai", "delhi", "desi"]):
        return "🇮🇳 India Tech"
    if any(w in t for w in ["python", "javascript", "rust", "go ", "golang", "react", "angular", "docker", "kubernetes", "api", "framework", "library", "open source", "github"]):
        return "🛠️ Dev Tools"
    if any(w in t for w in ["security", "hack", "breach", "vulnerability", "exploit", "ransomware", "cyber"]):
        return "🔒 Security"
    if any(w in t for w in ["apple", "google", "microsoft", "meta", "amazon", "tesla", "nvidia", "samsung"]):
        return "🏢 Big Tech"
    return "📰 General"

# --- Build HTML email ---
def build_email(articles, date_str):
    """Build the HTML newsletter email."""
    # Group by category
    categories = {}
    for article in articles:
        cat = categorize(article["title"])
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(article)

    # Build HTML
    sections_html = ""
    for cat, cat_articles in categories.items():
        articles_html = ""
        for a in cat_articles[:5]:  # Max 5 per category
            summary = summarize_article(a)
            articles_html += f"""
            <tr>
                <td style="padding: 12px 0; border-bottom: 1px solid #222;">
                    <a href="{a['url']}" style="color: #4ade80; text-decoration: none; font-size: 15px; font-weight: 600;">{a['title']}</a>
                    <p style="color: #888; font-size: 13px; margin-top: 4px;">{summary}</p>
                    <span style="color: #555; font-size: 11px;">{a.get('source', '')}</span>
                </td>
            </tr>"""

        sections_html += f"""
        <tr><td style="padding: 20px 0 10px 0;">
            <h2 style="color: #fff; font-size: 18px; margin: 0;">{cat}</h2>
        </td></tr>
        {articles_html}"""

    html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="UTF-8"><meta name="viewport" content="width=device-width"></head>
    <body style="margin: 0; padding: 0; background: #0a0a0a; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
    <table width="100%" cellpadding="0" cellspacing="0" style="max-width: 600px; margin: 0 auto; background: #141414;">
        <!-- Header -->
        <tr><td style="padding: 30px 30px 10px; text-align: center;">
            <h1 style="color: #4ade80; font-size: 24px; margin: 0;">☀️ Halal Tech Daily</h1>
            <p style="color: #666; font-size: 13px; margin-top: 4px;">{date_str} · No crypto, no gambling, no noise</p>
        </td></tr>

        <!-- Articles -->
        <tr><td style="padding: 10px 30px;">
            <table width="100%" cellpadding="0" cellspacing="0">
                {sections_html}
            </table>
        </td></tr>

        <!-- Footer -->
        <tr><td style="padding: 30px; text-align: center; border-top: 1px solid #222; margin-top: 20px;">
            <p style="color: #555; font-size: 12px;">
                You're receiving this because you subscribed at <a href="https://halaltechdaily.xyz" style="color: #4ade80;">halaltechdaily.xyz</a><br>
                <a href="https://halaltechdaily.xyz/unsubscribe" style="color: #666;">Unsubscribe</a>
            </p>
        </td></tr>
    </table>
    </body>
    </html>"""
    return html

# --- Send via Resend ---
def send_email(to, subject, html):
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
        json={"from": f"Halal Tech Daily <{FROM_EMAIL}>", "to": [to], "subject": subject, "html": html}
    )
    if resp.ok:
        print(f"  ✓ Sent to {to}")
    else:
        print(f"  ✗ Failed to send to {to}: {resp.status_code} {resp.text}")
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
    print(f"\n{'='*60}")
    print(f"Halal Tech Daily — {date_str}")
    print(f"{'='*60}")

    # 1. Fetch from all sources
    print("\n📡 Fetching articles...")

    all_articles = []

    print("  → Hacker News...")
    hn_articles = fetch_hn(limit=20)
    all_articles.extend(hn_articles)
    print(f"    Got {len(hn_articles)} articles")

    print("  → TechCrunch...")
    tc_articles = fetch_rss("https://techcrunch.com/feed/", "TechCrunch", limit=10)
    all_articles.extend(tc_articles)
    print(f"    Got {len(tc_articles)} articles")

    print("  → Ars Technica...")
    ars_articles = fetch_rss("https://feeds.arstechnica.com/arstechnica/index", "Ars Technica", limit=10)
    all_articles.extend(ars_articles)
    print(f"    Got {len(ars_articles)} articles")

    print("  → Lobste.rs...")
    lob_articles = fetch_rss("https://lobste.rs/rss", "Lobste.rs", limit=10)
    all_articles.extend(lob_articles)
    print(f"    Got {len(lob_articles)} articles")

    print("  → Entrackr...")
    ent_articles = fetch_rss("https://entrackr.com/feed/", "Entrackr", limit=8)
    all_articles.extend(ent_articles)
    print(f"    Got {len(ent_articles)} articles")

    print("  → Inc42...")
    inc_articles = fetch_rss("https://inc42.com/feed/", "Inc42", limit=8)
    all_articles.extend(inc_articles)
    print(f"    Got {len(inc_articles)} articles")

    # 2. Deduplicate by URL
    seen_urls = set()
    unique_articles = []
    for a in all_articles:
        url = a["url"].rstrip("/")
        if url not in seen_urls:
            seen_urls.add(url)
            unique_articles.append(a)

    # 3. Sort by score (HN) or keep order
    unique_articles.sort(key=lambda x: x.get("score", 0), reverse=True)

    # 4. Take top 20
    top_articles = unique_articles[:20]

    print(f"\n📊 Total unique halal-friendly articles: {len(top_articles)}")

    if not top_articles:
        print("No articles found. Skipping send.")
        return

    # 5. Build email
    print("\n✉️  Building email...")
    html = build_email(top_articles, date_str)
    subject = f"☀️ Halal Tech Daily — {date_str}"

    # 6. Send to subscribers
    subscribers = get_subscribers()
    print(f"\n📬 Sending to {len(subscribers)} subscriber(s)...")

    if not subscribers:
        print("No subscribers yet. Email built but not sent.")
        # Save the HTML for preview
        preview_path = "/home/ec2-user/newsletter/preview.html"
        with open(preview_path, "w") as f:
            f.write(html)
        print(f"Preview saved to {preview_path}")
        return

    sent = 0
    for email in subscribers:
        if send_email(email, subject, html):
            sent += 1
        time.sleep(0.3)  # Rate limit

    print(f"\n✅ Done! Sent to {sent}/{len(subscribers)} subscribers.")

if __name__ == "__main__":
    run_pipeline()
