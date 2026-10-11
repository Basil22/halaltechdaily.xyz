#!/usr/bin/env python3
"""Friday preview: render + optionally send a newsletter with the Friday Jumu'ah
block forced on, regardless of the actual weekday."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv

_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path)
else:
    load_dotenv()

from collections import defaultdict, deque  # noqa: E402
from datetime import datetime  # noqa: E402

from pipeline import (  # noqa: E402
    IST, CATEGORY_ORDER, fetch_hn, fetch_rss, categorize,
    get_daily_hadith, get_whats_new,
    build_sections_structure, build_spotlight_structure, build_email,
)
from data.friday import FRIDAY_HADITH, FRIDAY_QURAN, SUNNAH_ACTIONS, FRIDAY_BLESSINGS  # noqa: E402

SOURCES = [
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

now = datetime.now(IST)
date_str = now.strftime("%A, %B %d, %Y")

all_articles = []
for name, fetcher in SOURCES:
    print(f'Fetching {name}...')
    articles = fetcher()
    all_articles.extend(articles)
    print(f'  Got {len(articles)}')

seen = set()
unique = []
for a in all_articles:
    url = a['url'].rstrip('/')
    if url not in seen:
        seen.add(url)
        unique.append(a)

source_queues = defaultdict(deque)
for a in unique:
    source_queues[a.get('source', 'Unknown')].append(a)

ordered = []
src_names = [s[0] for s in SOURCES]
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

categories = defaultdict(list)
muslim_tech_articles = []
for article in ordered[:40]:
    src = article.get('source', '')
    if src == 'Muslim Tech Wire':
        muslim_tech_articles.append(article)
    cat_label, cat_key = categorize(article['title'])
    article['_cat_label'] = cat_label
    article['_cat_key'] = cat_key
    categories[cat_label].append(article)

sections, hero = build_sections_structure(categories, CATEGORY_ORDER)
spotlight = build_spotlight_structure(muslim_tech_articles) if muslim_tech_articles else None

friday = {
    "hadith_text": FRIDAY_HADITH["text"],
    "hadith_source": FRIDAY_HADITH["source"],
    "quran_text": FRIDAY_QURAN["text"],
    "quran_attrib": f'{FRIDAY_QURAN["source"]} {FRIDAY_QURAN["ref"]}',
    "sunnah": [{"action": s["action"], "reference": s["reference"]} for s in SUNNAH_ACTIONS],
    "blessing_text": FRIDAY_BLESSINGS[0]["text"],
    "blessing_source": FRIDAY_BLESSINGS[0]["source"],
}

html = build_email(
    sections, date_str, get_daily_hadith(),
    hero=hero, spotlight=spotlight,
    whats_new=get_whats_new(),
    friday=friday,
    preview_mode=True,
)

out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "friday_live_preview.html")
with open(out_path, "w", encoding="utf-8") as f:
    f.write(html)
print(f"Preview saved: {out_path} ({len(html)} bytes)")

api_key = os.environ.get("RESEND_API_KEY")
if not api_key:
    print("RESEND_API_KEY not set - preview only, skipping send.")
    sys.exit(0)

import requests  # noqa: E402

plain = re.sub(r'<[^>]+>', '', html)
plain = re.sub(r'\n{3,}', '\n\n', plain).strip()
resp = requests.post(
    'https://api.resend.com/emails',
    headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
    json={
        'from': f'Halal Tech Daily <{os.environ.get("FROM_EMAIL", "newsletter@halaltechdaily.xyz")}>',
        'to': ['admin@example.com'],
        'subject': f'Jumu\'ah Mubarak — Live Data Preview ({date_str})',
        'html': html,
        'text': plain,
    },
)
print(f'Status: {resp.status_code}')
print(f'Response: {resp.text[:200]}')