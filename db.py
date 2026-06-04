import sqlite3
import os
from config import DB_PATH


def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS subscribers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            name TEXT,
            token TEXT NOT NULL,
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
    conn.commit()
    conn.close()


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


def get_all_subscribers():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, email, confirmed, created_at, confirmed_at FROM subscribers ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return rows


def insert_subscriber(email, token):
    conn = get_db()
    conn.execute(
        "INSERT INTO subscribers (email, token, confirmed, created_at) VALUES (?, ?, 0, ?)",
        (email, token, int(__import__("time").time()))
    )
    conn.commit()
    conn.close()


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

DEFAULT_TOPICS = ["tech", "startups", "devtools", "security", "bigtech", "cloud", "general", "spotlight", "hadith"]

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
    """Set all default topics and sources to enabled for a new subscriber."""
    conn = get_db()
    for key in DEFAULT_TOPICS:
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'topic', ?, 1)",
            (subscriber_id, key)
        )
    for key in DEFAULT_SOURCES:
        conn.execute(
            "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 1)",
            (subscriber_id, key)
        )
    conn.commit()
    conn.close()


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
    """Add a custom source for a subscriber. source_type: 'rss' or 'page'."""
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
            created_at INTEGER NOT NULL,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    conn.execute(
        "INSERT OR IGNORE INTO custom_sources (subscriber_id, source_name, source_url, source_type, enabled, created_at) VALUES (?, ?, ?, ?, 1, ?)",
        (subscriber_id, source_name, source_url, source_type, int(__import__("time").time()))
    )
    conn.commit()
    # Also add as a source preference
    key = source_name.lower().replace(" ", "_").replace("-", "_")
    conn.execute(
        "INSERT OR IGNORE INTO subscriber_preferences (subscriber_id, preference_type, preference_key, enabled) VALUES (?, 'source', ?, 1)",
        (subscriber_id, key)
    )
    conn.commit()
    conn.close()
    return key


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
            created_at INTEGER NOT NULL,
            FOREIGN KEY (subscriber_id) REFERENCES subscribers(id) ON DELETE CASCADE,
            UNIQUE(subscriber_id, source_url)
        )
    """)
    rows = conn.execute("""
        SELECT cs.id, cs.source_name, cs.source_url, cs.source_type, cs.enabled, cs.created_at,
               s.email as subscriber_email
        FROM custom_sources cs
        JOIN subscribers s ON cs.subscriber_id = s.id
        ORDER BY cs.created_at DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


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
    """Get all approved flag values, grouped by type. Returns {'source': [...], 'topic': [...]}."""
    conn = get_db()
    rows = conn.execute(
        "SELECT flag_type, flag_value FROM flagged_items WHERE status = 'approved'"
    ).fetchall()
    conn.close()
    result = {"source": [], "topic": []}
    for r in rows:
        result[r["flag_type"]].append(r["flag_value"])
    return result
