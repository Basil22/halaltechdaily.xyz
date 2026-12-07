#!/usr/bin/env python3
"""Send a sample newsletter email to admin@example.com using live data."""
import os
import sys
import time
import json
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv

_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path)
else:
    load_dotenv()

from pipeline import (  # noqa: E402  (import must follow load_dotenv)
    IST, CATEGORY_ORDER, categorize,
    get_daily_hadith, get_whats_new, get_friday, get_user_notification,
    get_approved_flags, build_sections_structure, build_spotlight_structure, build_email,
)
from db import get_subscriber_by_email, get_all_active_sources  # noqa: E402

def _sample_links(recipient):
    """Personalized preferences/unsubscribe links for the sample recipient.

    Returns (None, None) when the recipient is not a confirmed subscriber, so
    the footer omits those links rather than mailing a token that cannot
    validate. The token is always the recipient's own: a sample sent to anyone
    else must never carry someone else's credentials.
    """
    row = _confirmed_subscriber_row(recipient)
    if not row:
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
    row = _confirmed_subscriber_row(recipient)
    if not row:
        return True
    return not row["preferences_updated_at"]


def _confirmed_subscriber_row(recipient):
    """Row dict for a confirmed subscriber, or None.

    get_subscriber_by_email returns a sqlite3.Row, which has no .get(); and the
    row carries more columns than a plain dict coercion would warn about, so
    convert explicitly while keeping only what the sample needs.
    """
    row = get_subscriber_by_email(recipient)
    if not row or not row["confirmed"]:
        return None
    keep = ("email", "token", "preferences_updated_at")
    return {k: row[k] for k in keep}


def build_edition(recipient):
    """Fetch live data and assemble the structured edition for this sample send.

    Mirrors the real pipeline: sources, per-source fetch limits, min/max article
    counts and approved flags all come from the database exactly as configured
    on the admin pages, so a sample shows what an actual issue would contain.
    """
    from collections import defaultdict
    from datetime import datetime

    now = datetime.now(IST)
    date_str = now.strftime("%A, %B %d, %Y")
    hadith = get_daily_hadith()

    db_sources = get_all_active_sources()
    if not db_sources:
        raise ValueError("No active sources found. Add or enable sources first.")

    from pipeline import prepare_articles
    top_articles = prepare_articles(db_sources, run_kind="sample")

    if not top_articles:
        raise ValueError("No articles could be fetched. No sample sent.")

    categories = defaultdict(list)
    muslim_tech_articles = []
    for a in top_articles:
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
    import requests

    def _set_status(status, message):
        """Persist the sample-send outcome so the config page can poll it."""
        payload = {
            "status": status,
            "message": message,
            "recipient": recipient or "basilrasheed24@gmail.com",
            "started_at": int(time.time()),
            "finished_at": int(time.time()) if status != "running" else None,
        }
        try:
            from db import set_setting
            set_setting("sample_send", json.dumps(payload))
        except Exception:
            pass

    subject_prefix = "Sample: "
    to_list = [recipient or "basilrasheed24@gmail.com"]
    date_str, html, preview_html = build_edition(to_list[0])

    out_path = os.environ.get("PREVIEW_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.html"))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(preview_html)
    print(f"Preview saved to {out_path} ({len(preview_html)} bytes, read-only)")

    api_key = os.environ.get("RESEND_API_KEY")
    if not api_key:
        print("RESEND_API_KEY not set - preview only, skipping send.")
        _set_status("error", "RESEND_API_KEY not set — preview updated but no email was sent.")
        return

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
        _set_status("done", f"Sample sent to {to_list[0]}")
    else:
        print(f"Failed: {resp.text}")
        _set_status("error", f"Email provider returned {resp.status_code}. {resp.text[:200]}")


if __name__ == "__main__":
    try:
        recipient = sys.argv[1] if len(sys.argv) > 1 else None
        main(recipient)
    except Exception as e:
        # Mirroring gen_preview.py: persist the failure so the config page's
        # polling stops on a real error instead of "running" forever.
        try:
            from db import set_setting
            set_setting("sample_send", json.dumps({
                "status": "error",
                "message": str(e)[:300],
                "recipient": sys.argv[1] if len(sys.argv) > 1 else "",
                "started_at": int(time.time()),
                "finished_at": int(time.time()),
            }))
        except Exception:
            pass
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
