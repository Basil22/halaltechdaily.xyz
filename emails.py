"""Transactional email builders.

Subscriber-facing transactional emails (confirmation, reminders, announcements)
live here. They are intentionally separate from the bulk newsletter, which is
assembled and sent by ``pipeline.py``. Keeping the builders in one module means
the confirmation link is defined once instead of duplicated inline in ``app.py``.
"""

from config import DOMAIN, RESEND_API_KEY, FROM_EMAIL
import requests


def send_email_detailed(to, subject, html, *, idempotency_key=None,
                        before_attempt=None, heartbeat=None, retry_budget=20):
    """Submit with bounded retries. Return sanitized, serializable diagnostics.

    before_attempt rechecks consent/cooldown before every HTTP attempt. A stable
    key protects retries when the first response is lost. No payloads are logged.
    """
    import time
    import uuid
    import re
    import math
    key = idempotency_key or str(uuid.uuid4())
    deadline = time.monotonic() + retry_budget
    result = {}
    for attempt in range(3):
        if before_attempt:
            skip = before_attempt()
            if skip:
                return skip
        try:
            resp = requests.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}",
                         "Content-Type": "application/json", "Idempotency-Key": key},
                json={"from": f"Halal Tech Daily <{FROM_EMAIL}>", "to": [to],
                      "subject": subject, "html": html},
                timeout=(2, 4),
            )
            try:
                body = resp.json()
                if not isinstance(body, dict):
                    body = {}
            except ValueError:
                body = {}
            code = str(body.get("name") or body.get("type") or "provider_error")[:100]
            if resp.ok:
                return dict(outcome="accepted", code="accepted", message="Accepted by email provider.",
                            retryable=False, provider_status=resp.status_code,
                            provider_message_id=body.get("id"))
            # Provider messages may echo recipients or credentials. Keep only safe
            # diagnostic text; the admin report must respect email redaction.
            message = str(body.get("message") or "Email provider rejected this request.")
            message = re.sub(r"[\w.+%-]+@[\w.-]+", "[email]", message)
            message = message.replace(RESEND_API_KEY, "[redacted]") if RESEND_API_KEY else message
            message = re.sub(r"https?://\S+", "[link]", message)
            message = re.sub(r"[\x00-\x1f\x7f]", " ", message)[:400]
            quota = "quota" in code or "quota" in message.lower()
            account = resp.status_code in (401, 403) or quota
            retryable = (resp.status_code == 429 or resp.status_code >= 500) and not account
            try:
                delay = max(0, float(resp.headers.get("retry-after", 2 ** attempt)))
                if not math.isfinite(delay):
                    delay = 2 ** attempt
            except (ValueError, TypeError):
                delay = 2 ** attempt
            result = dict(outcome="failed", code=code, message=message,
                          retryable=retryable, provider_status=resp.status_code,
                          pause_job=account or (retryable and delay > 60))
            if quota:
                result["message"] += " Resume remaining recipients after the quota resets or your plan changes."
        except requests.RequestException:
            delay = 2 ** attempt
            result = dict(outcome="failed", code="network_error",
                          message="Could not obtain a response from the email provider; delivery status is unknown.",
                          retryable=True, provider_status=None, pause_job=False)
        if not result["retryable"] or result.get("pause_job") or attempt == 2:
            return result
        if time.monotonic() + delay + 6 > deadline:
            result["next_eligible_at"] = int(time.time() + delay) + 1
            result["message"] += " Please retry after the next eligible time."
            return result
        # Keep leases alive even while respecting a long Retry-After.
        for _ in range(int(delay)):
            if heartbeat:
                heartbeat()
            time.sleep(1)
        if delay % 1:
            time.sleep(delay % 1)
    return result


def send_email(to, subject, html):
    """Compatibility API for existing transactional senders."""
    return send_email_detailed(to, subject, html)["outcome"] == "accepted"


def build_confirmation_email(token):
    """Return ``(subject, html)`` for the double opt-in confirmation email.

    ``token`` is the subscriber's secret token; the resulting link is what
    ``/confirm`` validates.
    """
    confirm_url = f"https://{DOMAIN}/confirm?token={token}"
    opt_out_url = f"https://{DOMAIN}/opt-out/confirmation?token={token}"
    subject = "Confirm your Halal Tech Daily subscription"
    html = (
        f"<p>Click to confirm: "
        f"<a href='{confirm_url}'>halaltechdaily.xyz/confirm</a></p>"
        f"<p>If you didn't request this, ignore this email. You can also "
        f"<a href='{opt_out_url}'>stop reminders and remove your pending signup</a>.</p>"
    )
    return subject, html


def build_we_miss_you_email(token, unsubscribe_url=None, reengage_opt_out_url=None, date_str=None):
    """Return ``(subject, html)`` for a 'we miss you' re-engagement email."""
    from datetime import datetime
    from email_design import render_newsletter

    # resubscribe link omitted in rendered content for now
    subject = "We miss you — Halal Tech Daily"
    title = "We miss you!"
    message = ("It's been a while. If you'd like to catch up, resubscribe anytime. "
               "If you want to stop these re-engagement emails, you can opt out separately.")

    if reengage_opt_out_url:
        link = reengage_opt_out_url
    elif token:
        link = f"https://{DOMAIN}/opt-out/reengage?token={token}"
    else:
        link = f"https://{DOMAIN}/opt-out/reengage"
    link_text = "Stop these re-engagement emails"
    if date_str is None:
        date_str = datetime.now().strftime("%A, %B %d, %Y")
    structure = {
        "date_str": date_str,
        "sections": [],
        "hero": None,
        "spotlight": None,
        "hadith": None,
        "user_notification": {
            "title": title,
            "description": message,
            "link": link,
            "link_text": link_text,
            "color": "plum",
        },
        "whats_new": None,
        "friday": None,
        "prefs_url": None,
        "unsub_url": unsubscribe_url,
        "support": None,
    }
    html = render_newsletter(structure, preview_mode=False)
    return subject, html
