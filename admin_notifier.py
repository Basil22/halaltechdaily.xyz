#!/usr/bin/env python3
"""
admin_notifier.py — Check for pending admin items and send Telegram notification.

Queries the Halal Tech Daily SQLite DB for:
  - Pending community sources (custom_sources where status='pending')
  - Pending flagged items (flagged_items where status='pending')
  - Daily newsletter send report (newsletter_sends)

Sends a formatted message to the admin Telegram chat with inline
Approve/Reject buttons for each item.

Usage:
  python3 admin_notifier.py                  # send notification if pending items exist
  python3 admin_notifier.py --force          # send even if nothing pending
  python3 admin_notifier.py --check          # just print counts, don't send
  python3 admin_notifier.py --send-report    # send daily newsletter send report
"""

import argparse
import json
import os
import sys
import time
import requests

# ── Config ──────────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from config import DB_PATH, ADMIN_TELEGRAM_BOT_TOKEN, ADMIN_TELEGRAM_CHAT_ID  # noqa: E402
from db import get_newsletter_send_report  # noqa: E402

# ── DB helpers (inline to avoid Flask app context) ──────────────────

import sqlite3  # noqa: E402


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_pending_sources():
    conn = get_db()
    rows = conn.execute("""
        SELECT cs.id, cs.source_name, cs.source_url, cs.source_type, cs.created_at,
               s.email as subscriber_email
        FROM custom_sources cs
        JOIN subscribers s ON cs.subscriber_id = s.id
        WHERE cs.status = 'pending'
        ORDER BY cs.created_at ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pending_flags():
    conn = get_db()
    rows = conn.execute("""
        SELECT id, subscriber_email, flag_type, flag_value, reason, created_at
        FROM flagged_items
        WHERE status = 'pending'
        ORDER BY created_at ASC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Telegram helpers ────────────────────────────────────────────────

def send_telegram_message(text, reply_markup=None):
    """Send a message to the admin Telegram chat. Returns True on success."""
    url = f"https://api.telegram.org/bot{ADMIN_TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": ADMIN_TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = json.dumps(reply_markup)

    resp = requests.post(url, json=payload, timeout=15)
    if resp.status_code == 200 and resp.json().get("ok"):
        return True
    print(f"Telegram API error: {resp.status_code} {resp.text}", file=sys.stderr)
    return False


def build_source_messages(sources):
    """Build one message per source, each with its own Approve/Reject buttons."""
    messages = []
    for s in sources:
        type_label = "📡 RSS" if s["source_type"] == "rss" else "🌐 Page"
        text = (
            f"📡 <b>New Community Source</b>\n\n"
            f"<b>{s['source_name']}</b> ({type_label})\n"
            f"<code>{s['source_url']}</code>\n"
            f"by {s['subscriber_email']}"
        )
        keyboard = {
            "inline_keyboard": [[
                {
                    "text": "✅ Approve",
                    "callback_data": f"source:approve:{s['id']}",
                },
                {
                    "text": "❌ Reject",
                    "callback_data": f"source:reject:{s['id']}",
                },
            ]]
        }
        messages.append((text, keyboard))
    return messages


def build_flag_messages(flags):
    """Build one message per flagged item, each with its own Approve/Reject buttons."""
    messages = []
    for f in flags:
        type_label = "🚫 Source" if f["flag_type"] == "source" else "🏷️ Topic"
        reason = f.get("reason", "") or "No reason given"
        text = (
            f"⚠️ <b>Flagged {type_label}</b>\n\n"
            f"<code>{f['flag_value']}</code>\n"
            f"Reason: {reason}\n"
            f"by {f['subscriber_email']}"
        )
        keyboard = {
            "inline_keyboard": [[
                {
                    "text": "✅ Approve",
                    "callback_data": f"flag:approve:{f['id']}",
                },
                {
                    "text": "❌ Reject",
                    "callback_data": f"flag:reject:{f['id']}",
                },
            ]]
        }
        messages.append((text, keyboard))
    return messages


# ── Security Alerts ────────────────────────────────────────────────

def _security_cursor():
    conn = get_db()
    row = conn.execute(
        "SELECT value FROM site_settings WHERE key = 'admin_notifier_security_cursor'"
    ).fetchone()
    conn.close()
    if not row or not row[0]:
        return None
    try:
        return json.loads(row[0])
    except (TypeError, ValueError):
        return None


def _save_security_cursor(cursor):
    conn = get_db()
    conn.execute(
        "INSERT INTO site_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        ("admin_notifier_security_cursor", json.dumps(cursor, sort_keys=True)),
    )
    conn.commit()
    conn.close()


def send_security_alerts():
    """Alert on new login failures and recorded SES failures/bounces.

    The first run establishes a cursor without alerting on historical rows.
    Cursors advance only after a successful Telegram send.
    """
    conn = get_db()
    max_audit = conn.execute("SELECT COALESCE(MAX(id), 0) FROM admin_audit_log").fetchone()[0]
    max_send = conn.execute("SELECT COALESCE(MAX(id), 0) FROM newsletter_sends").fetchone()[0]
    max_notification = conn.execute("SELECT COALESCE(MAX(id), 0) FROM notifications").fetchone()[0]
    cursor = _security_cursor()
    current = {"audit": max_audit, "send": max_send, "notification": max_notification}
    if cursor is None:
        conn.close()
        _save_security_cursor(current)
        print("Security alert cursor initialized; no historical alerts sent.")
        return True

    failed_logins = conn.execute(
        "SELECT admin_username, details FROM admin_audit_log "
        "WHERE id > ? AND action = 'login_failed' ORDER BY id",
        (int(cursor.get("audit", 0)),),
    ).fetchall()
    failed_sends = conn.execute(
        "SELECT status, provider_code, error_message FROM newsletter_sends "
        "WHERE id > ? AND status IN ('failed', 'bounced') ORDER BY id",
        (int(cursor.get("send", 0)),),
    ).fetchall()
    provider_events = conn.execute(
        "SELECT provider_code, status, error_message FROM notifications "
        "WHERE id > ? AND (lower(COALESCE(provider_code, '')) IN ('bounce', 'bounced', 'complaint') "
        "OR lower(COALESCE(status, '')) IN ('bounce', 'bounced', 'complaint')) ORDER BY id",
        (int(cursor.get("notification", 0)),),
    ).fetchall()
    conn.close()

    lines = []
    if failed_logins:
        usernames = sorted({row[0] for row in failed_logins if row[0]})
        lines.extend([
            "🚨 <b>Admin login failures</b>",
            f"Attempts: <b>{len(failed_logins)}</b>",
            f"Usernames: <code>{', '.join(usernames[:10]) or 'unknown'}</code>",
        ])
    if failed_sends or provider_events:
        lines.extend([
            "⚠️ <b>Email delivery alerts</b>",
            f"Failed/bounced newsletter sends: <b>{len(failed_sends)}</b>",
            f"Bounce/complaint provider events: <b>{len(provider_events)}</b>",
        ])

    if not lines:
        _save_security_cursor(current)
        print("No new security events.")
        return True

    lines.append("\nReview the server audit log and SES event details.")
    if not send_telegram_message("\n".join(lines)):
        return False
    _save_security_cursor(current)
    print("Security alert sent successfully.")
    return True


# ── Send Report ─────────────────────────────────────────────────────

def build_send_report(date_str=None):
    """Build a Telegram message with the daily newsletter send report."""
    report = get_newsletter_send_report(date_str)
    date = report["date"]
    total = report["total_subscribers"]
    sent_count = len(report["sent"])
    failed_count = len(report["failed"])
    not_sent_count = len(report["not_sent"])

    # Status emoji
    if failed_count == 0 and not_sent_count == 0:
        status_emoji = "✅"
    elif failed_count > 0:
        status_emoji = "⚠️"
    else:
        status_emoji = "📊"

    lines = [
        f"{status_emoji} <b>Newsletter Send Report — {date}</b>",
        "",
        f"📬 Sent: <b>{sent_count}/{total}</b>",
    ]

    if failed_count > 0:
        lines.append(f"❌ Failed: <b>{failed_count}</b>")
    if not_sent_count > 0:
        lines.append(f"⏳ Not sent: <b>{not_sent_count}</b>")

    # List sent subscribers
    if report["sent"]:
        lines.append("\n✅ <b>Sent to:</b>")
        for s in report["sent"]:
            lines.append(f"  • {s['email']} ({s['region']})")

    # List failed subscribers
    if report["failed"]:
        lines.append("\n❌ <b>Failed:</b>")
        for s in report["failed"]:
            error = s.get("error", "Unknown error")
            lines.append(f"  • {s['email']} ({s['region']}) — {error}")

    # List not sent (pending regions)
    if report["not_sent"]:
        lines.append("\n⏳ <b>Pending (not in window yet):</b>")
        for s in report["not_sent"]:
            lines.append(f"  • {s['email']} ({s['region']})")

    return "\n".join(lines)


# ── Main ────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Admin notifier for Halal Tech Daily")
    parser.add_argument("--force", action="store_true", help="Send even if no pending items")
    parser.add_argument("--check", action="store_true", help="Only print counts, don't send")
    parser.add_argument("--send-report", action="store_true", help="Send daily newsletter send report")
    parser.add_argument("--security-alerts", action="store_true", help="Send new security and delivery alerts")
    args = parser.parse_args()

    if args.security_alerts:
        if not send_security_alerts():
            sys.exit(1)
        return

    if args.send_report:
        report_text = build_send_report()
        if send_telegram_message(report_text):
            print("Send report sent successfully.")
        else:
            print("Failed to send report.", file=sys.stderr)
            sys.exit(1)
        return

    sources = get_pending_sources()
    flags = get_pending_flags()

    print(f"Pending sources: {len(sources)}")
    print(f"Pending flags: {len(flags)}")

    if args.check:
        return

    if not sources and not flags and not args.force:
        print("No pending items. Nothing to send.")
        return

    source_messages = build_source_messages(sources)
    flag_messages = build_flag_messages(flags)
    all_messages = source_messages + flag_messages

    if not all_messages and not args.force:
        print("No pending items. Nothing to send.")
        return

    if not all_messages:
        # Force mode with nothing to report — still show report button
        send_telegram_message(
            "✅ <b>Halal Tech Daily — Daily Check</b>\n\nNo pending items. All clear!",
            {
                "inline_keyboard": [[
                    {
                        "text": "📊 Get Send Report",
                        "callback_data": "report:menu",
                    }
                ]]
            }
        )
        return

    # Send header with report button
    total = len(sources) + len(flags)
    header = f"🔔 <b>Halal Tech Daily — Admin Review</b>\n\n<b>{total} item(s)</b> pending your review:"
    header_keyboard = {
        "inline_keyboard": [[
            {
                "text": "📊 Get Send Report",
                "callback_data": "report:menu",
            }
        ]]
    }
    send_telegram_message(header, header_keyboard)

    # Send each item as a separate message with its own buttons
    sent = 0
    for text, keyboard in all_messages:
        if send_telegram_message(text, keyboard):
            sent += 1

    if sent == len(all_messages):
        print(f"Sent {sent} notification(s) successfully.")
    else:
        print(f"Sent {sent}/{len(all_messages)} notifications.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
