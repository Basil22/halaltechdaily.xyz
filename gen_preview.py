#!/usr/bin/env python3
"""Regenerate preview.html with real sample articles.

DB-driven (mirrors pipeline.run_pipeline): pulls from the same active sources,
fetch limits, and approved flags configured on the admin pages, and renders with
the live banner + support card settings plus today's daily hadith.
preview_mode=True opens every article link in a new tab and renders the footer
as read-only text (no spotlight / friday in the preview).

The generation status is persisted to site_settings so the config page can poll
it across gunicorn workers (see /api/admin/preview-status).
"""
import json
import os
import sys
import time
from collections import defaultdict, deque
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pipeline import (
    IST, CATEGORY_ORDER, fetch_hn, fetch_rss, categorize,
    get_daily_hadith, get_whats_new, build_sections_structure, build_email,
    get_user_notification, get_approved_flags,
)
from db import get_all_active_sources, get_setting, set_setting

PREVIEW_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview.html")


def _set_status(status, message=""):
    """Persist the latest generation status so any worker can read it back."""
    current = {}
    raw = get_setting("preview_generation")
    if raw:
        try:
            current = json.loads(raw)
        except Exception:
            pass
    payload = {
        "status": status,
        "message": message,
        "started_at": current.get("started_at"),
        "finished_at": None,
    }
    if status == "running":
        payload["started_at"] = int(time.time())
    elif status in ("done", "error"):
        payload["finished_at"] = int(time.time())
        if payload["started_at"] is None:
            payload["started_at"] = int(time.time())
    set_setting("preview_generation", json.dumps(payload))


def run():
    """Regenerate preview.html with live data and current configuration.

    Returns (path, byte size) on success. Raises the underlying error so the
    caller can persist a useful status message.
    """
    started = time.time()
    _set_status("running", f"Generating at {datetime.now(IST).strftime('%H:%M:%S')} IST")

    now = datetime.now(IST)
    date_str = now.strftime("%A, %B %d, %Y")

    db_sources = get_all_active_sources()
    if not db_sources:
        raise ValueError("No active sources found. Add or enable sources first.")

    all_articles = []
    for src in db_sources:
        name = src["name"]
        limit = src["fetch_limit"]
        try:
            if src["source_type"] == "hn":
                articles = fetch_hn(limit=limit)
            else:
                articles = fetch_rss(src["url"], name, limit)
            all_articles.extend(articles)
        except Exception as e:
            print(f"  {name}: ERROR {e}")

    # Dedup
    seen = set()
    unique = []
    for a in all_articles:
        url = a["url"].rstrip("/")
        if url not in seen:
            seen.add(url)
            unique.append(a)

    # Round-robin across sources (mirror run_pipeline)
    source_queues = defaultdict(deque)
    for a in unique:
        source_queues[a.get("source", "Unknown")].append(a)

    ordered = []
    src_names = [s["name"] for s in db_sources]
    per_source = {name: 0 for name in src_names}
    while len(ordered) < 40:
        added = False
        for name in src_names:
            if per_source[name] >= 6 or len(ordered) >= 40:
                continue
            if source_queues[name]:
                ordered.append(source_queues[name].popleft())
                per_source[name] += 1
                added = True
        if not added:
            break

    top_articles = ordered[:40]

    # Honor approved flags (blocked sources / topic keywords)
    approved_flags = get_approved_flags()
    blocked_sources = [s.lower() for s in approved_flags["source"]]
    blocked_keywords = approved_flags["topic"]
    if blocked_sources or blocked_keywords:
        filtered = []
        for a in top_articles:
            src = a.get("source", "").lower()
            if any(bs in src or src in bs for bs in blocked_sources):
                continue
            title_summary = (a["title"] + " " + a.get("summary", "")).lower()
            if any(kw in title_summary for kw in blocked_keywords):
                continue
            filtered.append(a)
        top_articles = filtered

    if not top_articles:
        raise ValueError("No articles could be fetched. The existing preview was left unchanged.")

    categories = defaultdict(list)
    for article in top_articles:
        cat_label, cat_key = categorize(article["title"])
        article["_cat_label"] = cat_label
        article["_cat_key"] = cat_key
        categories[cat_label].append(article)

    sections, hero = build_sections_structure(categories, CATEGORY_ORDER)

    # Live banner/support settings are read inside build_email/get_whats_new.
    # Today's daily hadith (editable on the config page) is included too; the
    # preview stays without spotlight / friday. The User Notification reminder is
    # rendered as a default-preferences subscriber would see it, so admins can
    # preview it before it rides along on real issues.
    preview_html = build_email(
        sections, date_str, get_daily_hadith(),
        preview_mode=True,
        hero=hero,
        spotlight=None,
        whats_new=get_whats_new(),
        user_notification=get_user_notification(is_default=True),
        friday=None,
    )

    with open(PREVIEW_PATH, "w", encoding="utf-8") as f:
        f.write(preview_html)

    secs = max(0.1, round(time.time() - started, 1))
    _set_status("done", f"Preview updated ({len(preview_html)} bytes, {secs}s)")
    print(f"Preview saved: {PREVIEW_PATH} ({len(preview_html)} bytes, emoji-free)")
    return PREVIEW_PATH, len(preview_html)


if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        _set_status("error", str(e))
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)