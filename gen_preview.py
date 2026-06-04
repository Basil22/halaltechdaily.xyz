#!/usr/bin/env python3
"""Regenerate preview.html with real sample articles."""
import sys
sys.path.insert(0, '/home/ec2-user/newsletter')
from pipeline import *
from collections import defaultdict, deque

now = datetime.now(IST)
date_str = now.strftime('%A, %B %d, %Y')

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
    print(f'  -> {name}...')
    articles = fetcher()
    all_articles.extend(articles)
    print(f'    Got {len(articles)} articles')

# Dedup
seen = set()
unique = []
for a in all_articles:
    url = a['url'].rstrip('/')
    if url not in seen:
        seen.add(url)
        unique.append(a)

# Round-robin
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
print(f'Total: {len(top_articles)} articles')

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
for cat in cat_order:
    if cat not in categories:
        continue
    articles = categories[cat]
    sections_html += '<table width="100%" cellpadding="0" cellspacing="0"><tr><td style="padding:24px 0 8px 0;">'
    sections_html += f'<h2 class="category-header" style="color:#4ade80; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #4ade80; display:inline-block; padding-bottom:4px; font-family:\'Inter\',sans-serif;">{cat}</h2>'
    sections_html += '</td></tr>'
    for i, a in enumerate(articles, 1):
        summary = summarize_article(a)
        why = why_this_matters(a['title'], cat)
        sections_html += '<tr><td style="padding:16px 0; border-bottom:1px solid #1a1a1a;">'
        sections_html += '<table width="100%" cellpadding="0" cellspacing="0">'
        sections_html += '<tr><td style="padding-bottom:6px;">'
        sections_html += f'<span style="color:#4ade80; font-size:12px; font-weight:600; font-family:\'Inter\',sans-serif;">{i}.</span>'
        sections_html += f'<span>{a["title"]}</span>'
        sections_html += '</td></tr>'
        if why:
            sections_html += f'<tr><td style="color:#4ade80; font-size:12px; font-style:italic; padding-bottom:4px; font-family:Georgia,serif;">{why}</td></tr>'
        sections_html += f'<tr><td class="article-summary" style="color:#999; font-size:14px; line-height:1.6; padding-bottom:4px; font-family:Georgia,serif;">{summary}</td></tr>'
        sections_html += f'<tr><td class="source-label" style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:\'Inter\',sans-serif;">{a["source"]}</td></tr>'
        sections_html += '</table>'
        sections_html += '</td></tr>'
    sections_html += '</table>'

# Build spotlight
spotlight_html = ''
if muslim_tech_articles:
    spotlight_html = '<table width="100%" cellpadding="0" cellspacing="0">'
    spotlight_html += '<tr><td class="spotlight-header" style="padding:28px 0 8px 0;">'
    spotlight_html += '<h2 style="color:#fbbf24; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #fbbf24; display:inline-block; padding-bottom:4px; font-family:\'Inter\',sans-serif;">🌙 Muslim Tech Spotlight</h2>'
    spotlight_html += '</td></tr>'
    for a in muslim_tech_articles[:3]:
        summary = summarize_article(a)
        spotlight_html += '<tr class="spotlight-item"><td style="padding:14px 0; border-bottom:1px solid #1a1a1a;">'
        spotlight_html += f'<span>{a["title"]}</span>'
        spotlight_html += f'<p class="article-summary" style="color:#888; font-size:13px; margin-top:4px; font-family:Georgia,serif;">{summary}</p>'
        spotlight_html += '</td></tr>'
    spotlight_html += '</table>'

# Build email with preview_mode=True (strips links)
hadith = get_daily_hadith()
preview_html = build_email(sections_html, spotlight_html, date_str, hadith, preview_mode=True)

with open('/home/ec2-user/newsletter/preview.html', 'w') as f:
    f.write(preview_html)

print(f'\n✅ Preview saved! {len(top_articles)} articles, {len(muslim_tech_articles)} spotlight')
