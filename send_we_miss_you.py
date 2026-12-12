#!/usr/bin/env python3
"""Send re-engagement emails to eligible unsubscribe addresses only."""
import argparse
from urllib.parse import urlencode
import json
import os
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from emails import build_we_miss_you_email, send_email
try:
    from db import (
        get_unsubscribed_subscribers,
        get_reengage_status,
        log_notification,
        get_setting,
        set_setting,
    )
except Exception:
    import db
    db.init_db()
    from db import (
        get_unsubscribed_subscribers,
        get_reengage_status,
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
        payload["started_at"] = cur.get("started_at") or int(time.time())
    elif status in ("done", "error"):
        payload["finished_at"] = int(time.time())
        if payload["started_at"] is None:
            payload["started_at"] = int(time.time())
    try:
        set_setting("we_miss_you_send", json.dumps(payload))
    except Exception:
        pass

def run(record_id=None):
    # Share the same eligibility rules for individual and bulk delivery.
    rows = get_unsubscribed_subscribers(limit=None)
    if record_id is not None:
        rows = [r for r in rows if r["id"] == record_id]
    recips = []
    seen = set()
    for r in rows:
        email = (r.get("email") or "").lower().strip()
        if not email or email in seen:
            continue
        seen.add(email)
        if get_reengage_status(email) != "eligible":
            continue
        recips.append(r)
    recips = recips[:200]  # Per-run safety cap.
    total = len(recips)
    _set_status("running", f"Sending to {total}...", total=total, sent=0, skipped=0, failed=0)
    sent = skipped = failed = 0
    from config import DOMAIN
    for r in recips:
        email = r["email"].strip().lower()
        opt_out = f"https://{DOMAIN}/opt-out/reengage?{urlencode({'email': email})}"
        subject, html = build_we_miss_you_email(None, reengage_opt_out_url=opt_out)
        if get_reengage_status(email) != "eligible":
            skipped += 1
            _set_status("running", f"{sent+skipped+failed}/{total}", total=total, sent=sent, skipped=skipped, failed=failed)
            continue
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
        parser = argparse.ArgumentParser()
        parser.add_argument("--record-id", type=int)
        run(record_id=parser.parse_args().record_id)
    except Exception as e:
        _set_status("error", str(e))
        sys.exit(1)
