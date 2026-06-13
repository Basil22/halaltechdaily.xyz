#!/usr/bin/env python3
"""Send a corrected Friday preview with live data."""
import sys, requests, os, re, random
sys.path.insert(0, '/home/ec2-user/newsletter')
os.chdir('/home/ec2-user/newsletter')

from pipeline import (
    build_email, get_friday_html, get_whats_new_html,
    fetch_hn, fetch_rss, categorize, summarize_article, why_this_matters, get_daily_hadith,
)
from data.friday import FRIDAY_HADITH, FRIDAY_QURAN, SUNNAH_ACTIONS, FRIDAY_BLESSINGS
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
load_dotenv()

RESEND_API_KEY = os.environ['RESEND_API_KEY']
FROM_EMAIL = os.environ['FROM_EMAIL']
IST = timezone(timedelta(hours=5, minutes=30))

# Fetch real articles
all_articles = []
sources = [
    ('Hacker News', lambda: fetch_hn(limit=20)),
    ('TechCrunch', lambda: fetch_rss('https://techcrunch.com/feed/', 'TechCrunch', 8)),
    ('Ars Technica', lambda: fetch_rss('https://feeds.arstechnica.com/arstechnica/index', 'Ars Technica', 8)),
    ('Lobste.rs', lambda: fetch_rss('https://lobste.rs/rss', 'Lobste.rs', 8)),
    ('Inc42', lambda: fetch_rss('https://inc42.com/feed/', 'Inc42', 6)),
    ('The Verge', lambda: fetch_rss('https://www.theverge.com/rss/index.xml', 'The Verge', 6)),
    ('Wired', lambda: fetch_rss('https://www.wired.com/feed/rss', 'Wired', 6)),
    ('Rest of World', lambda: fetch_rss('https://restofworld.org/feed/', 'Rest of World', 4)),
    ('Muslim Tech Wire', lambda: fetch_rss('https://www.muslimtechwire.com/rss.xml', 'Muslim Tech Wire', 4)),
    ('Fintechnews ME', lambda: fetch_rss('https://fintechnews.ae/feed/', 'Fintechnews ME', 4)),
]

for name, fetcher in sources:
    print(f'Fetching {name}...')
    articles = fetcher()
    all_articles.extend(articles)
    print(f'  Got {len(articles)}')

# Deduplicate
seen = set()
unique = []
for a in all_articles:
    url = a['url'].rstrip('/')
    if url not in seen:
        seen.add(url)
        unique.append(a)

# Round-robin ordering
source_queues = defaultdict(deque)
for a in unique:
    source_queues[a.get('source', 'Unknown')].append(a)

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
print(f'\nSelected {len(top_articles)} from {len(unique)} unique')

# Categorize
categories = defaultdict(list)
muslim_tech_articles = []
for article in top_articles:
    src = article.get('source', '')
    if src in ('Muslim Tech Wire', 'Fintechnews ME'):
        muslim_tech_articles.append(article)
    cat_label, cat_key = categorize(article['title'])
    article['_cat_label'] = cat_label
    article['_cat_key'] = cat_key
    categories[cat_label].append(article)

cat_order = ['🤖 AI & Agents', '🚀 Startups & Funding', '🌍 MENA & Asia Tech',
             '🛠️ Dev Tools & Engineering', '🔒 Security', '🏢 Big Tech',
             '☁️ Cloud & Infrastructure', '📰 General Tech']

# Build sections HTML
sections_html = ''
article_num = 0
for cat in cat_order:
    if cat not in categories:
        continue
    cat_articles = categories[cat]
    articles_html = ''
    for a in cat_articles[:3]:
        article_num += 1
        summary = summarize_article(a)
        why_matters = why_this_matters(a['title'], cat)
        source = a.get('source', '')
        why_html = ''
        if why_matters:
            why_html = f'<tr><td style="color:#4ade80;font-size:13px;line-height:1.5;padding-bottom:8px;font-family:Georgia,sans-serif;font-style:italic;">{why_matters}</td></tr>'
        articles_html += f'''
            <tr><td style="padding:16px 0;border-bottom:1px solid #1a1a1a;">
                <table width="100%" cellpadding="0" cellspacing="0">
                    <tr><td style="padding-bottom:6px;">
                        <span style="color:#4ade80;font-size:12px;font-weight:600;font-family:Inter,sans-serif;">{article_num}.</span>
                        <a href="{a["url"]}" style="color:#f0f0f0;text-decoration:none;font-size:16px;font-weight:600;line-height:1.5;font-family:Georgia,sans-serif;">{a["title"]}</a>
                    </td></tr>
                    <tr><td style="color:#999;font-size:14px;line-height:1.6;padding-bottom:4px;font-family:Georgia,sans-serif;">{summary}</td></tr>
{why_html}                    <tr><td style="color:#555;font-size:11px;font-weight:500;text-transform:uppercase;letter-spacing:0.5px;font-family:Inter,sans-serif;">{source}</td></tr>
                </table>
            </td></tr>'''
    if not articles_html:
        continue
    sections_html += f'''
        <tr><td style="padding:24px 0 8px 0;">
            <h2 style="color:#4ade80;font-size:14px;font-weight:700;margin:0;text-transform:uppercase;letter-spacing:1px;border-bottom:2px solid #4ade80;display:inline-block;padding-bottom:4px;font-family:Inter,sans-serif;">{cat}</h2>
        </td></tr>{articles_html}'''

# Muslim Tech Spotlight
spotlight_html = ''
if muslim_tech_articles:
    spotlight_items = ''
    for a in muslim_tech_articles[:4]:
        summary = summarize_article(a)
        source = a.get('source', '')
        spotlight_items += f'''
            <tr><td style="padding:14px 0;border-bottom:1px solid #1a1a1a;">
                <a href="{a["url"]}" style="color:#f0f0f0;text-decoration:none;font-size:15px;font-weight:600;line-height:1.5;font-family:Georgia,sans-serif;">{a["title"]}</a>
                <p style="color:#888;font-size:13px;margin-top:4px;line-height:1.5;font-family:Georgia,sans-serif;">{summary}</p>
                <span style="color:#555;font-size:11px;font-weight:500;text-transform:uppercase;letter-spacing:0.5px;font-family:Inter,sans-serif;">{source}</span>
            </td></tr>'''
    spotlight_html = f'''
        <tr><td style="padding:28px 0 8px 0;">
            <h2 style="color:#fbbf24;font-size:14px;font-weight:700;margin:0;text-transform:uppercase;letter-spacing:1px;border-bottom:2px solid #fbbf24;display:inline-block;padding-bottom:4px;font-family:Inter,sans-serif;">Muslim Tech Spotlight</h2>
            <p style="color:#666;font-size:12px;margin-top:4px;font-family:Inter,sans-serif;">News from the Muslim tech ecosystem</p>
        </td></tr>
        <tbody>{spotlight_items}</tbody>'''

# Hadith
hadith = get_daily_hadith()

# Friday HTML (force-enabled for preview)
friday_html = get_friday_html(friday_enabled=True)

# What's New (with prefs link for Basil)
prefs_url = "https://halaltechdaily.xyz/preferences?email=basilrasheed24@gmail.com"
whats_new_html = get_whats_new_html(prefs_url=prefs_url)

# Build email
html = build_email(sections_html, spotlight_html, 'Friday, June 13, 2026', hadith, friday_html=friday_html, whats_new_html=whats_new_html, preview_mode=True)

# Save preview
with open('/home/ec2-user/newsletter/friday_live_preview.html', 'w', encoding='utf-8') as f:
    f.write(html)
print('Preview saved')

# Send via Resend
plain = re.sub(r'<[^>]+>', '', html)
plain = re.sub(r'\n{3,}', '\n\n', plain).strip()

resp = requests.post('https://api.resend.com/emails',
    headers={'Authorization': f'Bearer {RESEND_API_KEY}', 'Content-Type': 'application/json'},
    json={
        'from': f'Halal Tech Daily <{FROM_EMAIL}>',
        'to': ['basilrasheed24@gmail.com'],
        'subject': 'Jumu\'ah Mubarak — Live Data Preview (Friday June 13)',
        'html': html,
        'text': plain,
    }
)
print(f'Status: {resp.status_code}')
print(f'Response: {resp.text[:200]}')
