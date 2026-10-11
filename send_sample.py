#!/usr/bin/env python3
"""Send a sample newsletter email to admin@example.com using live data."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv

_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path)
else:
    load_dotenv()

from pipeline import (  # noqa: E402  (import must follow load_dotenv)
    IST, CATEGORY_ORDER, fetch_hn, fetch_rss, categorize,
    get_daily_hadith, get_whats_new, get_friday, get_user_notification,
    build_sections_structure, build_spotlight_structure, build_email,
)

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


def _sample_links(recipient):
    """Personalized preferences/unsubscribe links for the sample recipient.

    Returns (None, None) when the recipient is not a confirmed subscriber, so
    the footer omits those links rather than mailing a token that cannot
    validate. The token is always the recipient's own: a sample sent to anyone
    else must never carry someone else's credentials.
    """
    from db import get_subscriber_by_email

    row = get_subscriber_by_email(recipient)
    if not row or not row["confirmed"]:
        print(f"  ⚠ {recipient} is not a confirmed subscriber — "
              f"sample will omit the preferences/unsubscribe links")
        return None, None
    return (f"https://halaltechdaily.xyz/preferences?token={row['token']}",
            f"https://halaltechdaily.xyz/unsubscribe?token={row['token']}")


def _recipient_is_default(recipient):
    """True when a sample recipient should see the default-preferences reminder.

    A confirmed subscriber who has saved preferences (Custom) does not get the
    reminder; anyone who is not a confirmed subscriber is treated as Default so
    the sample demonstrates the banner.
    """
    from db import get_subscriber_by_email

    row = get_subscriber_by_email(recipient)
    if not row or not row["confirmed"]:
        return True
    return not row.get("preferences_updated_at")


def build_edition(recipient):
    """Fetch live data and assemble the structured edition for this sample send."""
    from collections import defaultdict
    from datetime import datetime

    now = datetime.now(IST)
    date_str = now.strftime("%A, %B %d, %Y")
    hadith = get_daily_hadith()

    all_articles = []
    for url, src in FEEDS:
        try:
            articles = fetch_rss(url, src, limit=12)
            all_articles.extend(articles)
            print(f"  {src}: {len(articles)} articles")
        except Exception as e:
            print(f"  {src}: ERROR {e}")

    try:
        hn = fetch_hn(limit=40)
        all_articles.extend(hn)
        print(f"  HN: {len(hn)} articles")
    except Exception as e:
        print(f"  HN: ERROR {e}")

    categories = defaultdict(list)
    muslim_tech_articles = []
    for a in all_articles:
        cat_label, cat_key = categorize(a["title"])
        a["_cat_label"] = cat_label
        a["_cat_key"] = cat_key
        if a.get('source') == 'Muslim Tech Wire':
            muslim_tech_articles.append(a)
        categories[cat_label].append(a)

    sections, hero = build_sections_structure(categories, CATEGORY_ORDER)
    spotlight = build_spotlight_structure(muslim_tech_articles) if muslim_tech_articles else None

    prefs_url, unsub_url = _sample_links(recipient)

    html = build_email(
        sections, date_str, hadith,
        prefs_url=prefs_url,
        unsub_url=unsub_url,
        hero=hero,
        spotlight=spotlight,
        whats_new=get_whats_new(prefs_url=prefs_url),
        user_notification=get_user_notification(
            prefs_url=prefs_url, is_default=_recipient_is_default(recipient)
        ),
        friday=get_friday(friday_enabled=True),
    )
    # Neutral, read-only edition for the /preview page: links open in a new tab
    # and no personal preferences/unsubscribe token is written to disk.
    preview_html = build_email(
        sections, date_str, None,
        preview_mode=True,
        hero=hero,
        spotlight=None,
        whats_new=get_whats_new(),
        user_notification=get_user_notification(is_default=True),
        friday=None,
    )
    return date_str, html, preview_html


def main(recipient=None):
    subject_prefix = "Sample: "
    to_list = [recipient or "basilrasheed24@gmail.com"]
    date_str, html, preview_html = build_edition(to_list[0])

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(preview_html)
    print(f"Preview saved to {out_path} ({len(preview_html)} bytes, read-only)")

    api_key = os.environ.get("RESEND_API_KEY")
    if not api_key:
        print("RESEND_API_KEY not set - preview only, skipping send.")
        return

    import requests

    subject = f"{subject_prefix}Halal Tech Daily - {date_str} ({datetime.now().strftime('%H:%M')})"
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"from": "Halal Tech Daily <newsletter@halaltechdaily.xyz>",
              "to": to_list, "subject": subject, "html": html},
    )
    print(f"Status: {resp.status_code}")
    if resp.status_code == 200:
        print(f"Sample email sent to {to_list}!")
    else:
        print(f"Failed: {resp.text}")


if __name__ == "__main__":
    recipient = sys.argv[1] if len(sys.argv) > 1 else None
    main(recipient)
