#!/usr/bin/env python3
"""
Halal Tech Daily — Content Aggregation & Newsletter Sender
Fetches from HN, TechCrunch, Ars Technica, Lobste.rs, Inc42, The Verge, Wired,
Rest of World, Muslim Tech Wire, Fintechnews Middle East.
Filters for halal-friendly content, summarizes, formats HTML email, sends via Resend.
"""

import requests
import time
import re
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta

from config import RESEND_API_KEY, FROM_EMAIL
from db import get_confirmed_subscribers
from data.hadiths import HADITHS
from data.haram_keywords import is_halal_friendly

IST = timezone(timedelta(hours=5, minutes=30))


def get_daily_hadith():
    day_of_year = datetime.now(IST).timetuple().tm_yday
    return HADITHS[day_of_year % len(HADITHS)]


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


def summarize_article(article):
    summary = article.get("summary", "")
    if summary:
        clean = summary[:150].strip()
        return clean + "..." if len(summary) > 150 else clean
    return f"Discussion on {article.get('source', '')}"


def why_this_matters(title, category):
    """Generate a one-liner explaining why this article matters to the Halal Tech Daily audience.
    Returns None if the article is not specifically relevant — caller should skip the blurb."""
    t = title.lower()

    if "🤖" in category:
        if any(w in t for w in ["openai", "anthropic", "google", "gemini", "microsoft"]):
            return "The big AI players are reshaping how we build — here's what it means for developers."
        if "agent" in t:
            return "AI agents are the next frontier in automation — every builder should be paying attention."
        if any(w in t for w in ["llm", "gpt", "model", "language model"]):
            return "New model capabilities = new possibilities for your projects and products."
        if "open source" in t or "open-source" in t:
            return "Open source AI is leveling the playing field — this matters for everyone building."
        return None

    if "🚀" in category:
        if any(w in t for w in ["muslim", "islamic", "halal", "ummah", "mosque"]):
            return "Muslim founders making moves — this is our story too."
        if any(w in t for w in ["india", "indian", "desi", "bengaluru", "mumbai"]):
            return "The Indian tech ecosystem is booming — opportunities for all of us."
        if any(w in t for w in ["uae", "dubai", "gcc", "saudi", "qatar", "kuwait", "mena"]):
            return "MENA tech is on the rise — these are opportunities for Muslim builders everywhere."
        if any(w in t for w in ["funding", "raised", "series", "valuation", "unicorn", "ipo"]):
            return "More funding flowing into the ecosystem means more opportunities for builders."
        if "acquired" in t or "acquisition" in t:
            return "M&A activity signals where the industry is heading — worth knowing."
        return None

    if "🌍" in category:
        # Only show the blurb if the title actually relates to Muslim/MENA regions
        if any(w in t for w in ["muslim", "islamic", "halal", "ummah", "mena", "gcc", "uae", "dubai",
                                  "saudi", "qatar", "kuwait", "egypt", "pakistan", "indonesia",
                                  "malaysia", "bangladesh", "turkey", "iran", "nigeria"]):
            return "Tech growth in Muslim-majority regions creates opportunities for the entire ummah."
        if any(w in t for w in ["india", "indian", "bengaluru", "mumbai", "delhi", "desi"]):
            return "Indian tech is booming — opportunities that ripple across the Muslim world too."
        return None

    if "🛠️" in category:
        if "open source" in t or "github" in t or "open-source" in t:
            return "Open source is how we build together — this affects your toolkit."
        if any(w in t for w in ["python", "javascript", "rust", "go ", "golang", "typescript"]):
            return "Language and framework updates that could change how you write code."
        if any(w in t for w in ["docker", "kubernetes", "deploy", "devops", "ci/cd"]):
            return "DevOps updates that make shipping faster and more reliable."
        if "api" in t:
            return "API changes that could affect how your services integrate."
        return None

    if "🔒" in category:
        if "breach" in t or "hack" in t or "leak" in t:
            return "A security incident that's a reminder to protect your work and users."
        if "vulnerability" in t or "exploit" in t or "cve" in t:
            return "Check your stacks — this vulnerability could affect your projects."
        return None

    if "🏢" in category:
        if any(w in t for w in ["apple", "google", "microsoft", "meta", "amazon", "nvidia"]):
            return "Big tech moves that shape the ecosystem we all build and depend on."
        return None

    if "☁️" in category:
        return None

    if "📰" in category:
        return None

    return None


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


def build_email(sections_html, spotlight_html, date_str, hadith):
    with open("/home/ec2-user/newsletter/email_templates/newsletter.html") as f:
        template = f.read()
    return template.format(
        date_str=date_str,
        sections_html=sections_html,
        spotlight_html=spotlight_html,
        hadith_text=hadith["text"],
        hadith_source=hadith["source"],
        hadith_ref=hadith["ref"],
    )


def send_resend_email(to, subject, html):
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

    seen = set()
    unique = []
    for a in all_articles:
        url = a["url"].rstrip("/")
        if url not in seen:
            seen.add(url)
            unique.append(a)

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

    # Build email sections
    hadith = get_daily_hadith()
    categories = defaultdict(list)
    muslim_tech_articles = []
    for article in top_articles:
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
            why_matters = why_this_matters(a["title"], cat)
            source = a.get("source", "")
            why_html = f'<tr><td style="color:#4ade80; font-size:13px; line-height:1.5; padding-bottom:8px; font-family:Georgia,\'Times New Roman\',serif; font-style:italic;">💡 {why_matters}</td></tr>' if why_matters else ""
            articles_html += f"""
            <tr><td style="padding:16px 0; border-bottom:1px solid #1a1a1a;">
                <table width="100%" cellpadding="0" cellspacing="0">
                    <tr><td style="padding-bottom:6px;">
                        <span style="color:#4ade80; font-size:12px; font-weight:600; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{article_num}.</span>
                        <a href="{a['url']}" style="color:#f0f0f0; text-decoration:none; font-size:16px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                    </td></tr>
                    <tr><td style="color:#999; font-size:14px; line-height:1.6; padding-bottom:4px; font-family:Georgia,'Times New Roman',serif;">{summary}</td></tr>
{why_html}                    <tr><td style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</td></tr>
                </table>
            </td></tr>"""
        sections_html += f"""
        <tr><td style="padding:24px 0 8px 0;">
            <h2 style="color:#4ade80; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #4ade80; display:inline-block; padding-bottom:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{cat}</h2>
        </td></tr>{articles_html}"""

    spotlight_html = ""
    if muslim_tech_articles:
        spotlight_items = ""
        for a in muslim_tech_articles[:4]:
            summary = summarize_article(a)
            why_matters = why_this_matters(a["title"], "🌍 MENA & Asia Tech")
            source = a.get("source", "")
            why_html = f'<p style="color:#fbbf24; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,\'Times New Roman\',serif; font-style:italic;">💡 {why_matters}</p>' if why_matters else ""
            spotlight_items += f"""
            <tr><td style="padding:14px 0; border-bottom:1px solid #1a1a1a;">
                <a href="{a['url']}" style="color:#f0f0f0; text-decoration:none; font-size:15px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                <p style="color:#888; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{summary}</p>
{why_html}                <span style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</span>
            </td></tr>"""
        spotlight_html = f"""
        <tr><td style="padding:28px 0 8px 0;">
            <h2 style="color:#fbbf24; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #fbbf24; display:inline-block; padding-bottom:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">🌙 Muslim Tech Spotlight</h2>
            <p style="color:#666; font-size:12px; margin-top:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">News from the Muslim tech ecosystem</p>
        </td></tr>{spotlight_items}"""

    print("\n✉️  Building email...")
    html = build_email(sections_html, spotlight_html, date_str, hadith)

    subscribers = get_confirmed_subscribers()
    print(f"\n📬 Sending to {len(subscribers)} subscriber(s)...")

    if not subscribers:
        with open("/home/ec2-user/newsletter/preview.html", "w") as f:
            f.write(html)
        print("No subscribers. Preview saved.")
        return

    sent = 0
    subject = f"☀️ Halal Tech Daily — {date_str}"
    for email in subscribers:
        if send_resend_email(email, subject, html):
            sent += 1
        time.sleep(0.3)

    print(f"\n✅ Done! Sent to {sent}/{len(subscribers)} subscribers.")


if __name__ == "__main__":
    run_pipeline()
