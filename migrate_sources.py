#!/usr/bin/env python3
"""
Migration: Create `sources` table and seed with the 10 existing hardcoded sources.
Also adds helper columns for community sources management.

Run once: python3 migrate_sources.py
"""

import sqlite3
import os

DB_PATH = "/home/ec2-user/newsletter/subscribers.db"


def migrate():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # 1. Create the new `sources` table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            source_type TEXT DEFAULT 'rss' CHECK(source_type IN ('rss', 'hn')),
            limit_count INTEGER DEFAULT 8,
            is_community INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active' CHECK(status IN ('active', 'disabled')),
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        )
    """)

    # 2. Seed the 10 existing hardcoded sources
    now = int(__import__("time").time())
    sources = [
        # (name, url, type, limit)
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

    for name, url, stype, limit in sources:
        conn.execute(
            "INSERT OR IGNORE INTO sources (name, url, source_type, limit_count, is_community, status, created_at, updated_at) VALUES (?, ?, ?, ?, 0, 'active', ?, ?)",
            (name, url, stype, limit, now, now)
        )

    # 3. Also migrate approved community custom_sources into the sources table
    #    (deduped by URL — skip if URL already exists)
    existing_urls = {row[0] for row in conn.execute("SELECT url FROM sources").fetchall()}
    community = conn.execute("""
        SELECT DISTINCT source_name, source_url, source_type
        FROM custom_sources
        WHERE status = 'approved'
        GROUP BY source_url
    """).fetchall()

    for row in community:
        url = row["source_url"]
        name = row["source_name"]
        stype = row["source_type"] if row["source_type"] in ("rss", "hn") else "rss"
        if url in existing_urls:
            print(f"  ⚠️  Duplicate URL, skipping: {name} — {url}")
            continue
        # Skip test entries and malformed data
        if "example.com" in url or "<![CDATA" in name:
            print(f"  ⚠️  Skipping test/malformed entry: {name} — {url}")
            continue
        conn.execute(
            "INSERT INTO sources (name, url, source_type, limit_count, is_community, status, created_at, updated_at) VALUES (?, ?, ?, ?, 1, 'active', ?, ?)",
            (name, url, stype, 6, now, now)
        )
        existing_urls.add(url)
        print(f"  ✓ Added community source: {name} — {url}")

    conn.commit()

    # 4. Verify
    count = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
    community_count = conn.execute("SELECT COUNT(*) FROM sources WHERE is_community = 1").fetchone()[0]
    active_count = conn.execute("SELECT COUNT(*) FROM sources WHERE status = 'active'").fetchone()[0]
    print(f"\n✅ Migration complete!")
    print(f"   Total sources: {count}")
    print(f"   Active: {active_count}")
    print(f"   Community: {community_count}")

    # Show all sources
    print(f"\n📋 All sources:")
    for row in conn.execute("SELECT id, name, source_type, is_community, status FROM sources ORDER BY id").fetchall():
        tag = "[C]" if row["is_community"] else "[D]"
        print(f"   {row['id']:>2}. {tag} {row['name']} ({row['source_type']}) — {row['status']}")

    conn.close()


if __name__ == "__main__":
    migrate()
