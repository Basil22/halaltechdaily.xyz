"""Transactional email builders.

Subscriber-facing transactional emails (confirmation, reminders, announcements)
live here. They are intentionally separate from the bulk newsletter, which is
assembled and sent by ``pipeline.py``. Keeping the builders in one module means
the confirmation link is defined once instead of duplicated inline in ``app.py``.
"""

from config import DOMAIN, RESEND_API_KEY, FROM_EMAIL
import requests


def send_email(to, subject, html):
    """Send one transactional email through Resend. Returns True on success.

    Shared by the web app (app.py), the resend-confirmations background script,
    and any other transactional sender. Bulk newsletters still go through
    pipeline.send_resend_email (which adds retries).
    """
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
        json={"from": f"Halal Tech Daily <{FROM_EMAIL}>", "to": [to], "subject": subject, "html": html},
    )
    print(f"Resend response: {resp.status_code} {resp.text}")
    return resp.ok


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
