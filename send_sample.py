#!/usr/bin/env python3
"""Send a sample newsletter email to basilrasheed24@gmail.com using live data."""
import sys, os, json, time, requests
sys.path.insert(0, "/home/ec2-user/newsletter")

from dotenv import load_dotenv
load_dotenv("/home/ec2-user/newsletter/.env")
RESEND_API_KEY = os.environ["RESEND_API_KEY"]

from pipeline import (
    fetch_hn, fetch_rss, categorize, summarize_article, why_this_matters,
    build_email, get_friday_html, get_whats_new_html, IST, HADITHS,
)
from data.haram_keywords import is_halal_friendly, HARAM_TITLE_KEYWORDS
from db import get_db, get_subscriber_token

cat_order = ["🤖 AI & Agents", "🚀 Startups & Funding", "🌍 MENA & Asia Tech",
             "🛠️ Dev Tools & Engineering", "🔒 Security", "🏢 Big Tech",
             "☁️ Cloud & Infrastructure", "📰 General Tech"]

# Get Basil's actual token for the preferences link
_token = get_subscriber_token(1)  # basilrasheed24@gmail.com has id=1
if _token:
    PREFS_URL = f"https://halaltechdaily.xyz/preferences?token={_token}"
else:
    PREFS_URL = "https://halaltechdaily.xyz/preferences"
UNSUB_URL = "https://halaltechdaily.xyz/unsubscribe?email=basilrasheed24@gmail.com"

from datetime import datetime
from collections import defaultdict

now = datetime.now(IST)
date_str = now.strftime("%B %d, %Y")
hadith = HADITHS[0]

print("Fetching articles...")

# Replicate the fetch logic from run_pipeline
FEEDS = [
    ("https://techcrunch.com/feed/", "TechCrunch"),
    ("https://arstechnica.com/feed/", "Ars Technica"),
    ("https://lobste.rs/rss", "Lobste.rs"),
    ("https://inc42.com/feed/", "Inc42"),
    ("https://www.theverge.com/rss/index.xml", "The Verge"),
    ("https://www.wired.com/feed/rss", "Wired"),
    ("https://restofworld.org/feed/", "Rest of World"),
    ("https://muslimtechwire.com/feed/", "Muslim Tech Wire"),
    ("https://fintechnews.ae/feed/", "Fintechnews Middle East"),
]

all_articles = []
for url, src in FEEDS:
    try:
        articles = fetch_rss(url, src, limit=10)
        all_articles.extend(articles)
        print(f"  {src}: {len(articles)} articles")
    except Exception as e:
        print(f"  {src}: ERROR {e}")

# Also fetch HN
try:
    hn = fetch_hn(limit=20)
    all_articles.extend(hn)
    print(f"  HN: {len(hn)} articles")
except Exception as e:
    print(f"  HN: ERROR {e}")

# Categorize
categories = defaultdict(list)
muslim_tech_articles = []
for a in all_articles:
    cat_label, cat_key = categorize(a["title"])
    a["_cat_label"] = cat_label
    a["_cat_key"] = cat_key
    if "MENA" in cat_label or "Asia Tech" in cat_label:
        muslim_tech_articles.append(a)
    categories[cat_label].append(a)

# Select top articles per category (up to 3 each, max 20 total)
selected = []
for cat in cat_order:
    if cat in categories:
        selected.extend(categories[cat][:3])
selected = selected[:20]
print(f"Selected {len(selected)} articles")

# Build sections
sections_html = ""
article_num = 0
for cat in cat_order:
    if cat not in categories:
        continue
    cat_articles = categories[cat]
    articles_html = ""
    for a in cat_articles[:3]:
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
                            <a href="{a['url']}" class="article-title" style="color:#f0f0f0; text-decoration:none; font-size:16px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                        </td></tr>
                        <tr><td class="article-summary" style="color:#999; font-size:14px; line-height:1.6; padding-bottom:4px; font-family:Georgia,'Times New Roman',serif;">{summary}</td></tr>
{why_html}                        <tr><td class="source-label" style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</td></tr>
                    </table>
                </td></tr>"""
    if not articles_html:
        continue
    sections_html += f"""
            <tr><td style="padding:24px 0 8px 0;">
                <h2 class="category-header" style="color:#4ade80; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #4ade80; display:inline-block; padding-bottom:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{cat}</h2>
            </td></tr>{articles_html}"""

# Spotlight
spotlight_html = ""
if muslim_tech_articles:
    spotlight_items = ""
    for a in muslim_tech_articles[:4]:
        summary = summarize_article(a)
        why_matters = why_this_matters(a["title"], "🌍 MENA & Asia Tech")
        source = a.get("source", "")
        why_html = f'<p style="color:#fbbf24; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,\'Times New Roman\',serif; font-style:italic;">💡 {why_matters}</p>' if why_matters else ""
        spotlight_items += f"""
                <tr class="spotlight-item"><td style="padding:14px 0; border-bottom:1px solid #1a1a1a;">
                    <a href="{a['url']}" class="article-title" style="color:#f0f0f0; text-decoration:none; font-size:15px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                    <p class="article-summary" style="color:#888; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{summary}</p>
{why_html}                    <span class="source-label" style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</span>
                </td></tr>"""
    spotlight_html = f"""
            <tr><td class="spotlight-header" style="padding:28px 0 8px 0;">
                <h2 style="color:#fbbf24; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #fbbf24; display:inline-block; padding-bottom:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">🌙 Muslim Tech Spotlight</h2>
                <p style="color:#666; font-size:12px; margin-top:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">News from the Muslim tech ecosystem</p>
            </td></tr>
            <tbody class="spotlight-items">{spotlight_items}</tbody>"""

# Friday box (force enabled for preview)
friday_html = get_friday_html(friday_enabled=True)

# What's New
whats_new_html = get_whats_new_html()

# Build email
html = build_email(
    sections_html, spotlight_html, date_str, hadith,
    prefs_url=PREFS_URL,
    unsub_url=UNSUB_URL,
    whats_new_html=whats_new_html,
    friday_html=friday_html,
)

# Save preview
with open("/home/ec2-user/newsletter/preview.html", "w") as f:
    f.write(html)
print("Preview saved to preview.html")

# Send via Resend
subject = f"☀️ Halal Tech Daily — {date_str}"
resp = requests.post(
    "https://api.resend.com/emails",
    headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
    json={"from": "Halal Tech Daily <newsletter@halaltechdaily.xyz>", "to": ["basilrasheed24@gmail.com"], "subject": subject, "html": html},
)
print(f"Status: {resp.status_code}")
if resp.status_code == 200:
    print("✅ Sample email sent!")
else:
    print(f"❌ Failed: {resp.text}")
