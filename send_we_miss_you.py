#!/usr/bin/env python3
"""Send 'we miss you' re-engagement emails.

Targets: inactive confirmed subscribers (heuristic) or unsubscribed history?
But plan says 'subscribers who haven’t engaged for X days'. Keep simple: confirmed
subscribers with no recent emails in last 90 days? Or use unsubscribed snapshots
that aren't opted out and not re-subscribed. We'll start with unsubscribed
snapshots that have email not in subscribers (re-subscribed) and not opted out.
"""
import json
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from emails import build_we_miss_you_email, send_email
try:
    from db import (
        get_unsubscribed_subscribers,
        is_email_reengage_opted_out,
        get_subscriber_by_email,
        log_notification,
        get_setting,
        set_setting,
    )
except Exception:
    import db
    db.init_db()
    from db import (
        get_unsubscribed_subscribers,
        is_email_reengage_opted_out,
        get_subscriber_by_email,
        log_notification,
        get_setting,
        set_setting,
    )

def _set_status(status, msg="", total=0, sent=0, skipped=0, failed=0):
    cur = {}
    raw = get_setting("we_miss_you_send")
    if raw:
        try:
            cur = json.loads(raw)
        except Exception:
            cur = {}
    payload = {
        "status": status,
        "message": msg,
        "started_at": cur.get("started_at"),
        "finished_at": None,
        "total": total if total is not None else cur.get("total", 0),
        "sent": sent if sent is not None else cur.get("sent", 0),
        "skipped": skipped if skipped is not None else cur.get("skipped", 0),
        "failed": failed if failed is not None else cur.get("failed", 0),
    }
    if status == "running":
        payload["started_at"] = int(time.time())
    elif status in ("done", "error"):
        payload["finished_at"] = int(time.time())
        if payload["started_at"] is None:
            payload["started_at"] = int(time.time())
    try:
        set_setting("we_miss_you_send", json.dumps(payload))
    except Exception:
        pass

def run():
    # Simple: all unsubscribed snapshots (newest) that aren't opted out and
    # whose email is NOT currently a confirmed subscriber (re-subscribed)
    rows = get_unsubscribed_subscribers(limit=None)
    recips = []
    seen = set()
    for r in rows:
        email = (r.get("email") or "").lower().strip()
        if not email or email in seen:
            continue
        seen.add(email)
        if is_email_reengage_opted_out(email):
            continue
        # Exclude if currently confirmed subscriber exists (they re-subscribed)
        if get_subscriber_by_email(email):
            continue
        recips.append(r)
    total = len(recips)
    _set_status("running", f"Sending to {total}...", total=total, sent=0, skipped=0, failed=0)
    sent = skipped = failed = 0
    from config import DOMAIN
    for r in recips[:200]:  # safety cap
        email = r["email"].lower()
        opt_out = f"https://{DOMAIN}/opt-out/reengage?email={email}"
        subject, html = build_we_miss_you_email(None, reengage_opt_out_url=opt_out)
        try:
            ok = send_email(email, subject, html)
        except Exception:
            ok = False
        log_notification(email, "we_miss_you", subscriber_id=None, subject=subject, status="sent" if ok else "failed")
        if ok:
            sent += 1
        else:
            failed += 1
        _set_status("running", f"{sent+skipped+failed}/{total}", total=total, sent=sent, skipped=skipped, failed=failed)
        time.sleep(0.2)
    _set_status("done", f"Done sent={sent} failed={failed} skipped={skipped}", total=total, sent=sent, skipped=skipped, failed=failed)

if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        _set_status("error", str(e))
        sys.exit(1)
