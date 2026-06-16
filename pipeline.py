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
from db import (get_confirmed_subscribers, get_db, get_subscriber_token,
                get_approved_flags, save_newsletter_to_archive,
                get_subscribers_by_region, get_regions_for_current_hour,
                log_newsletter_send, init_newsletter_sends_table,
                get_all_active_sources, get_source_key_map)
from data.hadiths import HADITHS
from data.haram_keywords import is_halal_friendly, HARAM_TITLE_KEYWORDS
from data.friday import FRIDAY_HADITH, FRIDAY_QURAN, SUNNAH_ACTIONS, FRIDAY_BLESSINGS

IST = timezone(timedelta(hours=5, minutes=30))

# ── What's New announcements ──────────────────────────────────────────
# Set active announcement here. Leave empty to show nothing.
# expires_at is a UTC timestamp — after this, the banner auto-disables.
WHATS_NEW = {
    "title": "🕌 Friday Reminder",
    "description": "Every Friday, you'll now see a special Friday section with sunnah reminders and blessings. If you don't need it, you can turn it off in your preferences.",
    "link_url": "https://halaltechdaily.xyz/preferences",
    "link_text": "Manage preferences →",
    "expires_at": 1781461799,  # Expires end of day Saturday June 14, 2026 23:59:59 IST — only in today's mail
}


def get_whats_new_html(prefs_url=None):
    """Return HTML for the What's New section, or empty string if expired/inactive."""
    import time as _time
    if not WHATS_NEW or not WHATS_NEW.get("title"):
        return ""
    if WHATS_NEW.get("expires_at") and _time.time() > WHATS_NEW["expires_at"]:
        return ""
    link = prefs_url or WHATS_NEW.get("link_url", "https://halaltechdaily.xyz/preferences")
    link_text = WHATS_NEW.get("link_text", "Manage preferences →")
    return f"""
        <tr><td style="padding:8px 0 16px 0;">
            <table width="100%" cellpadding="0" cellspacing="0"><tr><td style="background:#0f1a0f; border:1px solid #1a3a1a; border-radius:8px; padding:18px 24px; text-align:center;">
                <p style="color:#4ade80; font-size:11px; font-weight:700; margin:0 0 8px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; text-transform:uppercase; letter-spacing:1.5px;">✨ What's New</p>
                <p style="color:#ccc; font-size:14px; margin:0 0 10px; line-height:1.6; font-family:Georgia,'Times New Roman',serif;">{WHATS_NEW["description"]}</p>
                <a href="{link}" style="color:#4ade80; font-size:13px; font-weight:600; text-decoration:underline; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{link_text}</a>
            </td></tr></table>
        </td></tr>"""


def get_friday_html(friday_enabled=True):
    """Return HTML for the Friday section, or empty string if not Friday or disabled."""
    if not friday_enabled:
        return ""
    now = datetime.now(IST)
    if now.weekday() != 4:  # 4 = Friday
        return ""

    # Build sunnah items
    sunnah_items = ""
    for item in SUNNAH_ACTIONS:
        sunnah_items += f"""
            <tr><td style="padding:8px 0; border-bottom:1px solid #1a2a1a;">
                <table width="100%" cellpadding="0" cellspacing="0">
                    <tr>
                        <td style="font-size:16px; width:28px; vertical-align:top;">{item["icon"]}</td>
                        <td style="color:#e0e0e0; font-size:14px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{item["action"]}</td>
                    </tr>
                    <tr>
                        <td></td>
                        <td style="color:#666; font-size:11px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; padding-bottom:4px;">{item["reference"]}</td>
                    </tr>
                </table>
            </td></tr>"""

    # Pick a random blessing for variety
    import random
    blessing = random.choice(FRIDAY_BLESSINGS)

    return f"""
        <tr><td style="padding:8px 0 16px 0;">
            <table width="100%" cellpadding="0" cellspacing="0"><tr><td style="background:linear-gradient(135deg, #0f1f0f 0%, #1a1a0f 100%); border:1px solid #2a3a1a; border-radius:8px; padding:18px 24px;">
                <p style="color:#fbbf24; font-size:11px; font-weight:700; margin:0 0 4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; text-transform:uppercase; letter-spacing:1.5px;">🕌 Friday Reminder</p>
                <p style="color:#ccc; font-size:13px; margin:0 0 12px; line-height:1.6; font-family:Georgia,'Times New Roman',serif;">"<em>{FRIDAY_HADITH["text"]}</em>" &mdash; {FRIDAY_HADITH["source"]}</p>
                <p style="color:#888; font-size:12px; margin:0 0 14px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{FRIDAY_QURAN["text"]} &mdash; <em>{FRIDAY_QURAN["source"]} {FRIDAY_QURAN["ref"]}</em></p>
                <p style="color:#fbbf24; font-size:12px; font-weight:700; margin:0 0 8px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; text-transform:uppercase; letter-spacing:1px;">Easy Sunnah for Great Reward</p>
                <table width="100%" cellpadding="0" cellspacing="0">{sunnah_items}</table>
                <p style="color:#666; font-size:12px; margin:12px 0 0; line-height:1.5; font-family:Georgia,'Times New Roman',serif; font-style:italic;">"{blessing["text"]}" &mdash; <em>{blessing["source"]}</em></p>
            </td></tr></table>
        </td></tr>"""


def get_daily_hadith():
    day_of_year = datetime.now(IST).timetuple().tm_yday
    return HADITHS[day_of_year % len(HADITHS)]


def fetch_hn(limit=20):
    try:
        resp = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
        if resp.status_code == 429:
            return []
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
        if resp.status_code == 429:
            return []  # rate limited, skip silently
        if resp.status_code >= 400:
            return []  # skip feeds returning errors
        feed = feedparser.parse(resp.content)
        articles = []
        for entry in feed.entries[:limit]:
            # Skip articles older than 24 hours
            published = entry.get("published_parsed") or entry.get("updated_parsed")
            if published:
                try:
                    import time as _time
                    pub_ts = _time.mktime(published)  # type: ignore[arg-type]
                    if pub_ts < _time.time() - 86400:
                        continue
                except (TypeError, ValueError, OverflowError):
                    pass  # keep article if date is unparseable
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
    import re
    t = title.lower()

    def has_word(w):
        """Match whole words only — avoids 'ai' matching 'raises' or 'api'."""
        return bool(re.search(r'\b' + re.escape(w) + r'\b', t))

    if any(has_word(w) for w in ["ai", "machine learning", "llm", "gpt", "neural", "deep learning", "model", "openai", "anthropic", "gemini", "agent"]):
        return "🤖 AI & Agents", "tech"
    if any(has_word(w) for w in ["startup", "funding", "raised", "series", "vc", "investor", "valuation", "unicorn", "acquired", "ipo", "venture capital", "invests", "raises funding", "seed round", "pre-seed"]):
        return "🚀 Startups & Funding", "startups"
    if any(has_word(w) for w in ["india", "indian", "bengaluru", "mumbai", "delhi", "desi", "uae", "dubai", "gcc", "saudi", "malaysia", "indonesia", "mena", "middle east", "fintech"]):
        return "🌍 MENA & Asia Tech", "general"
    if any(has_word(w) for w in ["python", "javascript", "rust", "go", "golang", "react", "angular", "docker", "kubernetes", "api", "framework", "library", "open source", "github", "database", "sql"]):
        return "🛠️ Dev Tools & Engineering", "devtools"
    if any(has_word(w) for w in ["security", "hack", "breach", "vulnerability", "exploit", "ransomware", "cyber", "encryption"]):
        return "🔒 Security", "security"
    if any(has_word(w) for w in ["apple", "google", "microsoft", "meta", "amazon", "tesla", "nvidia", "samsung"]):
        return "🏢 Big Tech", "bigtech"
    if any(has_word(w) for w in ["cloud", "aws", "azure", "gcp", "serverless", "infra", "devops"]):
        return "☁️ Cloud & Infrastructure", "cloud"
    return "📰 General Tech", "general"


def build_email(sections_html, spotlight_html, date_str, hadith, prefs_url=None, unsub_url=None, preview_mode=False, whats_new_html="", friday_html=""):
    with open("/home/ec2-user/newsletter/email_templates/newsletter.html") as f:
        template = f.read()
    hadith_html = ""
    if hadith:
        hadith_html = f"""
        <tr><td class="email-hadith" style="padding:0 40px 20px;">
            <div class="hadith-box" style="background:#0f1f0f; border-left:3px solid #4ade80; padding:16px 20px; border-radius:6px;">
                <p style="color:#888; font-size:12px; margin:0; line-height:1.7;">
                    🌙 <em>"{hadith['text']}"</em> &mdash; {hadith['source']} ({hadith['ref']})<br><br>
                    Curated through an ethical lens. No gambling, no crypto shilling, no clickbait. Building the ummah&rsquo;s future, one newsletter at a time.
                </p>
            </div>
        </td></tr>"""
    # Replace hadith section in template
    template = re.sub(
        r'<!-- Hadith -->.*?<!-- /Hadith -->',
        f'<!-- Hadith -->{hadith_html}<!-- /Hadith -->',
        template,
        flags=re.DOTALL
    )
    # Replace footer links with personalized URLs
    if prefs_url:
        template = template.replace(
            'href="https://halaltechdaily.xyz/unsubscribe"',
            f'href="{unsub_url or "https://halaltechdaily.xyz/unsubscribe"}"'
        )
        # Add preferences link before unsubscribe in footer
        template = template.replace(
            'Unsubscribe &middot;',
            f'<a href="{prefs_url}" style="color:#666; text-decoration:none;">Preferences</a> &middot; Unsubscribe &middot;'
        )
    # Replace {token} placeholder in footer (for preferences + flag links in template)
    if prefs_url and "token=" in prefs_url:
        extracted_token = prefs_url.split("token=")[1]
        template = template.replace("{token}", extracted_token)
    else:
        template = template.replace("{token}", "")
    # Replace What's New section
    if whats_new_html:
        template = re.sub(
            r"<!-- What's New -->.*?<!-- /What's New -->",
            f"<!-- What's New -->{whats_new_html}<!-- /What's New -->",
            template,
            flags=re.DOTALL
        )
    else:
        # Remove the What's New section entirely if empty
        template = re.sub(
            r"<!-- What's New -->.*?<!-- /What's New -->",
            '',
            template,
            flags=re.DOTALL
        )

    # Replace Friday section
    if friday_html:
        template = re.sub(
            r"<!-- Friday section -->.*?<!-- /Friday section -->",
            f"<!-- Friday section -->{friday_html}<!-- /Friday section -->",
            template,
            flags=re.DOTALL
        )
    else:
        # Remove the Friday section entirely if empty (not Friday)
        template = re.sub(
            r"<!-- Friday section -->.*?<!-- /Friday section -->",
            '',
            template,
            flags=re.DOTALL
        )

    # Replace remaining template variables
    template = template.replace("{date_str}", date_str)
    template = template.replace("{sections_html}", sections_html)
    template = template.replace("{spotlight_html}", spotlight_html)
    # In preview mode, strip all links to make it read-only
    if preview_mode:
        template = re.sub(r'<a\b[^>]*>', '<span>', template)
        template = re.sub(r'</a>', '</span>', template)
    return template


def send_resend_email(to, subject, html, retries=3):
    import re as _re
    plain_text = _re.sub(r'<[^>]+>', '', html)
    plain_text = _re.sub(r'\n{3,}', '\n\n', plain_text).strip()

    for attempt in range(retries):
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
            return True
        if resp.status_code == 429:
            wait = 2 ** attempt
            print(f"  ⏳ Rate limited for {to}, retrying in {wait}s... (attempt {attempt+1}/{retries})")
            time.sleep(wait)
            continue
        print(f"  ✗ Failed to {to}: {resp.status_code} {resp.text}")
        return False
    print(f"  ✗ Failed to {to}: exhausted retries ({retries})")
    return False


def run_pipeline(region_filter=None):
    now = datetime.now(IST)
    date_str = now.strftime("%A, %B %d, %Y")
    date_key = now.strftime("%Y-%m-%d")
    print(f"\n{'='*60}\nHalal Tech Daily — {date_str}\n{'='*60}")

    # Initialize send tracking table
    init_newsletter_sends_table()

    # ── Fetch articles from all active sources (DB-driven) ─────────────────
    all_articles = []
    db_sources = get_all_active_sources()
    source_key_map = get_source_key_map()

    if not db_sources:
        print("No active sources found in DB. Skipping.")
        return

    for src in db_sources:
        name = src["name"]
        stype = src["source_type"]
        limit = src["fetch_limit"]
        print(f"  → {name}...{' [community]' if src['is_community'] else ''}")
        try:
            if stype == "hn":
                articles = fetch_hn(limit=limit)
            else:
                articles = fetch_rss(src["url"], name, limit)
            all_articles.extend(articles)
            print(f"    Got {len(articles)} articles")
        except Exception as e:
            print(f"    ✗ Error: {e}")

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
    src_names = [s["name"] for s in db_sources]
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

    # Filter out articles from flagged sources and with flagged topic keywords
    approved_flags = get_approved_flags()
    blocked_sources = [s.lower() for s in approved_flags["source"]]
    blocked_keywords = approved_flags["topic"]  # already lowercase from db

    if blocked_sources or blocked_keywords:
        filtered = []
        for a in top_articles:
            src = a.get("source", "").lower()
            # Check source blocklist
            if any(bs in src or src in bs for bs in blocked_sources):
                print(f"    🚫 Blocked source: {a['source']} — {a['title'][:60]}")
                continue
            # Check topic keyword blocklist
            title_summary = (a["title"] + " " + a.get("summary", "")).lower()
            if any(kw in title_summary for kw in blocked_keywords):
                print(f"    🚫 Blocked keyword: {a['title'][:60]}")
                continue
            filtered.append(a)
        top_articles = filtered
        print(f"📊 After flag filter: {len(top_articles)} articles remain")

    if not top_articles:
        print("No articles found. Skipping.")
        return

    # Build email sections
    hadith = get_daily_hadith()
    categories = defaultdict(list)
    muslim_tech_articles = []
    for article in top_articles:
        src = article.get("source", "")
        if src in ("Muslim Tech Wire",):
            muslim_tech_articles.append(article)
        cat_label, cat_key = categorize(article["title"])
        article["_cat_label"] = cat_label
        article["_cat_key"] = cat_key
        categories[cat_label].append(article)

    # Order categories for consistent output
    cat_order = ["🤖 AI & Agents", "🚀 Startups & Funding", "🌍 MENA & Asia Tech",
                 "🛠️ Dev Tools & Engineering", "🔒 Security", "🏢 Big Tech",
                 "☁️ Cloud & Infrastructure", "📰 General Tech"]

    # Build per-subscriber emails
    from db import get_preferences

    # Check if there are any confirmed subscribers
    conn = get_db()
    sub_count = conn.execute("SELECT COUNT(*) FROM subscribers WHERE confirmed = 1").fetchone()[0]
    conn.close()

    if sub_count == 0:
        preview_html = build_email("", "", date_str, hadith)
        with open("/home/ec2-user/newsletter/preview.html", "w") as f:
            f.write(preview_html)
        print("No subscribers. Preview saved.")
        return

    print(f"\n📬 Preparing newsletter for {sub_count} confirmed subscriber(s)...")
    sent = 0
    subject = f"☀️ Halal Tech Daily — {date_str}"

    # Build a generic (non-personalized) version for archive
    _archive_sections = ""
    _archive_article_num = 0
    for cat in cat_order:
        if cat not in categories:
            continue
        cat_articles = categories[cat]
        _cat_html = ""
        for a in cat_articles[:3]:
            _archive_article_num += 1
            summary = summarize_article(a)
            why_matters = why_this_matters(a["title"], cat)
            source = a.get("source", "")
            why_html = f'<tr><td style="color:#4ade80; font-size:13px; line-height:1.5; padding-bottom:8px; font-family:Georgia,\'Times New Roman\',serif; font-style:italic;">💡 {why_matters}</td></tr>' if why_matters else ""
            _cat_html += f"""
            <tr><td style="padding:16px 0; border-bottom:1px solid #1a1a1a;">
                <table width="100%" cellpadding="0" cellspacing="0">
                    <tr><td style="padding-bottom:6px;">
                        <span style="color:#4ade80; font-size:12px; font-weight:600; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{_archive_article_num}.</span>
                        <a href="{a['url']}" class="article-title" style="color:#f0f0f0; text-decoration:none; font-size:16px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                    </td></tr>
                    <tr><td class="article-summary" style="color:#999; font-size:14px; line-height:1.6; padding-bottom:4px; font-family:Georgia,'Times New Roman',serif;">{summary}</td></tr>
{why_html}                    <tr><td class="source-label" style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</td></tr>
                </table>
            </td></tr>"""
        if not _cat_html:
            continue
        _archive_sections += f"""
        <tr><td style="padding:24px 0 8px 0;">
            <h2 class="category-header" style="color:#4ade80; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #4ade80; display:inline-block; padding-bottom:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{cat}</h2>
        </td></tr>{_cat_html}"""

    # Build a generic spotlight for archive (always include, no personalization)
    _archive_spotlight = ""
    if muslim_tech_articles:
        _spotlight_items = ""
        for a in muslim_tech_articles[:4]:
            summary = summarize_article(a)
            source = a.get("source", "")
            _spotlight_items += f"""
            <tr class="spotlight-item"><td style="padding:14px 0; border-bottom:1px solid #1a1a1a;">
                <a href="{a['url']}" class="article-title" style="color:#f0f0f0; text-decoration:none; font-size:15px; font-weight:600; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{a['title']}</a>
                <p class="article-summary" style="color:#888; font-size:13px; margin-top:4px; line-height:1.5; font-family:Georgia,'Times New Roman',serif;">{summary}</p>
                <span class="source-label" style="color:#555; font-size:11px; font-weight:500; text-transform:uppercase; letter-spacing:0.5px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">{source}</span>
            </td></tr>"""
        _archive_spotlight = f"""
        <tr><td class="spotlight-header" style="padding:28px 0 8px 0;">
            <h2 style="color:#fbbf24; font-size:14px; font-weight:700; margin:0; text-transform:uppercase; letter-spacing:1px; border-bottom:2px solid #fbbf24; display:inline-block; padding-bottom:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">🌙 Muslim Tech Spotlight</h2>
            <p style="color:#666; font-size:12px; margin-top:4px; font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">News from the Muslim tech ecosystem</p>
        </td></tr>
        <tbody class="spotlight-items">{_spotlight_items}</tbody>"""

    # ── Region-aware sending ──────────────────────────────────────────────
    # Check which regions are currently in their 8:30 AM send window
    if region_filter:
        # Cron job targeted a specific region — only send to that region
        force_send = "--force" in sys.argv
        if force_send or region_filter in get_regions_for_current_hour():
            active_regions = [region_filter]
        else:
            active_regions = []
        if not active_regions:
            print(f"\n⏰ {region_filter} is not in the 8:30 AM window right now. Skipping.")
            return
    else:
        active_regions = get_regions_for_current_hour()

    # Filter out regions already sent today (prevents duplicate sends)
    import json as _json
    sent_today_path = "/home/ec2-user/newsletter/.sent_today.json"
    try:
        with open(sent_today_path) as f:
            sent_today = _json.load(f)
    except (FileNotFoundError, _json.JSONDecodeError):
        sent_today = {}

    today_key = now.strftime("%Y-%m-%d")
    already_sent = set(sent_today.get(today_key, []))
    regions_to_send = [r for r in active_regions if r not in already_sent]

    if not regions_to_send:
        if region_filter:
            print(f"\n⏰ {region_filter} already sent today. Skipping.")
        elif not active_regions:
            print(f"\n⏰ No regions in 8:30 AM window right now. Skipping send.")
        else:
            print(f"\n⏰ Regions {', '.join(active_regions)} already sent today. Skipping.")
        # Still save preview
        preview_html = build_email("", "", date_str, hadith)
        with open("/home/ec2-user/newsletter/preview.html", "w") as f:
            f.write(preview_html)
        print("   Preview saved.")
        return

    print(f"\n🌍 Regions in 8:30 AM window: {', '.join(active_regions)}")
    if already_sent:
        print(f"   Already sent today: {', '.join(already_sent)}")
    print(f"   Sending to: {', '.join(regions_to_send)}")

    # Get subscribers only in active regions
    from db import get_preferences
    sent = 0
    total_targeted = 0
    subject = f"☀️ Halal Tech Daily — {date_str}"

    # Generate What's New HTML once (shared across all regions, without prefs link)
    whats_new_html_base = get_whats_new_html()

    for region in regions_to_send:
        region_subs = get_subscribers_by_region(region)
        if not region_subs:
            print(f"   📍 {region}: 0 subscribers")
            continue

        total_targeted += len(region_subs)
        print(f"   📍 {region}: {len(region_subs)} subscriber(s)")

        for sub in region_subs:
            prefs = get_preferences(sub["id"])
            topic_prefs = prefs.get("topic", {})
            source_prefs = prefs.get("source", {})

            # Build sections HTML filtered by this subscriber's preferences
            sections_html = ""
            article_num = 0
            for cat in cat_order:
                if cat not in categories:
                    continue
                cat_articles = categories[cat]
                cat_key = cat_articles[0]["_cat_key"]

                if topic_prefs.get(cat_key) is False:
                    continue

                articles_html = ""
                for a in cat_articles[:3]:
                    src_key = source_key_map.get(a.get("source", ""), "")
                    if src_key and source_prefs.get(src_key) is False:
                        continue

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

            # Muslim Tech Spotlight
            spotlight_html = ""
            if muslim_tech_articles and topic_prefs.get("spotlight") is not False:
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

            # Hadith
            email_hadith = hadith if topic_prefs.get("hadith") is not False else None

            # Friday Jumu'ah box (per-subscriber preference)
            sub_friday_html = get_friday_html(friday_enabled=topic_prefs.get("friday") is not False)

            # Build personalized email
            sub_token = get_subscriber_token(sub["id"])
            if sub_token:
                prefs_url = f"https://halaltechdaily.xyz/preferences?token={sub_token}"
            else:
                prefs_url = f"https://halaltechdaily.xyz/preferences?email={sub['email']}"
            unsub_url = f"https://halaltechdaily.xyz/unsubscribe?email={sub['email']}"
            # Per-subscriber What's New with their personal preferences link
            sub_whats_new_html = get_whats_new_html(prefs_url=prefs_url)
            html = build_email(sections_html, spotlight_html, date_str, email_hadith, prefs_url, unsub_url, whats_new_html=sub_whats_new_html, friday_html=sub_friday_html)

            if send_resend_email(sub["email"], subject, html):
                sent += 1
                log_newsletter_send(sub["id"], region, date_key, status="sent")
            else:
                log_newsletter_send(sub["id"], region, date_key, status="failed", error_message="Resend API failed")
            time.sleep(0.6)

    print(f"\n✅ Done! Sent to {sent}/{total_targeted} subscribers across {len(regions_to_send)} region(s).")

    # Record which regions were sent today (prevents duplicate sends)
    if sent > 0:
        sent_today[today_key] = list(already_sent | set(regions_to_send))
        with open(sent_today_path, "w") as f:
            _json.dump(sent_today, f)
        print(f"📝 Recorded sent regions for {today_key}: {', '.join(regions_to_send)}")

    # Save to archive (use a generic version without personal links or time-sensitive announcements)
    try:
        archive_friday_html = get_friday_html(friday_enabled=True)
        archive_html = build_email(_archive_sections, _archive_spotlight, date_str, hadith, preview_mode=True, whats_new_html="", friday_html=archive_friday_html)
        archive_date_str = now.strftime("%B %d, %Y")
        save_newsletter_to_archive(archive_date_str, archive_html, article_count=_archive_article_num)
        print(f"📦 Archived edition for {archive_date_str}")
    except Exception as e:
        print(f"⚠️ Archive save failed: {e}")


if __name__ == "__main__":
    import sys
    region_filter = None
    for i, arg in enumerate(sys.argv):
        if arg == "--region" and i + 1 < len(sys.argv):
            region_filter = sys.argv[i + 1]
    run_pipeline(region_filter=region_filter)
