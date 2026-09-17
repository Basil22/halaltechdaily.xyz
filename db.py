import sqlite3
import os
from config import DB_PATH


def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def source_name_to_key(name):
    """Canonical preference key for a source name.
    Single source of truth for key generation — keep the JS sourceKey()
    in templates/preferences.html in sync with this.
    e.g. 'Hacker News' -> 'hacker_news', 'Foo & Bar' -> 'foo_and_bar'."""
    key = name.lower().replace(" ", "_").replace("-", "_").replace("&", "and")
    while "__" in key:
        key = key.replace("__", "_")
    return key


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS admin_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'viewer',
            created_at INTEGER NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS subscribers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            name TEXT,
            token TEXT NOT NULL,
            region TEXT DEFAULT 'South Asia',
            confirmed INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL,
            confirmed_at INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS subscriber_preferences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            preference_type TEXT NOT NULL DEFAULT 'topic',
            preference_key TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, preference_type, preference_key)
        )
    """)
    # Migration: add status + reviewed_at to custom_sources if missing
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT DEFAULT 'rss',
            enabled INTEGER DEFAULT 1,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    # Add columns to existing table (SQLite supports ADD COLUMN)
    try:
        conn.execute("ALTER TABLE custom_sources ADD COLUMN status TEXT DEFAULT 'approved'")
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE custom_sources ADD COLUMN reviewed_at INTEGER")
    except Exception:
        pass
    # Set existing sources to 'approved' (they were added before the approval workflow)
    conn.execute("UPDATE custom_sources SET status = 'approved' WHERE status IS NULL OR status = ''")
    # Create newsletter archive table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS newsletter_archive (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL UNIQUE,
            html_content TEXT NOT NULL,
            article_count INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
    """)
    # Create unified sources table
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
    conn.commit()
    conn.close()
    migrate_community_preference_keys()


def migrate_community_preference_keys():
    """One-time (idempotent) migration: strip the legacy 'community_' prefix from
    source preference keys so they match the canonical source_name_to_key() format.
    The old frontend saved community-source toggles as 'community_<key>', but the
    pipeline filters by '<key>', so those toggles had no effect. Only touching keys
    that map to an approved community source avoids corrupting unrelated prefs."""
    conn = get_db()
    community_keys = {
        source_name_to_key(r["source_name"])
        for r in conn.execute(
            "SELECT DISTINCT source_name FROM custom_sources WHERE status = 'approved'"
        ).fetchall()
    }
    rows = conn.execute(
        "SELECT id, subscriber_id, preference_key, enabled FROM subscriber_preferences "
        "WHERE preference_type = 'source'"
    ).fetchall()
    migrated = 0
    for r in rows:
        key = r["preference_key"]
        if not key.startswith("community_"):
            continue
        base_key = key[len("community_"):]
        if base_key not in community_keys:
            continue
        # Community toggle wins over any pre-existing plain-key row (INSERT OR REPLACE)
        conn.execute(
            "INSERT OR REPLACE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) "
            "VALUES (?, 'source', ?, ?)",
            (r["subscriber_id"], base_key, r["enabled"])
        )
        conn.execute("DELETE FROM subscriber_preferences WHERE id = ?", (r["id"],))
        migrated += 1
    conn.commit()
    conn.close()
    return migrated


def get_confirmed_subscribers():
    conn = get_db()
    rows = conn.execute("SELECT email FROM subscribers WHERE confirmed = 1").fetchall()
    conn.close()
    return [r["email"] for r in rows]


def get_subscriber_count():
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) as c FROM subscribers WHERE confirmed = 1").fetchone()["c"]
    conn.close()
    return count


def get_subscriber_region_counts():
    """Return dict of {region: count} for confirmed subscribers."""
    conn = get_db()
    rows = conn.execute(
        "SELECT region, COUNT(*) as c FROM subscribers WHERE confirmed = 1 GROUP BY region ORDER BY c DESC"
    ).fetchall()
    conn.close()
    return {r["region"]: r["c"] for r in rows}


def get_all_subscribers():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, email, region, confirmed, created_at, confirmed_at FROM subscribers ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return rows


def insert_subscriber(email, token, region="South Asia"):
    conn = get_db()
    conn.execute(
        "INSERT INTO subscribers (email, token, region, confirmed, created_at) VALUES (?, ?, ?, 0, ?)",
        (email, token, region, int(__import__("time").time()))
    )
    conn.commit()
    conn.close()

    # Run migrations
    migrate_friday_preference()


def get_subscriber_by_email(email):
    conn = get_db()
    row = conn.execute("SELECT * FROM subscribers WHERE email = ?", (email,)).fetchone()
    conn.close()
    return row


def confirm_subscriber(token):
    conn = get_db()
    row = conn.execute(
        "UPDATE subscribers SET confirmed = 1, confirmed_at = ? WHERE token = ? AND confirmed = 0",
        (int(__import__("time").time()), token)
    ).rowcount
    conn.commit()
    conn.close()
    return row


def delete_subscriber(email):
    conn = get_db()
    conn.execute("DELETE FROM subscribers WHERE email = ?", (email,))
    conn.commit()
    conn.close()


# ── Preference helpers ──────────────────────────────────────────────

DEFAULT_TOPICS = ["tech", "startups", "devtools", "security", "bigtech", "cloud", "general", "spotlight", "hadith", "friday"]

# Faith-based topics: new subscribers default them OFF (opt-in only).
MUSLIM_TOPICS = {"spotlight", "hadith", "friday"}

DEFAULT_SOURCES = [
    "hacker_news", "techcrunch", "ars_technica", "lobsters", "inc42",
    "the_verge", "wired", "rest_of_world", "muslim_tech_wire", "fintechnews_me"
]

def get_preferences(subscriber_id):
    """Return dict of {type: {key: enabled_bool}} for a subscriber."""
    conn = get_db()
    rows = conn.execute(
        "SELECT preference_type, preference_key, enabled FROM subscriber_preferences WHERE subscriber_id = ?",
        (subscriber_id,)
    ).fetchall()
    conn.close()
    prefs = {}
    for r in rows:
        t = r["preference_type"]
        if t not in prefs:
            prefs[t] = {}
        prefs[t][r["preference_key"]] = bool(r["enabled"])
    return prefs


def set_default_preferences(subscriber_id):
    """Set default topics + sources for a NEW subscriber (opt-in only).
    Muslim topics (spotlight/hadith/friday) default OFF — subscribers opt in
    via the preferences page. All other topics and all sources default ON."""
    conn = get_db()
    for key in DEFAULT_TOPICS:
        enabled = 0 if key in MUSLIM_TOPICS else 1
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'topic', ?, ?)",
            (subscriber_id, key, enabled)
        )
    # Sources come from the DB — all active sources (default + approved community)
    # Use get_source_key_map() which returns {name: key} for all active sources
    source_key_map = get_source_key_map()
    for key in source_key_map.values():
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 1)",
            (subscriber_id, key)
        )
    conn.commit()
    conn.close()


def migrate_friday_preference():
    """One-time migration: enable 'friday' topic for all existing subscribers."""
    conn = get_db()
    # Get all confirmed subscriber IDs
    subs = conn.execute("SELECT id FROM subscribers WHERE confirmed = 1").fetchall()
    count = 0
    for sub in subs:
        # Check if they already have a friday preference set
        existing = conn.execute(
            "SELECT 1 FROM subscriber_preferences WHERE subscriber_id = ? AND preference_type = 'topic' AND preference_key = 'friday'",
            (sub["id"],)
        ).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'topic', 'friday', 1)",
                (sub["id"],)
            )
            count += 1
    conn.commit()
    conn.close()
    if count > 0:
        print(f"  ✓ Migrated {count} subscribers: added 'friday' topic preference (enabled)")


def get_subscriber_token(subscriber_id):
    conn = get_db()
    row = conn.execute("SELECT token FROM subscribers WHERE id = ?", (subscriber_id,)).fetchone()
    conn.close()
    return row["token"] if row else None


def update_preference(subscriber_id, pref_type, key, enabled):
    """Update a single preference."""
    conn = get_db()
    conn.execute(
        "INSERT OR REPLACE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, ?, ?, ?)",
        (subscriber_id, pref_type, key, 1 if enabled else 0)
    )
    conn.commit()
    conn.close()


# ── Custom source helpers ───────────────────────────────────────────

def add_custom_source(subscriber_id, source_name, source_url, source_type="rss"):
    """Add a custom source for a subscriber. Goes to pending for admin approval first.
    Returns (key, was_new) where was_new is True if this is a newly submitted source."""
    conn = get_db()
    # Store in a simple custom_sources table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT DEFAULT 'rss',
            enabled INTEGER DEFAULT 1,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    # Check if this URL already exists as a community source (approved by admin)
    existing_community = conn.execute(
        "SELECT id FROM custom_sources WHERE source_url = ? AND status = 'approved'",
        (source_url,)
    ).fetchone()
    if existing_community:
        # Already an approved community source — just add preference for this subscriber
        key = source_name_to_key(source_name)
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 0)",
            (subscriber_id, key)
        )
        conn.commit()
        conn.close()
        return key, False, "already_community"

    # Check if this subscriber already added this URL
    existing = conn.execute(
        "SELECT id, status FROM custom_sources WHERE subscriber_id = ? AND source_url = ?",
        (subscriber_id, source_url)
    ).fetchone()
    if existing:
        conn.close()
        key = source_name_to_key(source_name)
        return key, False, "already_added"

    # Check if this URL is already pending from another subscriber (prevent duplicate requests)
    existing_pending = conn.execute(
        "SELECT id FROM custom_sources WHERE source_url = ? AND status = 'pending' AND subscriber_id != ?",
        (source_url, subscriber_id)
    ).fetchone()
    if existing_pending:
        # Same URL already pending from another user — don't create duplicate request
        key = source_name_to_key(source_name)
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 0)",
            (subscriber_id, key)
        )
        conn.commit()
        conn.close()
        return key, False, "pending_other"

    # Insert as pending
    conn.execute(
        "INSERT INTO custom_sources (subscriber_id, source_name, source_url, source_type, enabled, status, created_at) VALUES (?, ?, ?, ?, 1, 'pending', ?)",
        (subscriber_id, source_name, source_url, source_type, int(__import__("time").time()))
    )
    conn.commit()
    # Add as a source preference for the submitter (enabled for them since they added it)
    key = source_name_to_key(source_name)
    conn.execute(
        "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 1)",
        (subscriber_id, key)
    )
    conn.commit()
    conn.close()
    return key, True, "new"


def get_custom_sources(subscriber_id):
    """Get all custom sources for a subscriber."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT DEFAULT 'rss',
            enabled INTEGER DEFAULT 1,
            created_at INTEGER NOT NULL,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    rows = conn.execute(
        "SELECT source_name, source_url, source_type FROM custom_sources WHERE subscriber_id = ? AND enabled = 1",
        (subscriber_id,)
    ).fetchall()
    conn.close()
    return [{"name": r["source_name"], "url": r["source_url"], "type": r["source_type"]} for r in rows]


def get_community_sources():
    """Get all approved community sources. Returns list of dicts with unique URLs."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT DEFAULT 'rss',
            enabled INTEGER DEFAULT 1,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    rows = conn.execute("""
        SELECT source_name, source_url, source_type, MIN(id) as id, MIN(created_at) as created_at
        FROM custom_sources
        WHERE status = 'approved'
        GROUP BY source_url
        ORDER BY created_at DESC
    """).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        if not d.get('source_name') or not d['source_name'].strip():
            d['source_name'] = d['source_url']
        result.append(d)
    return result


def get_pending_community_sources():
    """Get all pending community sources for admin review. Returns list of dicts."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT DEFAULT 'rss',
            enabled INTEGER DEFAULT 1,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    rows = conn.execute("""
        SELECT cs.id, cs.source_name, cs.source_url, cs.source_type, cs.created_at,
               s.email as subscriber_email
        FROM custom_sources cs
        JOIN subscribers s ON cs.subscriber_id = s.id
        WHERE cs.status = 'pending'
        ORDER BY cs.created_at ASC
    """).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        if not d.get('source_name') or not d['source_name'].strip():
            d['source_name'] = d['source_url']
        result.append(d)
    return result


def review_community_source(source_id, action):
    """Approve or reject a community source. action: 'approved' or 'rejected'.
    When approved, also adds to newsletter_sources table for pipeline fetching."""
    conn = get_db()
    conn.execute(
        "UPDATE custom_sources SET status = ?, reviewed_at = ? WHERE id = ?",
        (action, int(__import__("time").time()), source_id)
    )

    # If approved, add to newsletter_sources for pipeline fetching
    if action == "approved":
        row = conn.execute(
            "SELECT source_name, source_url, source_type, subscriber_id FROM custom_sources WHERE id = ?",
            (source_id,)
        ).fetchone()
        if row:
            now = int(__import__("time").time())
            conn.execute(
                """INSERT OR IGNORE INTO newsletter_sources
                   (name, url, source_type, fetch_limit, is_community, status,
                    added_by_subscriber_id, created_at)
                   VALUES (?, ?, ?, ?, 1, 'active', ?, ?)""",
                (row["source_name"], row["source_url"], row["source_type"], 8,
                 row["subscriber_id"], now)
            )

    conn.commit()
    conn.close()


def get_subscriber_community_sources(subscriber_id):
    """Get all approved community sources with this subscriber's enabled status.
    Returns list of dicts: {name, url, type, enabled}
    Enabled is computed in Python via source_name_to_key() so it always matches
    the preference keys the pipeline filters on."""
    conn = get_db()
    rows = conn.execute("""
        SELECT DISTINCT cs.source_name, cs.source_url, cs.source_type
        FROM custom_sources cs
        WHERE cs.status = 'approved'
        GROUP BY cs.source_url
        ORDER BY cs.source_name
    """).fetchall()
    source_prefs = {}
    for r in conn.execute(
        "SELECT preference_key, enabled FROM subscriber_preferences "
        "WHERE subscriber_id = ? AND preference_type = 'source'",
        (subscriber_id,)
    ).fetchall():
        source_prefs[r["preference_key"]] = bool(r["enabled"])
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        # If source_name is empty, use the URL as display name
        if not d.get('source_name') or not d['source_name'].strip():
            d['source_name'] = d['source_url']
        d['enabled'] = source_prefs.get(source_name_to_key(d['source_name']), False)
        result.append(d)
    return result


# ── Flagged items (community flagging) ──────────────────────────────

def init_flagged_items_table():
    """Create the flagged_items table if it doesn't exist."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS flagged_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_email TEXT NOT NULL,
            flag_type TEXT NOT NULL CHECK(flag_type IN ('source', 'topic')),
            flag_value TEXT NOT NULL,
            reason TEXT,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER
        )
    """)
    conn.commit()
    conn.close()


def add_flagged_item(subscriber_email, flag_type, flag_value, reason=""):
    """Add a new flag submission. Returns the row id."""
    conn = get_db()
    conn.execute(
        "INSERT INTO flagged_items (subscriber_email, flag_type, flag_value, reason, status, created_at) VALUES (?, ?, ?, ?, 'pending', ?)",
        (subscriber_email.strip().lower(), flag_type, flag_value.strip().lower(), reason.strip(), int(__import__("time").time()))
    )
    conn.commit()
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return row_id


def get_flagged_items(status=None):
    """Get flagged items, optionally filtered by status. Returns list of dicts."""
    conn = get_db()
    if status:
        rows = conn.execute(
            "SELECT * FROM flagged_items WHERE status = ? ORDER BY created_at DESC",
            (status,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM flagged_items ORDER BY created_at DESC"
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def review_flagged_item(flag_id, new_status):
    """Approve or reject a flagged item."""
    conn = get_db()
    conn.execute(
        "UPDATE flagged_items SET status = ?, reviewed_at = ? WHERE id = ?",
        (new_status, int(__import__("time").time()), flag_id)
    )
    conn.commit()
    conn.close()


def get_approved_flags():
    """Get all approved flag values, grouped by type. Returns {'source': [...], 'topic': [...]}.
    Also returns the full custom_sources rows for the admin sources page."""
    conn = get_db()
    rows = conn.execute(
        "SELECT flag_type, flag_value FROM flagged_items WHERE status = 'approved'"
    ).fetchall()
    conn.close()
    result = {"source": [], "topic": []}
    for r in rows:
        result[r["flag_type"]].append(r["flag_value"])
    return result


def get_all_custom_sources():
    """Get ALL custom sources across all subscribers (for admin). Returns list of dicts with subscriber email."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_type TEXT DEFAULT 'rss',
            enabled INTEGER DEFAULT 1,
            status TEXT DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    rows = conn.execute("""
        SELECT cs.id, cs.source_name, cs.source_url, cs.source_type, cs.enabled, cs.created_at,
               cs.status,
               s.email as subscriber_email
        FROM custom_sources cs
        JOIN subscribers s ON cs.subscriber_id = s.id
        ORDER BY cs.created_at DESC
    """).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        if not d.get('source_name') or not d['source_name'].strip():
            d['source_name'] = d['source_url']
        result.append(d)
    return result


# ── Newsletter Archive ───────────────────────────────────────────────

def save_newsletter_to_archive(date_str, html_content, article_count=0):
    """Save a newsletter edition to the archive. Replaces if date already exists."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS newsletter_archive (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL UNIQUE,
            html_content TEXT NOT NULL,
            article_count INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
    """)
    conn.execute(
        "INSERT OR REPLACE INTO newsletter_archive (date, html_content, article_count, created_at) VALUES (?, ?, ?, ?)",
        (date_str, html_content, article_count, int(__import__("time").time()))
    )
    conn.commit()
    conn.close()


def get_archive_newsletters():
    """Get all archived newsletters, newest first. Returns list of dicts."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS newsletter_archive (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL UNIQUE,
            html_content TEXT NOT NULL,
            article_count INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
    """)
    rows = conn.execute(
        "SELECT id, date, article_count, created_at FROM newsletter_archive ORDER BY date DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_archived_newsletter(date_str):
    """Get a specific archived newsletter by date. Returns dict or None."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS newsletter_archive (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL UNIQUE,
            html_content TEXT NOT NULL,
            article_count INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
    """)
    row = conn.execute(
        "SELECT id, date, html_content, article_count, created_at FROM newsletter_archive WHERE date = ?",
        (date_str,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# ── Region & Timezone Mapping ──────────────────────────────────────────

REGIONS = [
    "South Asia",
    "Middle East",
    "UK & Ireland",
    "Europe",
    "Africa",
    "North America",
    "Latin America",
    "East Asia",
    "Southeast Asia",
    "Oceania",
]

REGION_TIMEZONES = {
    "South Asia": "Asia/Kolkata",
    "Middle East": "Asia/Dubai",
    "UK & Ireland": "Europe/London",
    "Europe": "Europe/Berlin",
    "Africa": "Africa/Lagos",
    "North America": "America/New_York",
    "Latin America": "America/Sao_Paulo",
    "East Asia": "Asia/Tokyo",
    "Southeast Asia": "Asia/Singapore",
    "Oceania": "Australia/Sydney",
}

REGION_UTC_OFFSETS = {
    "South Asia": 5.5,
    "Middle East": 4.0,
    "UK & Ireland": 0.0,
    "Europe": 1.0,
    "Africa": 1.0,
    "North America": -5.0,
    "Latin America": -3.0,
    "East Asia": 9.0,
    "Southeast Asia": 8.0,
    "Oceania": 10.0,
}


def get_subscribers_by_region(region):
    """Get all confirmed subscribers in a given region."""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM subscribers WHERE confirmed = 1 AND region = ? ORDER BY created_at",
        (region,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_subscriber_region(email, region):
    """Update a subscriber's region."""
    conn = get_db()
    conn.execute("UPDATE subscribers SET region = ? WHERE email = ?", (region, email))
    conn.commit()
    conn.close()


def get_regions_for_current_hour():
    """Return list of regions where it's currently 8:30 AM (±30 min window)."""
    from datetime import datetime, timezone, timedelta
    now_utc = datetime.now(timezone.utc)
    current_utc_hour = now_utc.hour + now_utc.minute / 60.0

    matching = []
    for region, offset in REGION_UTC_OFFSETS.items():
        local_hour = (current_utc_hour + offset) % 24
        # 8:30 AM ± 30 min window = 8.0 to 9.0
        if 8.0 <= local_hour < 9.0:
            matching.append(region)
    return matching


# ── Newsletter Send Tracking ──────────────────────────────────────────

def init_newsletter_sends_table():
    """Create the newsletter_sends table if it doesn't exist."""
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS newsletter_sends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL,
            region TEXT NOT NULL,
            date TEXT NOT NULL,
            sent_at INTEGER NOT NULL,
            status TEXT DEFAULT 'sent' CHECK(status IN ('sent', 'failed', 'bounced')),
            error_message TEXT,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    conn.close()


def log_newsletter_send(subscriber_id, region, date_str, status='sent', error_message=None):
    """Log a newsletter send attempt for a subscriber."""
    conn = get_db()
    conn.execute(
        "INSERT INTO newsletter_sends (subscriber_id, region, date, sent_at, status, error_message) VALUES (?, ?, ?, ?, ?, ?)",
        (subscriber_id, region, date_str, int(__import__("time").time()), status, error_message)
    )
    conn.commit()
    conn.close()


def get_newsletter_send_report(date_str=None):
    """Get send report for a specific date. Returns dict with sent/failed/bounced counts and details."""
    if not date_str:
        from datetime import datetime
        date_str = datetime.now().strftime("%Y-%m-%d")

    conn = get_db()
    # Get all confirmed subscribers with their region
    subs = conn.execute(
        "SELECT id, email, region FROM subscribers WHERE confirmed = 1"
    ).fetchall()

    # Get send records for the date
    sends = conn.execute(
        "SELECT subscriber_id, status, error_message FROM newsletter_sends WHERE date = ?",
        (date_str,)
    ).fetchall()
    conn.close()

    sent_ids = set(s["subscriber_id"] for s in sends if s["status"] == "sent")
    failed_ids = set(s["subscriber_id"] for s in sends if s["status"] == "failed")

    report = {
        "date": date_str,
        "total_subscribers": len(subs),
        "sent": [],
        "failed": [],
        "not_sent": [],
    }

    for sub in subs:
        sub_dict = {"email": sub["email"], "region": sub["region"], "id": sub["id"]}
        if sub["id"] in sent_ids:
            report["sent"].append(sub_dict)
        elif sub["id"] in failed_ids:
            # Find the error message
            error = next((s["error_message"] for s in sends if s["subscriber_id"] == sub["id"] and s["status"] == "failed"), None)
            sub_dict["error"] = error
            report["failed"].append(sub_dict)
        else:
            report["not_sent"].append(sub_dict)

    return report


# ── Unified Source Management (newsletter_sources table) ─────────────

def init_newsletter_sources_table():
    """Create the newsletter_sources table if it doesn't exist."""
    conn = get_db()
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
    conn.commit()
    conn.close()


def get_all_active_sources():
    """Get all active sources (default + approved community).
    Returns list of dicts: {id, name, url, source_type, fetch_limit, is_community}"""
    conn = get_db()
    rows = conn.execute("""
        SELECT id, name, url, source_type, fetch_limit, is_community
        FROM newsletter_sources
        WHERE status = 'active'
        ORDER BY is_community ASC, id ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_source_by_name(name):
    """Get a source by name. Returns dict or None."""
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM newsletter_sources WHERE name = ?", (name,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def add_newsletter_source(name, url, source_type="rss", fetch_limit=10,
                          is_community=False, added_by_subscriber_id=None):
    """Add a new source to newsletter_sources. Returns the new row id."""
    conn = get_db()
    now = int(__import__("time").time())
    conn.execute(
        """INSERT INTO newsletter_sources
           (name, url, source_type, fetch_limit, is_community, status,
            added_by_subscriber_id, created_at)
           VALUES (?, ?, ?, ?, ?, 'active', ?, ?)""",
        (name, url, source_type, fetch_limit, 1 if is_community else 0,
         added_by_subscriber_id, now)
    )
    conn.commit()
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return row_id


def disable_source(source_id):
    """Disable a source (soft delete). status='disabled'."""
    conn = get_db()
    conn.execute(
        "UPDATE newsletter_sources SET status = 'disabled' WHERE id = ?",
        (source_id,)
    )
    conn.commit()
    conn.close()


def enable_source(source_id):
    """Re-enable a disabled source."""
    conn = get_db()
    conn.execute(
        "UPDATE newsletter_sources SET status = 'active' WHERE id = ?",
        (source_id,)
    )
    conn.commit()
    conn.close()


def get_source_key_map():
    """Return dict mapping source name → preference key for subscriber_preferences.
    e.g. {'Hacker News': 'hacker_news', 'TechCrunch': 'techcrunch', ...}"""
    sources = get_all_active_sources()
    m = {}
    for s in sources:
        m[s["name"]] = source_name_to_key(s["name"])
    return m


def get_default_source_keys():
    """Return list of preference keys for all active default (non-community) sources."""
    conn = get_db()
    rows = conn.execute("""
        SELECT name FROM newsletter_sources
        WHERE status = 'active' AND is_community = 0
    """).fetchall()
    conn.close()
    return [source_name_to_key(r["name"]) for r in rows]


def get_all_sources():
    """Get all sources (active + disabled) for admin page.
    Returns list of dicts: {id, name, url, source_type, fetch_limit, is_community, status}"""
    conn = get_db()
    rows = conn.execute("""
        SELECT id, name, url, source_type, fetch_limit, is_community, status
        FROM newsletter_sources
        ORDER BY is_community ASC, status ASC, id ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def admin_add_source(name, url, source_type="rss", fetch_limit=10):
    """Add a new source from the admin page. Returns the new row id."""
    conn = get_db()
    now = int(__import__("time").time())
    conn.execute(
        """INSERT INTO newsletter_sources
           (name, url, source_type, fetch_limit, is_community, status, created_at)
           VALUES (?, ?, ?, ?, 0, 'active', ?)""",
        (name, url, source_type, fetch_limit, now)
    )
    conn.commit()
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return row_id


# ── Admin Users CRUD ──────────────────────────────────────────────

def create_admin_user(username: str, password_hash: str, role: str = "viewer") -> int:
    """Create a new admin user. Returns the new row id."""
    conn = get_db()
    now = int(__import__("time").time())
    conn.execute(
        "INSERT INTO admin_users (username, password_hash, role, created_at, is_active) VALUES (?, ?, ?, ?, 1)",
        (username, password_hash, role, now),
    )
    conn.commit()
    row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return row_id


def get_admin_by_username(username: str):
    """Get an admin user by username. Returns dict or None."""
    conn = get_db()
    row = conn.execute(
        "SELECT id, username, password_hash, role, created_at, is_active FROM admin_users WHERE username = ?",
        (username,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_admins():
    """Get all admin users. Returns list of dicts."""
    conn = get_db()
    rows = conn.execute(
        "SELECT id, username, role, created_at, is_active FROM admin_users ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_admin_user(admin_id: int) -> bool:
    """Delete an admin user by id. Returns True if deleted."""
    conn = get_db()
    conn.execute("DELETE FROM admin_users WHERE id = ?", (admin_id,))
    conn.commit()
    conn.close()
    return True

