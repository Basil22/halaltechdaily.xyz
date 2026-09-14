#!/usr/bin/env python3
"""
One-time migration: Seed newsletter_sources table with the 10 existing hardcoded sources
and migrate approved community sources from custom_sources table.

Run once: python3 seed_sources.py
"""

import sqlite3
import os
import time

DB_PATH = "/home/ec2-user/newsletter/subscribers.db"


def seed():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Make sure table exists
    conn.execute("""
        CREATE TABLE IF NOT EXISTS newsletter_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT,
            source_type TEXT DEFAULT 'rss' CHECK(source_type IN ('rss', 'hn', 'api')),
            fetch_limit INTEGER DEFAULT 6,
            is_community INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active' CHECK(status IN ('active', 'disabled', 'pending')),
            added_by_subscriber_id INTEGER,
            created_at INTEGER NOT NULL,
            FOREIGN KEY (added_by_subscriber_id) REFERENCES subscribers(id) ON DELETE SET NULL
        )
    """)

    now = int(time.time())

    # 1. Seed the 10 default hardcoded sources
    default_sources = [
        # (name, url, type, fetch_limit)
        ("Hacker News", "https://hacker-news.firebaseio.com/v0/topstories.json", "hn", 40),
        ("TechCrunch", "https://techcrunch.com/feed/", "rss", 12),
        ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "rss", 12),
        ("Lobste.rs", "https://lobste.rs/rss", "rss", 12),
        ("Inc42", "https://inc42.com/feed/", "rss", 10),
        ("The Verge", "https://www.theverge.com/rss/index.xml", "rss", 10),
        ("Wired", "https://www.wired.com/feed/rss", "rss", 10),
        ("Rest of World", "https://restofworld.org/feed/", "rss", 8),
        ("Muslim Tech Wire", "https://www.muslimtechwire.com/rss.xml", "rss", 8),
        ("Fintechnews ME", "https://fintechnews.ae/feed/", "rss", 8),
    ]

    for name, url, stype, limit in default_sources:
        existing = conn.execute("SELECT id FROM newsletter_sources WHERE url = ?", (url,)).fetchone()
        if existing:
            print(f"  ⏭️  Already exists: {name}")
            continue
        conn.execute(
            """INSERT INTO newsletter_sources
               (name, url, source_type, fetch_limit, is_community, status, created_at)
               VALUES (?, ?, ?, ?, 0, 'active', ?)""",
            (name, url, stype, limit, now)
        )
        print(f"  ✓ Added default source: {name}")

    conn.commit()

    # 2. Migrate approved community sources (deduped by URL)
    existing_urls = {row[0] for row in conn.execute("SELECT url FROM newsletter_sources WHERE url IS NOT NULL").fetchall()}

    community = conn.execute("""
        SELECT DISTINCT
            cs.source_name,
            cs.source_url,
            COALESCE(cs.source_type, 'rss') as source_type,
            cs.subscriber_id
        FROM custom_sources cs
        WHERE cs.status = 'approved'
        GROUP BY cs.source_url
        ORDER BY cs.created_at ASC
    """).fetchall()

    for row in community:
        url = row["source_url"]
        name = row["source_name"]
        stype = row["source_type"] if row["source_type"] in ("rss", "hn", "api") else "rss"
        sub_id = row["subscriber_id"]

        # Skip if URL already in newsletter_sources
        if url in existing_urls:
            print(f"  ⏭️  Duplicate URL, skipping: {name} — {url}")
            continue

        # Skip test/malformed entries
        if "example.com" in url or "<![CDATA" in name or not name.strip():
            print(f"  ⚠️  Skipping test/malformed: {name} — {url}")
            continue

        conn.execute(
            """INSERT INTO newsletter_sources
               (name, url, source_type, fetch_limit, is_community, status,
                added_by_subscriber_id, created_at)
               VALUES (?, ?, ?, ?, 1, 'active', ?, ?)""",
            (name, url, stype, 6, sub_id, now)
        )
        existing_urls.add(url)
        print(f"  ✓ Added community source: {name} (by subscriber {sub_id})")

    conn.commit()

    # 3. Verify
    total = conn.execute("SELECT COUNT(*) FROM newsletter_sources").fetchone()[0]
    active = conn.execute("SELECT COUNT(*) FROM newsletter_sources WHERE status = 'active'").fetchone()[0]
    community_count = conn.execute("SELECT COUNT(*) FROM newsletter_sources WHERE is_community = 1").fetchone()[0]

    print(f"\n✅ Seeding complete!")
    print(f"   Total rows: {total}")
    print(f"   Active: {active}")
    print(f"   Community: {community_count}")

    print(f"\n📋 All sources:")
    for row in conn.execute(
        "SELECT id, name, source_type, is_community, status FROM newsletter_sources ORDER BY is_community ASC, id ASC"
    ).fetchall():
        tag = "[C]" if row["is_community"] else "[D]"
        print(f"   {row['id']:>2}. {tag} {row['name']} ({row['source_type']}) — {row['status']}")

    conn.close()


if __name__ == "__main__":
    seed()
