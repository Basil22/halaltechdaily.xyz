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
