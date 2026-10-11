#!/usr/bin/env python3
"""Resend confirmation emails to pending (unconfirmed) subscribers.

Run as a background process from the admin dashboard ("Resend to all pending").
A subscriber is skipped when a confirmation was successfully sent recently
(bulk throttle) so an admin cannot accidentally spam a waiting signup.

The job's progress is persisted to site_settings["resend_all"] so the config /
dashboard can poll it across gunicorn workers (mirrors gen_preview.py).
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from emails import build_confirmation_email, send_email
from db import (
    get_pending_subscribers, get_setting, set_setting,
    log_notification, was_recently_sent,
)

# Skip an address if a confirmation already went out within this window.
BULK_THROTTLE_SECONDS = 24 * 3600


def _set_status(status, message="", total=None, sent=None, skipped=None, failed=None):
    current = {}
    raw = get_setting("resend_all")
    if raw:
        try:
            current = json.loads(raw)
        except Exception:
            current = {}
    payload = {
        "status": status,
        "message": message,
        "started_at": current.get("started_at"),
        "finished_at": None,
        "total": total if total is not None else current.get("total", 0),
        "sent": sent if sent is not None else current.get("sent", 0),
        "skipped": skipped if skipped is not None else current.get("skipped", 0),
        "failed": failed if failed is not None else current.get("failed", 0),
    }
    if status == "running":
        payload["started_at"] = int(time.time())
    elif status in ("done", "error"):
        payload["finished_at"] = int(time.time())
        if payload["started_at"] is None:
            payload["started_at"] = int(time.time())
    set_setting("resend_all", json.dumps(payload))


def run():
    pending = get_pending_subscribers()
    total = len(pending)
    _set_status("running", f"Resending to {total} pending subscriber(s)...",
                total=total, sent=0, skipped=0, failed=0)

    sent = skipped = failed = 0
    for sub in pending:
        email = sub["email"]
        if was_recently_sent(email, "confirmation", BULK_THROTTLE_SECONDS):
            skipped += 1
            _set_status("running", f"Processed {sent + skipped + failed}/{total}",
                        total=total, sent=sent, skipped=skipped, failed=failed)
            continue

        subject, html = build_confirmation_email(sub["token"])
        try:
            ok = send_email(email, subject, html)
        except Exception as exc:
            print(f"  {email}: ERROR {exc}")
            ok = False
        try:
            log_notification(email, "confirmation", subscriber_id=sub["id"],
                             subject=subject, status="sent" if ok else "failed")
        except Exception:
            pass
        if ok:
            sent += 1
        else:
            failed += 1
        _set_status("running", f"Processed {sent + skipped + failed}/{total}",
                    total=total, sent=sent, skipped=skipped, failed=failed)
        # Gentle pacing so we do not hammer the Resend API.
        time.sleep(0.2)

    summary = (f"Done — sent {sent}, skipped {skipped} (recently contacted), "
               f"failed {failed} of {total}.")
    _set_status("done", summary, total=total, sent=sent, skipped=skipped, failed=failed)
    print(summary)
    return {"total": total, "sent": sent, "skipped": skipped, "failed": failed}


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        _set_status("error", str(exc))
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
