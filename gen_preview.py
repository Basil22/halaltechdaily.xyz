#!/usr/bin/env python3
"""Regenerate preview.html with real sample articles."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from collections import defaultdict, deque
from datetime import datetime

from pipeline import (
    IST, CATEGORY_ORDER, fetch_hn, fetch_rss, categorize,
    get_whats_new,
    build_sections_structure, build_email,
)

now = datetime.now(IST)
date_str = now.strftime('%A, %B %d, %Y')

all_articles = []
sources = [
    ('Hacker News', lambda: fetch_hn(limit=40)),
    ('TechCrunch', lambda: fetch_rss('https://techcrunch.com/feed/', 'TechCrunch', 12)),
    ('Ars Technica', lambda: fetch_rss('https://feeds.arstechnica.com/arstechnica/index', 'Ars Technica', 12)),
    ('Lobste.rs', lambda: fetch_rss('https://lobste.rs/rss', 'Lobste.rs', 12)),
    ('Inc42', lambda: fetch_rss('https://inc42.com/feed/', 'Inc42', 10)),
    ('The Verge', lambda: fetch_rss('https://www.theverge.com/rss/index.xml', 'The Verge', 10)),
    ('Wired', lambda: fetch_rss('https://www.wired.com/feed/rss', 'Wired', 10)),
    ('Rest of World', lambda: fetch_rss('https://restofworld.org/feed/', 'Rest of World', 8)),
    ('Muslim Tech Wire', lambda: fetch_rss('https://www.muslimtechwire.com/rss.xml', 'Muslim Tech Wire', 8)),
    ('Fintechnews ME', lambda: fetch_rss('https://fintechnews.ae/feed/', 'Fintechnews ME', 8)),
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
per_source = {name: 0 for name in src_names}
while len(ordered) < 40:
    added = False
    for src in src_names:
        if per_source[src] >= 6:
            continue
        if source_queues[src] and len(ordered) < 40:
            ordered.append(source_queues[src].popleft())
            per_source[src] += 1
            added = True
    if not added:
        break

top_articles = ordered[:40]
print(f'Total: {len(top_articles)} articles')

# Categorize
categories = defaultdict(list)
for article in top_articles:
    cat_label, cat_key = categorize(article['title'])
    article['_cat_label'] = cat_label
    article['_cat_key'] = cat_key
    categories[cat_label].append(article)

# Build the structured edition (real sharing with pipeline.py + email_design.py)
sections, hero = build_sections_structure(categories, CATEGORY_ORDER)

# preview_mode=True keeps article links clickable (target="_blank") but renders
# the footer (Preferences/Flag/Report Issue/Unsubscribe/Visit) as read-only text.
# Preview is NEUTRAL: no hadith / spotlight / friday (non-Muslim audiences)
preview_html = build_email(
    sections, date_str, None,
    preview_mode=True,
    hero=hero,
    spotlight=None,
    whats_new=get_whats_new(),
    friday=None,
)

out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'preview.html')
with open(out_path, 'w', encoding="utf-8") as f:
    f.write(preview_html)

print(f'Preview saved: {out_path} ({len(preview_html)} bytes, emoji-free)')