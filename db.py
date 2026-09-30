import sqlite3
import os
import secrets
import time
from config import DB_PATH


def get_db():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def source_name_to_key(name):
    """Canonical preference key for a source name.
    Single source of truth for key generation. The preferences page derives
    its checkboxes from get_all_active_sources() using this function.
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
            frequency TEXT DEFAULT 'daily',
            confirmed INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL,
            confirmed_at INTEGER
        )
    """)
    # Migration: add frequency column to existing subscribers (default = daily)
    try:
        conn.execute("ALTER TABLE subscribers ADD COLUMN frequency TEXT DEFAULT 'daily'")
        conn.execute("UPDATE subscribers SET frequency = 'daily' WHERE frequency IS NULL")
    except Exception:
        pass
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
            status TEXT DEFAULT 'active' CHECK(status IN ('active', 'disabled', 'pending')),
            added_by_subscriber_id INTEGER,
            created_at INTEGER NOT NULL,
            FOREIGN KEY (added_by_subscriber_id) REFERENCES subscribers(id) ON DELETE SET NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rate_limits (
            key TEXT PRIMARY KEY,
            count INTEGER NOT NULL DEFAULT 0,
            window_end INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT,
            category TEXT NOT NULL DEFAULT 'other'
                CHECK(category IN ('bug', 'broken_link', 'content_issue', 'suggestion', 'other')),
            message TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new'
                CHECK(status IN ('new', 'read', 'resolved', 'rejected')),
            created_at INTEGER NOT NULL,
            reviewed_at INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS support_qr_tokens (
            token TEXT PRIMARY KEY,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        )
    """)
    # Create site_settings table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS site_settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    # Create hadiths table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS hadiths (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            author TEXT,
            reference TEXT,
            created_at INTEGER NOT NULL
        )
    """)
    # Migration: make sure older DBs also have the reference column
    try:
        conn.execute("ALTER TABLE hadiths ADD COLUMN reference TEXT")
    except Exception:
        pass

    conn.commit()
    conn.close()
    migrate_newsletter_sources_schema()
    migrate_community_preference_keys()
    heal_blank_subscriber_tokens()
    seed_default_settings()
    seed_default_hadiths()


# Defaults for configurable email/site content. Seeded with INSERT OR IGNORE so
# an existing value (e.g. set from the config page) is never overwritten. These
# mirror the content that used to be hardcoded in pipeline.py/email_design.py.
DEFAULT_SETTINGS = {
    "banner_active": "1",
    "banner_title": "What's New",
    "banner_message": "We've added dark mode to the website. There's also a new feedback "
                      "section — if you run into any issue, use the new 'Report issue' "
                      "button in the email footer.",
    "banner_link": "https://halaltechdaily.xyz/feedback",
    "banner_link_text": "Send feedback →",
    "banner_expiry": "2026-09-26",
    "banner_color": "plum",
    "support_enabled": "1",
    "support_heading": "Keep it free",
    "support_text": "If this brings you benefit, consider supporting us.",
    "support_button_text": "Support us",
}


def seed_default_settings():
    """Seed the configurable content defaults (idempotent, non-destructive)."""
    conn = get_db()
    for key, value in DEFAULT_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO site_settings (key, value) VALUES (?, ?)",
            (key, value)
        )
    conn.commit()
    conn.close()


def seed_default_hadiths():
    """Seed the hadiths table from the bundled list the first time (idempotent).
    After this, hadiths are managed entirely from the config page (DB-backed)."""
    from data.hadiths import HADITHS
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM hadiths").fetchone()[0]
    if count == 0:
        now = int(time.time())
        for h in HADITHS:
            conn.execute(
                "INSERT INTO hadiths (content, author, reference, created_at) VALUES (?, ?, ?, ?)",
                (h.get("text", ""), h.get("source", ""), h.get("ref", ""), now)
            )
        print(f"  ✓ Seeded {len(HADITHS)} default hadiths")
    # Backfill references for bundled hadiths seeded before the reference column
    # existed. Idempotent and never overwrites a manually-entered value.
    for h in HADITHS:
        if h.get("ref"):
            conn.execute(
                "UPDATE hadiths SET reference = ? WHERE content = ? AND (reference IS NULL OR reference = '')",
                (h["ref"], h.get("text", ""))
            )
    conn.commit()
    conn.close()


def migrate_newsletter_sources_schema():
    """One-time (idempotent) migration: drop the legacy `is_community` column
    from newsletter_sources. SQLite can't drop a column, so this rebuilds the
    table. Sources added by subscribers are tracked via `added_by_subscriber_id`
    instead of a community flag."""
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(newsletter_sources)").fetchall()]
    if "is_community" in cols:
        conn.execute("""
            CREATE TABLE newsletter_sources_migrated (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                url TEXT,
                source_type TEXT DEFAULT 'rss' CHECK(source_type IN ('rss', 'hn', 'api')),
                fetch_limit INTEGER DEFAULT 6,
                status TEXT DEFAULT 'active' CHECK(status IN ('active', 'disabled', 'pending')),
                added_by_subscriber_id INTEGER,
                created_at INTEGER NOT NULL,
                FOREIGN KEY (added_by_subscriber_id) REFERENCES subscribers(id) ON DELETE SET NULL
            )
        """)
        conn.execute("""
            INSERT INTO newsletter_sources_migrated
                (id, name, url, source_type, fetch_limit, status, added_by_subscriber_id, created_at)
            SELECT id, name, url, source_type, fetch_limit, status, added_by_subscriber_id, created_at
            FROM newsletter_sources
        """)
        conn.execute("DROP TABLE newsletter_sources")
        conn.execute("ALTER TABLE newsletter_sources_migrated RENAME TO newsletter_sources")
        conn.commit()
        print("  ✓ Migrated newsletter_sources: dropped is_community column")
    conn.close()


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


def get_unconfirmed_count():
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) as c FROM subscribers WHERE confirmed = 0").fetchone()["c"]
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


def insert_subscriber(email, token, region="South Asia", frequency="daily"):
    conn = get_db()
    conn.execute(
        "INSERT INTO subscribers (email, token, region, frequency, confirmed, created_at) VALUES (?, ?, ?, ?, 0, ?)",
        (email, token, region, frequency, int(__import__("time").time()))
    )
    conn.commit()
    conn.close()

    # Run migrations
    # NOTE: heal_blank_subscriber_tokens() is deliberately not run here.
    # insert_subscriber always stores a non-empty token, so a blank can never
    # originate from a signup; calling it per-request would add a full-table
    # scan and an extra write transaction to every subscribe, competing with
    # the scheduled send for the SQLite write lock. It runs at boot instead.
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


def delete_subscriber_by_token(token):
    """Delete a confirmed subscriber by their secret token.

    Returns the number of rows deleted (0 = invalid/already-used token).
    Used by the token-only unsubscribe flow so an email address alone can
    never remove a subscription.
    """
    if not token:
        return 0
    conn = get_db()
    rowcount = conn.execute(
        "DELETE FROM subscribers WHERE token = ? AND confirmed = 1", (token,)
    ).rowcount
    conn.commit()
    conn.close()
    return rowcount


def rate_limit_check(key, limit, window_seconds):
    """Consume one unit for a rate-limit key; return True if the request
    should be BLOCKED (count exceeded).

    Keys are stored in the shared SQLite DB so the limit holds across all
    gunicorn workers. A window is keyed by an absolute expiry; expired rows
    roll over to a fresh window.
    """
    now = int(time.time())
    conn = get_db()
    try:
        conn.execute("DELETE FROM rate_limits WHERE window_end <= ?", (now,))
        row = conn.execute(
            "SELECT count, window_end FROM rate_limits WHERE key = ?", (key,)
        ).fetchone()
        if row and row["window_end"] > now:
            new_count = row["count"] + 1
            if new_count > limit:
                return True
            conn.execute(
                "UPDATE rate_limits SET count = ? WHERE key = ?", (new_count, key)
            )
        else:
            conn.execute(
                "INSERT OR REPLACE INTO rate_limits (key, count, window_end) "
                "VALUES (?, 1, ?)",
                (key, now + int(window_seconds)),
            )
        conn.commit()
        return False
    finally:
        conn.close()


# ── Preference helpers ──────────────────────────────────────────────

DEFAULT_TOPICS = ["tech", "startups", "devtools", "security", "bigtech", "cloud", "general", "spotlight", "hadith", "friday"]

# Faith-based topics: new subscribers default them OFF (opt-in only).
MUSLIM_TOPICS = {"spotlight", "hadith", "friday"}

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
    via the preferences page. All other topics default ON.
    Sources: platform sources (admin-added) default ON; sources added by other
    subscribers default OFF until the subscriber enables them."""
    conn = get_db()
    for key in DEFAULT_TOPICS:
        enabled = 0 if key in MUSLIM_TOPICS else 1
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'topic', ?, ?)",
            (subscriber_id, key, enabled)
        )
    # Sources come from the DB — one unified list. User-added sources (those
    # carrying added_by_subscriber_id) default OFF for everyone else.
    for s in get_all_active_sources():
        key = source_name_to_key(s["name"])
        enabled = 0 if s.get("added_by_subscriber_id") else 1
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, ?)",
            (subscriber_id, key, enabled)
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


def update_subscriber_token(subscriber_id, token):
    """Persist a fresh token for a subscriber. Returns the number of rows updated.

    The rowcount matters: a missing subscriber_id silently updates 0 rows, and
    the caller then embeds a token in an outgoing email that can never
    validate. Returning it lets callers fail loudly instead.
    """
    conn = get_db()
    rowcount = conn.execute(
        "UPDATE subscribers SET token = ? WHERE id = ?", (token, subscriber_id)
    ).rowcount
    conn.commit()
    conn.close()
    return rowcount


def heal_blank_subscriber_tokens():
    """Backfill a stable token for every subscriber whose token is missing.

    A subscriber's token must be stable for the life of the subscription:
    every preferences/unsubscribe link already sitting in their inbox points
    at it. Re-minting a blank token on each newsletter send silently broke all
    of those links, so the backfill happens once here instead.
    """
    conn = get_db()
    rows = conn.execute(
        "SELECT id FROM subscribers WHERE token IS NULL OR TRIM(token) = ''"
    ).fetchall()
    for r in rows:
        conn.execute("UPDATE subscribers SET token = ? WHERE id = ?",
                     (secrets.token_urlsafe(32), r["id"]))
    conn.commit()
    conn.close()
    if rows:
        print(f"  ✓ Healed {len(rows)} subscriber(s) with a missing token")
    return len(rows)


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
        # Already an approved source — enable it for this subscriber
        key = source_name_to_key(source_name)
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 1)",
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
    """Approve or reject a subscriber-submitted source. action: 'approved' or 'rejected'.
    When approved, the source is added to newsletter_sources as active (an
    opt-in preference for every subscriber) so the pipeline can fetch it and
    each subscriber can enable it themselves."""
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
            # 'page' scrapes are fetched through the same RSS path; only 'hn'
            # gets its own fetcher. Normalize so the CHECK constraint holds.
            stype = row["source_type"] if row["source_type"] == "hn" else "rss"
            conn.execute(
                """INSERT OR IGNORE INTO newsletter_sources
                   (name, url, source_type, fetch_limit, status,
                    added_by_subscriber_id, created_at)
                   VALUES (?, ?, ?, ?, 'active', ?, ?)""",
                (row["source_name"], row["source_url"], stype, 8,
                 row["subscriber_id"], now)
            )

    conn.commit()
    conn.close()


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


FREQUENCIES = {"daily", "every_2_days", "weekly", "monthly"}


def update_subscriber_frequency(email, frequency):
    """Update a subscriber's email frequency (cadence)."""
    conn = get_db()
    conn.execute("UPDATE subscribers SET frequency = ? WHERE email = ?", (frequency, email))
    conn.commit()
    conn.close()


def get_regions_for_current_hour():
    """Return list of regions where it's currently 8:30 AM (±30 min window)."""
    from datetime import datetime, timezone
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


def get_last_send(subscriber_id):
    """Unix timestamp of the subscriber's most recent successful send, or None."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT sent_at FROM newsletter_sends WHERE subscriber_id = ? AND status = 'sent' ORDER BY sent_at DESC LIMIT 1",
            (subscriber_id,)
        ).fetchone()
    except Exception:
        # newsletter_sends may not exist until the pipeline's first run.
        row = None
    conn.close()
    return row["sent_at"] if row else None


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

def get_all_active_sources():
    """Get all active sources.
    Returns list of dicts: {id, name, url, source_type, fetch_limit, added_by_subscriber_id}"""
    conn = get_db()
    rows = conn.execute("""
        SELECT id, name, url, source_type, fetch_limit, added_by_subscriber_id
        FROM newsletter_sources
        WHERE status = 'active'
        ORDER BY id ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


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


def delete_source(source_id):
    """Permanently delete a single source."""
    conn = get_db()
    conn.execute("DELETE FROM newsletter_sources WHERE id = ?", (source_id,))
    conn.commit()
    conn.close()


def clear_disabled_sources():
    """Permanently delete every removed (disabled) source. Returns count deleted."""
    conn = get_db()
    cur = conn.execute("DELETE FROM newsletter_sources WHERE status = 'disabled'")
    conn.commit()
    deleted = cur.rowcount
    conn.close()
    return deleted


def get_source_key_map():
    """Return dict mapping source name → preference key for subscriber_preferences.
    e.g. {'Hacker News': 'hacker_news', 'TechCrunch': 'techcrunch', ...}"""
    sources = get_all_active_sources()
    m = {}
    for s in sources:
        m[s["name"]] = source_name_to_key(s["name"])
    return m


def get_all_sources():
    """Get all sources (active + disabled) for admin page.
    Returns list of dicts: {id, name, url, source_type, fetch_limit, added_by_subscriber_id, status}"""
    conn = get_db()
    rows = conn.execute("""
        SELECT id, name, url, source_type, fetch_limit, added_by_subscriber_id, status
        FROM newsletter_sources
        ORDER BY status ASC, id ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def admin_add_source(name, url, source_type="rss", fetch_limit=10):
    """Add a new source from the admin page. Returns the new row id.
    Admin-added sources are platform sources (added_by_subscriber_id is NULL),
    so they default ON for subscribers."""
    conn = get_db()
    now = int(__import__("time").time())
    conn.execute(
        """INSERT INTO newsletter_sources
           (name, url, source_type, fetch_limit, status, created_at)
           VALUES (?, ?, ?, ?, 'active', ?)""",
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


# ── Feedback ─────────────────────────────────────────────────────────

FEEDBACK_CATEGORIES = ("bug", "broken_link", "content_issue", "suggestion", "other")
FEEDBACK_STATUSES = ("new", "read", "resolved", "rejected")


def save_feedback(email: str, category: str, message: str) -> int:
    """Store a feedback submission. Category defaults to 'other' if invalid.
    Email is optional; blank becomes NULL. Returns the new row id."""
    if category not in FEEDBACK_CATEGORIES:
        category = "other"
    message = (message or "").strip()
    now = int(time.time())
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO feedback (email, category, message, status, created_at) "
        "VALUES (?, ?, ?, 'new', ?)",
        (email or None, category, message, now),
    )
    conn.commit()
    row_id = cur.lastrowid
    conn.close()
    return row_id


def get_all_feedback(status=None, limit=200):
    """Return recent feedback rows (newest first), optionally filtered by status.
    Each row: {id, email, category, message, status, created_at, reviewed_at}.
    Ordered by id DESC — id is monotonic, so it stays deterministic even when
    several rows share the same created_at second."""
    conn = get_db()
    if status and status in FEEDBACK_STATUSES:
        rows = conn.execute(
            "SELECT id, email, category, message, status, created_at, reviewed_at "
            "FROM feedback WHERE status = ? ORDER BY id DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, email, category, message, status, created_at, reviewed_at "
            "FROM feedback ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_feedback_counts():
    """Return dict of {status: count} for all feedback rows."""
    conn = get_db()
    rows = conn.execute(
        "SELECT status, COUNT(*) as cnt FROM feedback GROUP BY status"
    ).fetchall()
    conn.close()
    counts = {s: 0 for s in FEEDBACK_STATUSES}
    for r in rows:
        counts[r["status"]] = r["cnt"]
    return counts


def update_feedback_status(feedback_id: int, status: str) -> bool:
    """Set a feedback row's status. Returns True if a row was updated."""
    if status not in FEEDBACK_STATUSES:
        return False
    conn = get_db()
    cur = conn.execute(
        "UPDATE feedback SET status = ?, reviewed_at = ? WHERE id = ?",
        (status, int(time.time()), feedback_id),
    )
    conn.commit()

# ── Site Configuration ──────────────────────────────────────────────

def get_setting(key):
    conn = get_db()
    row = conn.execute("SELECT value FROM site_settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else None


def set_setting(key, value):
    conn = get_db()
    conn.execute(
        "INSERT OR REPLACE INTO site_settings (key, value) VALUES (?, ?)",
        (key, str(value))
    )
    conn.commit()
    conn.close()


def get_hadiths():
    conn = get_db()
    rows = conn.execute("SELECT id, content, author, reference FROM hadiths ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_hadith(content, author, reference=""):
    conn = get_db()
    conn.execute(
        "INSERT INTO hadiths (content, author, reference, created_at) VALUES (?, ?, ?, ?)",
        (content, author, reference or "", int(time.time()))
    )
    conn.commit()
    conn.close()


def edit_hadith(hadith_id, content, author, reference):
    conn = get_db()
    conn.execute(
        "UPDATE hadiths SET content = ?, author = ?, reference = ? WHERE id = ?",
        (content, author, reference or "", hadith_id)
    )
    conn.commit()
    conn.close()


def delete_hadith(hadith_id):
    conn = get_db()
    conn.execute("DELETE FROM hadiths WHERE id = ?", (hadith_id,))
    conn.commit()
    conn.close()


# ── Subscriber Maintenance ───────────────────────────────────────────

def clear_unconfirmed_subscribers(subscriber_id=None):
    conn = get_db()
    if subscriber_id:
        conn.execute("DELETE FROM subscribers WHERE id = ? AND confirmed = 0", (subscriber_id,))
    else:
        conn.execute("DELETE FROM subscribers WHERE confirmed = 0")
    conn.commit()
    conn.close()


# ── Source Management ────────────────────────────────────────────────

def update_source_fetch_limit(source_id, limit):
    # Cap at 20
    limit = min(max(int(limit), 1), 20)
    conn = get_db()
    conn.execute("UPDATE newsletter_sources SET fetch_limit = ? WHERE id = ?", (limit, source_id))
    conn.commit()
    conn.close()


# ── Admin Management ─────────────────────────────────────────────────

def update_admin_user(admin_id, role, is_active):
    conn = get_db()
    conn.execute(
        "UPDATE admin_users SET role = ?, is_active = ? WHERE id = ?",
        (role, 1 if is_active else 0, admin_id)
    )
    conn.commit()
    conn.close()

