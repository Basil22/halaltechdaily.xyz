import sys
import hashlib
import hmac
import json
import time
import secrets
import subprocess
import tempfile
import threading
import html as html_m
from datetime import datetime, timedelta
from email.utils import formatdate
from functools import wraps
from flask import Flask, request, jsonify, render_template, Response, redirect, abort, g
import requests
import os

from config import (DOMAIN, ADMIN_TELEGRAM_BOT_TOKEN, 
                    ADMIN_TELEGRAM_CHAT_ID, TELEGRAM_WEBHOOK_SECRET, SUPPORT_URL, 
                    PAYPAL_URL, UPI_ID, UPI_PAYEE_NAME, SUPPORT_QR_PATH,
                    APP_VERSION)
from db import (
    init_db, get_db, insert_subscriber, get_subscriber_by_email,
    confirm_subscriber, unsubscribe_subscriber, get_subscriber_count,
    get_subscribers_filtered, get_filtered_subscriber_counts, get_signup_counts_by_month,
    mark_preferences_updated,
    get_subscriber_by_id,
    get_default_preference_count,
    set_default_preferences, get_preferences, update_preference,
    update_preferences_bulk, reset_subscriber_preferences,
    get_preference_stats, get_custom_sources_for_subscriber,
    log_admin_action, get_admin_audit_for_subscriber,
    add_custom_source,
    init_flagged_items_table, add_flagged_item, get_flagged_items,
    review_flagged_item,
    get_pending_community_sources, review_community_source,
    get_archive_newsletters, get_archived_newsletter,
    get_archive_dates_matching_keywords, archive_date_sort_key,
    get_subscriber_region_counts, REGIONS, FREQUENCIES, get_newsletter_send_report,
    update_subscriber_region, update_subscriber_frequency,
    get_all_sources, get_all_active_sources, admin_add_source, disable_source, enable_source,
    delete_source, clear_disabled_sources,
    source_name_to_key,
    create_admin_user, get_admin_by_username, get_all_admins, delete_admin_user,
    rate_limit_check,
    save_feedback, get_all_feedback, get_feedback_counts, update_feedback_status,
    get_setting, set_setting, get_hadiths, add_hadith, edit_hadith, delete_hadith,
    clear_unconfirmed_subscribers, update_source_fetch_limit, update_admin_user,
    get_unconfirmed_count,
    get_unsubscribed_subscribers, delete_unsubscribed_subscriber, get_reengage_status,
    update_subscriber_token,
    log_rss_hit, get_rss_stats,
)
from admin_auth import require_role, hash_password
from prefs_layout import get_layout, get_visible_layout, save_layout
from emails import send_email

app = Flask(__name__, template_folder="templates")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0  # No caching for development
init_db()
init_flagged_items_table()


@app.context_processor
def inject_support_url():
    """Expose the donation config to public templates (config-page editable,
    falling back to the SUPPORT_URL environment variable)."""
    return {
        "support_url": get_setting("support_url") or SUPPORT_URL,
        "csrf_token": _get_csrf_token(),
    }


@app.after_request
def add_cache_headers(response):
    """Add performance-oriented cache headers."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
        "connect-src 'self'; font-src 'self' data:; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'",
    )
    if request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )

    admin = getattr(g, "current_admin", None)
    if (admin and request.path.startswith("/admin")
            and request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and response.status_code < 400):
        log_admin_action(
            admin.get("id"), admin.get("username") or "unknown",
            "admin_request", "route", request.path,
            {"method": request.method, "status": response.status_code},
        )

    # Static-ish pages: cache for 5 minutes in browser, no revalidation needed
    if request.path in ("/", "/unsubscribe", "/preview"):
        response.cache_control.public = True
        response.cache_control.max_age = 300
        response.cache_control.must_revalidate = False
    # API responses: no cache (dynamic data)
    elif request.path.startswith("/api/") or request.path == "/opt-out/reengage":
        response.cache_control.no_store = True
        response.cache_control.no_cache = True
    # Admin pages: no cache (sensitive data)
    elif request.path.startswith("/admin"):
        response.cache_control.no_store = True
        response.cache_control.no_cache = True
        if not request.cookies.get("csrf_token"):
            response.set_cookie("csrf_token", _get_csrf_token(), max_age=28800,
                               httponly=False, samesite="Lax", secure=request.is_secure)
    return response


def send_confirmation_email(email, token, subscriber_id=None):
    """Send the double opt-in confirmation email and log the attempt.

    Single source of truth for the confirmation email: both the public subscribe
    flow (new + existing-unconfirmed) and the admin "resend confirmation" action
    call this. Logging failures must never break a signup, so they are swallowed.
    """
    from confirmation_service import send_confirmation
    if subscriber_id is None:
        row = get_subscriber_by_email(email)
        subscriber_id = row["id"] if row else None
    if subscriber_id is None:
        return False
    return send_confirmation(subscriber_id, cooldown=0)["outcome"] == "accepted"


def _subscriber_from_token(token):
    """Resolve a confirmed subscriber from their secret token, else None.

    This is the single authentication primitive for subscriber-facing API
    routes: a bare email address must never authenticate (see H1/H2).
    """
    if not token:
        return None
    conn = get_db()
    row = conn.execute(
        "SELECT id, email FROM subscribers WHERE token = ? AND confirmed = 1", (token,)
    ).fetchone()
    conn.close()
    return row


def _redact_email(email):
    """Mask an email address for roles that must not see full subscriber PII."""
    parts = (email or "").split("@")
    if len(parts) != 2:
        return email or ""
    return f"{parts[0][0]}***@{parts[1]}"


# Topic toggles shown on the subscriber preferences page and the admin editor.
# `default` mirrors set_default_preferences(): faith-based topics are opt-in.
TOPIC_DEFS = [
    {"key": "tech", "label": "AI & Agents",
     "description": "AI models, LLMs, agents, OpenAI, Anthropic", "default": True},
    {"key": "startups", "label": "Startups & Funding",
     "description": "Funding rounds, acquisitions, IPOs", "default": True},
    {"key": "general", "label": "MENA & Asia Tech",
     "description": "India, UAE, Saudi, Malaysia, Indonesia tech news", "default": True},
    {"key": "devtools", "label": "Dev Tools & Engineering",
     "description": "Languages, frameworks, open source, APIs", "default": True},
    {"key": "security", "label": "Security",
     "description": "Breaches, vulnerabilities, exploits", "default": True},
    {"key": "bigtech", "label": "Big Tech",
     "description": "Apple, Google, Microsoft, Meta, Nvidia", "default": True},
    {"key": "cloud", "label": "Cloud & Infrastructure",
     "description": "AWS, Azure, GCP, DevOps", "default": True},
    {"key": "spotlight", "label": "Muslim Tech Spotlight",
     "description": "News from the Muslim tech ecosystem", "default": False},
    {"key": "hadith", "label": "Daily Hadith",
     "description": "A hadith at the end of each newsletter", "default": False},
    {"key": "friday", "label": "Friday Reminder",
     "description": "Sunnah reminders and blessings every Friday", "default": False},
]

FREQUENCY_OPTIONS = [
    ("daily", "Daily"),
    ("every_2_days", "Every 2 days"),
    ("weekly", "Weekly"),
    ("monthly", "Monthly"),
]


def _issue_support_token():
    conn = get_db()
    token = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + 300  # 5 min
    conn.execute("INSERT INTO support_qr_tokens (token, created_at, expires_at) VALUES (?, ?, ?)", 
                 (token, int(time.time()), expires_at))
    conn.commit()
    conn.close()
    return token


def _verify_support_token(token):
    conn = get_db()
    row = conn.execute("SELECT expires_at, used FROM support_qr_tokens WHERE token = ?", (token,)).fetchone()
    if not row or row["used"] or row["expires_at"] < time.time():
        conn.close()
        return False
    conn.execute("UPDATE support_qr_tokens SET used = 1 WHERE token = ?", (token,))
    conn.commit()
    conn.close()
    return True


def _client_ip():
    """Best-effort real client IP for per-IP rate limiting.

    Only returns an IP when one can be positively identified as public:
    - the leftmost X-Forwarded-For entry if it parses as a real (non-loopback,
      non-private) address;
    - otherwise request.remote_addr if that is already a real address.
    Returns None when the client is only reachable through an unlabeled proxy
    (e.g. nginx that does not forward X-Forwarded-For), so per-IP limits are
    skipped instead of pooling the entire site behind one shared key.
    """
    import ipaddress
    candidate = ""
    xff = (request.headers.get("X-Forwarded-For") or "").split(",")
    if xff and xff[0].strip():
        candidate = xff[0].strip()
    if not candidate:
        candidate = request.remote_addr or ""
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_unspecified or addr.is_reserved or addr.is_multicast):
        return None
    return candidate


def _request_is_same_origin():
    """CSRF guard: reject cross-origin requests that carry an Origin header.

    Lenient by design: requests without an Origin header (curl, scripts,
    privacy browsers that strip it, same-origin non-browser clients) are
    allowed so existing tools/flows keep working. Only a present-but-mismatched
    Origin is rejected. The origin hostname is matched against BOTH the
    configured DOMAIN and the request's own Host header, so the check holds
    even when the site is reached via an IP or a different configured domain.
    """
    origin = request.headers.get("Origin")
    if not origin:
        return True
    try:
        from urllib.parse import urlsplit
        origin_host = (urlsplit(origin).hostname or "").lower()
    except Exception:
        return False
    if not origin_host:
        return False
    req_host = (request.host or "").split(":")[0].lower()
    return origin_host in (DOMAIN.lower(), req_host)


def _get_csrf_token():
    token = getattr(g, "csrf_token", None) or request.cookies.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
    g.csrf_token = token
    return token


def _request_has_csrf_token():
    expected = request.cookies.get("csrf_token")
    submitted = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
    if not submitted and request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            submitted = payload.get("csrf_token")
    return bool(expected and submitted and hmac.compare_digest(expected, submitted))


def require_same_origin(f):
    """Decorator: apply Origin and CSRF-token checks to state-changing routes."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not _request_is_same_origin():
            return Response("<h1>403 — Forbidden</h1>", 403)
        if (request.path.startswith("/admin") or request.path.startswith("/api/admin/")) \
                and not _request_has_csrf_token():
            return Response("<h1>403 — Forbidden</h1>", 403)
        return f(*args, **kwargs)
    return wrapper


# Content-Security-Policy: allow inline scripts/styles (templates rely on them)
# and self-only network; remote images (data:/https:) permitted so embedded
# edition content keeps rendering.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "img-src 'self' data: https:; "
    "font-src 'self' https://fonts.gstatic.com; "
    "connect-src 'self'; "
    "frame-src 'self'; "
    "frame-ancestors 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    response.headers.setdefault("Content-Security-Policy", _CSP)
    return response


@app.route("/")
def home():
    return render_template("landing.html", app_version=get_setting("app_version") or APP_VERSION)


@app.route("/support")
def support():
    return render_template("support.html", paypal_url=PAYPAL_URL, upi_id=UPI_ID, upi_payee_name=UPI_PAYEE_NAME)


@app.route("/what-is-halal")
def what_is_halal():
    """Editorial-standards page, doubling as the RSS + privacy explainer."""
    return render_template("what_is_halal.html")


@app.route("/api/support/upi-qr/reveal", methods=["POST"])
@require_same_origin
def api_support_upi_reveal():
    cl_ip = _client_ip()
    if cl_ip and rate_limit_check(f"support-qr-ip:{cl_ip}", 10, 3600):
        return jsonify({"message": "Too many requests."}), 429
    token = _issue_support_token()
    return jsonify({"token": token})


@app.route("/api/support/upi-qr/img/<token>.png")
def api_support_upi_img(token):
    if not _verify_support_token(token):
        return "Invalid or expired", 404
    
    if not os.path.exists(SUPPORT_QR_PATH):
        return "QR not found", 404
    
    with open(SUPPORT_QR_PATH, 'rb') as f:
        img_data = f.read()
    
    resp = Response(img_data, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/api/subscribe", methods=["POST"])
def subscribe():
    data = request.json
    if not data or not data.get("email"):
        return jsonify({"message": "Email is required"}), 400

    email = data["email"].strip().lower()

    # Basic email format validation
    import re as _re
    if not _re.match(r"[^@]+@[^@]+\.[^@]+", email):
        return jsonify({"message": "Please enter a valid email address."}), 400

    # Region selection
    from db import REGIONS
    region = data.get("region", "South Asia")
    if region not in REGIONS:
        region = "South Asia"

    # Frequency selection (cadence defaults to daily = current behavior)
    from db import FREQUENCIES
    frequency = data.get("frequency", "daily")
    if frequency not in FREQUENCIES:
        frequency = "daily"

    # Rate limit: per-address + per-IP (only when a real client IP is known).
    # Reply stays generic so the 429 path leaks nothing about existing addresses.
    cl_ip = _client_ip()
    if (rate_limit_check(f"sub-em:{email}", 5, 3600)
            or rate_limit_check(f"sub-em-day:{email}", 15, 86400)
            or (cl_ip and rate_limit_check(f"sub-ip:{cl_ip}", 50, 3600))):
        return jsonify({"message": "If that email is valid, we've sent you a link — check your inbox."}), 429

    # One generic reply for every outcome: this endpoint must never reveal
    # whether an address is already subscribed (enumeration oracle).
    reply = {"message": "If that email is valid, we've sent you a link — check your inbox."}

    existing = get_subscriber_by_email(email)
    if existing:
        if existing["confirmed"]:
            # Already subscribed: email their personal preferences link so a lost
            # link can always be recovered without reviving email-only auth.
            # Backfill a blank token first, or the link would go out empty and
            # bounce the subscriber straight back to this error page.
            sub_token = existing["token"]
            if not sub_token:
                sub_token = secrets.token_urlsafe(32)
                if update_subscriber_token(existing["id"], sub_token) != 1:
                    print(f"⚠ Could not persist a token for id={existing['id']}; "
                          f"not sending a preferences link")
                    return jsonify(reply), 200
            prefs_url = f"https://{DOMAIN}/preferences?token={sub_token}"
            send_email(email, "Manage your Halal Tech Daily subscription",
                f"<p>You're already subscribed. Manage what you receive and your region here:</p>"
                f"<p><a href='{prefs_url}'>Manage my preferences</a></p>"
                f"<p>If you didn't request this, you can safely ignore this email.</p>")
        else:
            # Resend confirmation using existing token
            send_confirmation_email(email, existing["token"], existing["id"])
        return jsonify(reply), 200

    token = hashlib.sha256(f"{email}{time.time()}{__import__('os').urandom(8).hex()}".encode()).hexdigest()
    insert_subscriber(email, token, region=region, frequency=frequency)
    send_confirmation_email(email, token)
    return jsonify(reply), 200


@app.route("/confirm")
def confirm():
    token = request.args.get("token", "")
    if not token:
        return "Invalid link.", 400
    if confirm_subscriber(token):
        # Set default preferences for new subscriber and show prefs page
        conn = get_db()
        row = conn.execute("SELECT id, email FROM subscribers WHERE token = ?", (token,)).fetchone()
        conn.close()
        if row:
            set_default_preferences(row["id"])
            prefs = get_preferences(row["id"])
            return render_template("preferences.html", email=row["email"], token=token,
                                   just_confirmed=True, prefs=prefs,
                                   cards=get_visible_layout(),
                                   source_toggles=_source_toggle_list(prefs))
        return render_template("success.html")
    return "Invalid or expired link.", 400


@app.route("/unsubscribe")
def unsubscribe():
    token = request.args.get("token", "")
    row = _subscriber_from_token(token)
    return render_template("unsubscribe.html", valid=bool(row),
                           token=token if row else "", email=row["email"] if row else "")


@app.route("/api/unsubscribe", methods=["POST"])
def api_unsubscribe():
    data = request.form if request.form else (request.get_json(silent=True) or {})
    token = (data.get("token") or "").strip()
    reason = (data.get("reason") or "").strip()[:300]
    # Snapshot the subscriber into unsubscribed_subscribers, then delete the
    # live row (all in one transaction) so the unsubscribe is not lost.
    if not token or unsubscribe_subscriber(token, reason=reason or None) is None:
        return jsonify({"message": "That unsubscribe link is invalid or has already been used."}), 400
    return render_template("unsubscribed.html")


@app.route("/api/subscribers/count")
def subscriber_count():
    return jsonify({"confirmed": get_subscriber_count()})


@app.route("/opt-out/confirmation")
def opt_out_confirmation():
    """Remove a pending signup and stop confirmation reminders.

    Only unconfirmed rows can be removed here; confirmed subscribers must use
    the unsubscribe link in an edition. The link is included in every
    confirmation email so a pending signup can leave without being reminded.
    """
    from db import delete_pending_subscriber_by_token
    token = request.args.get("token", "")
    removed = delete_pending_subscriber_by_token(token) if token else False
    return render_template("confirmation_opted_out.html", removed=removed)


@app.route("/feedback")
def feedback_form():
    """Public feedback page — report bugs, broken links, or submit suggestions."""
    return render_template("feedback.html")


@app.route("/api/feedback", methods=["POST"])
def api_feedback():
    """Submit a feedback form. Rate-limited per IP."""
    data = request.json
    if not data or not (data.get("message") or "").strip():
        return jsonify({"message": "Message is required."}), 400

    from db import FEEDBACK_CATEGORIES
    category = (data.get("category") or "other").strip().lower()
    if category not in FEEDBACK_CATEGORIES:
        category = "other"
    message = data["message"].strip()
    email = (data.get("email") or "").strip()

    cl_ip = _client_ip()
    if cl_ip and rate_limit_check(f"feedback-ip:{cl_ip}", 10, 3600):
        return jsonify({"message": "Too many submissions. Please try again later."}), 429

    save_feedback(email, category, message)
    return jsonify({"message": "Feedback submitted. Thank you for helping us improve!"}), 200


# 1x1 fully-transparent GIF used as the RSS read-tracking pixel.
TRANSPARENT_GIF = (
    b"\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00"
    b"\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00"
    b"\x02\x02\x44\x01\x00\x3b"
)

# Cap the number of editions in the feed (newest first) so it never grows
# unbounded. It still carries each edition's full content, so it is kept
# conservative.
FEED_MAX_ITEMS = 50


@app.route("/feed.xml")
def feed():
    """RSS 2.0 feed of every archived edition, with the full edition content.

    Full HTML is embedded in <content:encoded> so feed readers such as Outlook
    render the whole newsletter rather than a teaser. A per-edition tracking
    pixel is appended so reads can be counted (see /api/rss/track).
    """
    editions = []
    for n in get_archive_newsletters()[:FEED_MAX_ITEMS]:
        clean = _archive_display_date(n["date"])
        if not clean:
            continue
        edition = get_archived_newsletter(clean)
        if not edition:
            continue
        slug = clean.replace(" ", "-").replace(",", "")
        content = _email_body_inner(edition["html_content"]) or ""
        pixel = (
            '<img src="https://halaltechdaily.xyz/api/rss/track?date=' + slug
            + '" width="1" height="1" alt="" style="display:none;border:0;" />'
        )
        created = n.get("created_at") or 0
        editions.append({
            "title_date": clean,
            "slug": slug,
            "content": content + pixel,
            "pubdate": formatdate(created, usegmt=True),
        })
    xml = render_template("feed.xml", editions=editions,
                          last_build=formatdate(usegmt=True))
    return Response(xml, mimetype="application/rss+xml")


@app.route("/robots.txt")
def robots():
    return Response(
        "User-agent: *\n"
        "Disallow: /admin\n"
        "Disallow: /api/\n"
        "Disallow: /confirm\n"
        "Disallow: /unsubscribe\n"
        "Disallow: /preferences\n"
        "Disallow: /feedback\n"
        "Allow: /feed.xml\n"
        "Sitemap: https://halaltechdaily.xyz/sitemap.xml\n",
        mimetype="text/plain",
    )


@app.route("/api/rss/track")
def api_rss_track():
    """Record one RSS item read (a hit on the feed's 1x1 tracking pixel).

    RSS readers fetch this like any image when an item is opened. The reader's
    IP is hashed before storage (see db.log_rss_hit); no raw IP is kept.
    """
    date_slug = (request.args.get("date") or "").strip()[:40]
    try:
        log_rss_hit(date_slug, _client_ip(), request.headers.get("User-Agent", ""))
    except Exception:
        pass
    resp = Response(TRANSPARENT_GIF, mimetype="image/gif")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp

def _archive_display_date(date_raw):
    """Normalize a stored edition date to 'Month DD, YYYY', or None if unparseable.

    Stored dates are usually 'September 19, 2026' but older rows may carry a
    legacy 'Friday, June 05, 2026' day-name prefix.
    """
    for fmt in ("%B %d, %Y", "%A, %B %d, %Y"):
        try:
            return datetime.strptime(date_raw, fmt).strftime("%B %d, %Y")
        except (ValueError, TypeError):
            continue
    return None


@app.route("/sitemap.xml")
def sitemap():
    """Dynamic sitemap: static pages + hubs + every archived edition.

    Editions are the site's primary content, so each one is listed (with a
    lastmod) to give crawlers the full set of indexable URLs.
    """
    editions = []
    seen = set()
    for n in get_archive_newsletters():
        clean = _archive_display_date(n["date"])
        if not clean or clean in seen:
            continue
        seen.add(clean)
        created = n.get("created_at")
        editions.append({
            "date": clean,
            "lastmod": time.strftime("%Y-%m-%d", time.gmtime(created)) if created else None,
        })
    xml = render_template("sitemap.xml", editions=editions)
    return Response(xml, mimetype="application/xml")


@app.route("/admin/subscriber-table")
@app.route("/admin")
@require_role("viewer")
def admin():
    from admin_auth import get_current_admin
    from urllib.parse import urlencode
    from db import FREQUENCIES
    user = get_current_admin()
    role = user["role"] if user else "viewer"

    # ── Read + validate filters ─────────────────────────────────────────
    region_filter = request.args.get("region", "").strip()
    if region_filter not in REGIONS:
        region_filter = ""
    freq_filter = request.args.get("frequency", "").strip()
    if freq_filter not in FREQUENCIES:
        freq_filter = ""
    pref_filter = request.args.get("preferences", "").strip()
    if pref_filter not in ("default", "custom"):
        pref_filter = ""
    q_filter = request.args.get("q", "").strip()[:120]
    date_from_str = request.args.get("from", "").strip()
    date_to_str = request.args.get("to", "").strip()

    def _parse_day(value, end_of_day=False):
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d")
        except (ValueError, TypeError):
            return None
        ts = int(parsed.timestamp())
        return ts + 86399 if end_of_day else ts

    # If the user picked an inverted range, swap the raw strings so both dates
    # are interpreted against the correct day boundary.
    if date_from_str and date_to_str and date_from_str > date_to_str:
        date_from_str, date_to_str = date_to_str, date_from_str
    date_from = _parse_day(date_from_str)
    date_to = _parse_day(date_to_str, end_of_day=True)

    filters = dict(region=region_filter or None, frequency=freq_filter or None,
                   preferences=pref_filter or None, q=q_filter or None,
                   date_from=date_from, date_to=date_to)

    status = request.args.get("status", "confirmed")
    if status not in ("confirmed", "pending"):
        status = "confirmed"
    def positive_int(value, default):
        try:
            return max(1, int(value))
        except (ValueError, TypeError):
            return default
    per_page = positive_int(request.args.get("per_page"), 25)
    if per_page not in (25, 50, 100):
        per_page = 25
    counts = get_filtered_subscriber_counts(**filters)
    confirmed_count = counts["confirmed"]
    pending_count = counts["pending"]
    total = counts["total"]
    matching = counts[status]
    pages = max(1, (matching + per_page - 1) // per_page)
    page = min(positive_int(request.args.get("page"), 1), pages)
    offset = (page - 1) * per_page
    rows = get_subscribers_filtered(**filters, status=status, limit=per_page, offset=offset)
    # Fetch the latest confirmation outcome only for the visible page.
    recent_notifications = {}
    if rows:
        conn = get_db()
        try:
            ids = [row["id"] for row in rows]
            placeholders = ",".join("?" for _ in ids)
            recent_notifications = {row["subscriber_id"]: dict(row) for row in conn.execute(
                "SELECT subscriber_id, status, error_message, created_at FROM notifications "
                "WHERE id IN (SELECT MAX(id) FROM notifications WHERE kind='confirmation' "
                f"AND subscriber_id IN ({placeholders}) GROUP BY subscriber_id)", ids)}
        finally:
            conn.close()

    def subscriber_url(**changes):
        params = request.args.to_dict()
        params.pop("page", None)
        params.update(status=status, per_page=per_page)
        params.update(changes)
        return "/admin?" + urlencode(params)

    pagination = dict(status=status, page=page, pages=pages, per_page=per_page,
        matching=matching, first=offset + 1 if matching else 0, last=min(offset + per_page, matching),
        tabs={name: subscriber_url(status=name, page=1) for name in ("confirmed", "pending")},
        links=[{"number": n, "url": subscriber_url(page=n)} for n in
               sorted({1, pages, *range(max(1, page - 2), min(pages, page + 2) + 1)})],
        previous=subscriber_url(page=page-1) if page > 1 else None,
        next=subscriber_url(page=page+1) if page < pages else None)

    # Region breakdown (always overall, not affected by the current filters)
    region_counts = get_subscriber_region_counts()
    region_stats_html = ""
    for region in REGIONS:
        count = region_counts.get(region, 0)
        if count > 0:
            region_stats_html += f'<div class="stat-box"><div class="number">{count}</div><div class="label">{html_m.escape(region)}</div></div>'

    def pref_status(row):
        """'Custom' once the subscriber has ever saved preferences, else 'Default'."""
        return "Custom" if row.get("preferences_updated_at") else "Default"

    # Subscriber rows as structured dicts (template loops over these).
    confirmed_rows = []
    pending_rows = []
    confirmed_serial = offset
    pending_serial = offset
    for r in rows:
        created = datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d %H:%M") if r["created_at"] else "-"
        entry = {
            "id": r["id"],
            "email": r["email"],
            "redacted": _redact_email(r["email"]),
            "region": r["region"] or "—",
            "frequency": r["frequency"] or "daily",
            "pref_status": pref_status(r),
            "created": created,
            "last_confirmation": recent_notifications.get(r["id"]),
        }
        if r["confirmed"] == 1:
            confirmed_serial += 1
            entry["serial"] = confirmed_serial
            entry["confirmed_at"] = datetime.fromtimestamp(r["confirmed_at"]).strftime("%Y-%m-%d %H:%M") if r["confirmed_at"] else "-"
            confirmed_rows.append(entry)
        else:
            pending_serial += 1
            entry["serial"] = pending_serial
            pending_rows.append(entry)

    if request.path == "/admin/subscriber-table":
        return jsonify(html=render_template("_admin_subscribers.html", role=role,
            confirmed=confirmed_count, pending=pending_count, confirmed_rows=confirmed_rows,
            pending_rows=pending_rows, pagination=pagination),
            confirmed=confirmed_count, pending=pending_count, total=total)

    # Monthly signups (always overall)
    monthly_signups = get_signup_counts_by_month(12)

    # Quick date-range presets that keep the other filters intact.
    def _preset(extra):
        params = {"status": status, "per_page": per_page}
        if region_filter:
            params["region"] = region_filter
        if freq_filter:
            params["frequency"] = freq_filter
        if pref_filter:
            params["preferences"] = pref_filter
        if q_filter:
            params["q"] = q_filter
        params.update(extra)
        return "/admin" + ("?" + urlencode(params) if params else "")

    today = datetime.now()
    presets = [
        {"label": "Last 7 days", "url": _preset({"from": (today - timedelta(days=6)).strftime("%Y-%m-%d"), "to": today.strftime("%Y-%m-%d")})},
        {"label": "Last 30 days", "url": _preset({"from": (today - timedelta(days=29)).strftime("%Y-%m-%d"), "to": today.strftime("%Y-%m-%d")})},
        {"label": "This month", "url": _preset({"from": today.replace(day=1).strftime("%Y-%m-%d"), "to": today.strftime("%Y-%m-%d")})},
        {"label": "This year", "url": _preset({"from": today.replace(month=1, day=1).strftime("%Y-%m-%d"), "to": today.strftime("%Y-%m-%d")})},
        {"label": "All time", "url": _preset({})},
    ]

    has_filters = bool(region_filter or freq_filter or pref_filter or q_filter
                       or date_from_str or date_to_str)

    # Source stats
    all_sources = get_all_sources()
    active_sources = sum(1 for s in all_sources if s["status"] == "active")
    pending_sources = len(get_pending_community_sources())

    return render_template("admin.html",
        role=role,
        confirmed=confirmed_count, pending=pending_count, total=total,
        confirmed_rows=confirmed_rows, pending_rows=pending_rows,
        pagination=pagination,
        region_stats=region_stats_html,
        monthly_signups=monthly_signups,
        active_sources=active_sources,
        pending_sources=pending_sources,
        regions=REGIONS,
        frequencies=["daily", "every_2_days", "weekly", "monthly"],
        filters={"region": region_filter, "frequency": freq_filter,
                 "preferences": pref_filter, "q": q_filter,
                 "from": date_from_str, "to": date_to_str},
        presets=presets,
        has_filters=has_filters)


@app.route("/admin/preferences")
@require_role("moderator")
def admin_preferences():
    """Aggregate view of what confirmed subscribers have selected."""
    stats = get_preference_stats()
    total = stats["confirmed_total"]

    topic_rows = []
    for t in TOPIC_DEFS:
        data = stats["topics"].get(t["key"], {"enabled": 0, "total": total})
        topic_rows.append({
            **t,
            "enabled": data["enabled"],
            "total": data["total"],
            "disabled": max(data["total"] - data["enabled"], 0),
            "percent": round((data["enabled"] / data["total"]) * 100)
                       if data["total"] else 0,
        })
    topic_map = {t["key"]: t for t in topic_rows}

    source_rows = []
    for key, data in stats["sources"].items():
        source_rows.append({
            "key": key,
            "name": data["name"],
            "source_type": data["source_type"],
            "default": data["default"],
            "enabled": data["enabled"],
            "total": data["total"],
            "disabled": max(data["total"] - data["enabled"], 0),
            "percent": round((data["enabled"] / data["total"]) * 100)
                       if data["total"] else 0,
        })
    source_rows.sort(key=lambda r: (-r["enabled"], r["name"].lower()))

    region_rows = [
        {"name": region, "count": stats["regions"].get(region, 0)}
        for region in REGIONS
    ]
    frequency_rows = [
        {"key": key, "label": label,
         "count": stats["frequencies"].get(key, 0)}
        for key, label in FREQUENCY_OPTIONS
    ]

    return render_template(
        "admin_preferences.html",
        total=total,
        default_count=stats["default_count"],
        custom_count=stats["custom_count"],
        custom_percent=round((stats["custom_count"] / total) * 100) if total else 0,
        topic_rows=topic_rows,
        source_rows=source_rows,
        region_rows=region_rows,
        frequency_rows=frequency_rows,
        spotlight_count=topic_map["spotlight"]["enabled"],
        hadith_count=topic_map["hadith"]["enabled"],
        friday_count=topic_map["friday"]["enabled"],
    )


@app.route("/admin/subscribers/<int:subscriber_id>")
@require_role("moderator")
def admin_subscriber_detail(subscriber_id):
    """View and edit one subscriber's preferences on their behalf."""
    from admin_auth import get_current_admin

    user = get_current_admin()
    role = user["role"] if user else "admin"

    row = get_subscriber_by_id(subscriber_id)
    if not row:
        abort(404)
    sub = dict(row)
    sub.pop("token", None)  # never expose the subscriber's secret link token

    prefs = get_preferences(subscriber_id)
    topic_rows = []
    for t in TOPIC_DEFS:
        enabled = prefs.get("topic", {}).get(t["key"], t["default"])
        topic_rows.append({**t, "enabled": bool(enabled)})

    source_toggles = _source_toggle_list(prefs)
    custom_sources = get_custom_sources_for_subscriber(subscriber_id)

    def fmt(ts):
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "—"

    for cs in custom_sources:
        cs["created"] = fmt(cs.get("created_at"))
        cs["reviewed"] = fmt(cs.get("reviewed_at"))

    audit = get_admin_audit_for_subscriber(subscriber_id, limit=8)
    for entry in audit:
        try:
            details = json.loads(entry.get("details") or "{}")
        except (ValueError, TypeError):
            details = {}
        entry["summary"] = details.get("summary") or ""
        entry["created"] = fmt(entry.get("created_at"))

    return render_template(
        "admin_subscriber.html",
        sub=sub,
        email_display=sub["email"] if role == "admin" else _redact_email(sub["email"]),
        email_masked=role != "admin",
        topic_rows=topic_rows,
        source_toggles=source_toggles,
        custom_sources=custom_sources,
        regions=REGIONS,
        frequency_options=FREQUENCY_OPTIONS,
        selected_region=sub.get("region") or "South Asia",
        selected_frequency=sub.get("frequency") or "daily",
        created=fmt(sub.get("created_at")),
        confirmed_at=fmt(sub.get("confirmed_at")),
        prefs_updated=fmt(sub.get("preferences_updated_at")),
        audit=audit,
        message=request.args.get("message"),
        error=request.args.get("error"),
    )


@app.route("/admin/subscribers/<int:subscriber_id>/preferences", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_subscriber_preferences_save(subscriber_id):
    """Save preference changes made by an admin/moderator on a subscriber's behalf."""
    from admin_auth import get_current_admin

    user = get_current_admin() or {"id": None, "username": "legacy-env", "role": "admin"}

    if request.form.get("admin_prefs") != "1":
        return Response("<h1>400 — Bad Request</h1>", 400)

    row = get_subscriber_by_id(subscriber_id)
    if not row:
        abort(404)
    sub = dict(row)

    old_prefs = get_preferences(subscriber_id)
    old_region = sub.get("region") or "South Asia"
    old_frequency = sub.get("frequency") or "daily"

    selected_topics = set(request.form.getlist("topic"))
    selected_sources = set(request.form.getlist("source"))
    source_toggles = _source_toggle_list(old_prefs)
    source_labels = {s["key"]: s["name"] for s in source_toggles}
    topic_labels = {t["key"]: t["label"] for t in TOPIC_DEFS}

    changes = []
    summary_bits = []

    for t in TOPIC_DEFS:
        key = t["key"]
        old = bool(old_prefs.get("topic", {}).get(key, t["default"]))
        new = key in selected_topics
        if old != new:
            changes.append(("topic", key, new))
            summary_bits.append(
                f"{'Enabled' if new else 'Disabled'} topic “{topic_labels[key]}”"
            )

    for s in source_toggles:
        key = s["key"]
        old = bool(s["enabled"])
        new = key in selected_sources
        if old != new:
            changes.append(("source", key, new))
            summary_bits.append(
                f"{'Enabled' if new else 'Disabled'} source “{source_labels[key]}”"
            )

    new_region = request.form.get("region", "").strip()
    if new_region not in REGIONS:
        new_region = old_region
    new_frequency = request.form.get("frequency", "").strip()
    if new_frequency not in FREQUENCIES:
        new_frequency = old_frequency

    region_changed = new_region != old_region
    frequency_changed = new_frequency != old_frequency
    if region_changed:
        summary_bits.append(f"Region: {old_region} → {new_region}")
    if frequency_changed:
        summary_bits.append(
            f"Frequency: {old_frequency.replace('_', ' ')} → {new_frequency.replace('_', ' ')}"
        )

    if not summary_bits:
        return redirect(f"/admin/subscribers/{subscriber_id}?message=No changes to save.")

    update_preferences_bulk(subscriber_id, changes)
    if region_changed:
        update_subscriber_region(sub["email"], new_region)
    if frequency_changed:
        update_subscriber_frequency(sub["email"], new_frequency)
    mark_preferences_updated(subscriber_id)

    log_admin_action(
        user.get("id"), user.get("username") or "unknown",
        "update_preferences", "subscriber", subscriber_id,
        {
            "summary": "; ".join(summary_bits),
            "changes": [
                {"type": ptype, "key": key, "new": new}
                for ptype, key, new in changes
            ],
            "region": {"old": old_region, "new": new_region} if region_changed else None,
            "frequency": {"old": old_frequency, "new": new_frequency} if frequency_changed else None,
        },
    )

    return redirect(f"/admin/subscribers/{subscriber_id}?message=Preferences saved.")


@app.route("/admin/subscribers/<int:subscriber_id>/reset-preferences", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_subscriber_preferences_reset(subscriber_id):
    """Restore a subscriber's topics/sources to platform defaults."""
    from admin_auth import get_current_admin

    user = get_current_admin() or {"id": None, "username": "legacy-env", "role": "admin"}

    row = get_subscriber_by_id(subscriber_id)
    if not row:
        abort(404)

    reset_subscriber_preferences(subscriber_id)
    log_admin_action(
        user.get("id"), user.get("username") or "unknown",
        "reset_preferences", "subscriber", subscriber_id,
        {"summary": "Reset topics and sources to platform defaults"},
    )
    return redirect(
        f"/admin/subscribers/{subscriber_id}?message=Preferences reset to defaults."
    )


@app.route("/admin/rss")
@require_role("viewer")
def admin_rss():
    """RSS read stats: totals plus a per-edition breakdown."""
    return render_template("admin_rss.html", stats=get_rss_stats())


@app.route("/admin/sources")
@require_role("moderator")
def admin_sources():
    """Admin page to manage all sources — active and removed, in two tables."""
    all_src = get_all_sources()

    active_rows_html = ""
    removed_rows_html = ""
    active_serial = 0
    removed_serial = 0
    for s in all_src:
        if s["status"] == "disabled":
            removed_serial += 1
            removed_rows_html += f"""
            <tr>
                <td>{removed_serial}</td>
                <td><strong>{html_m.escape(str(s['name']))}</strong></td>
                <td style="color:#666;font-size:11px;word-break:break-all;max-width:250px;">{html_m.escape(str(s['url'] or ''))}</td>
                <td>{s['source_type']}</td>
                <td>{s['fetch_limit']}</td>
                <td>
                    <span class="btn-group">
                    <form method="POST" action="/admin/sources/toggle" style="display:inline;">
                        <input type="hidden" name="source_id" value="{s["id"]}">
                        <input type="hidden" name="action" value="enable">
                        <button type="submit" class="btn btn-restore btn-sm btn-action">Restore</button>
                    </form>
                    <form method="POST" action="/admin/sources/delete" style="display:inline;" onsubmit="return confirm('Permanently delete source \'{html_m.escape(str(s['name']))}\'?');">
                        <input type="hidden" name="source_id" value="{s["id"]}">
                        <button type="submit" class="btn btn-remove btn-sm btn-action">Clear</button>
                    </form>
                    </span>
                </td>
            </tr>"""
        else:
            active_serial += 1
            active_rows_html += f"""
            <tr>
                <td>{active_serial}</td>
                <td><strong>{html_m.escape(str(s['name']))}</strong></td>
                <td style="color:#666;font-size:11px;word-break:break-all;max-width:250px;">{html_m.escape(str(s['url'] or ''))}</td>
                <td>{s['source_type']}</td>
                <td>{s['fetch_limit']}</td>
                <td>
                    <form method="POST" action="/admin/sources/toggle" style="display:inline;">
                        <input type="hidden" name="source_id" value="{s["id"]}">
                        <input type="hidden" name="action" value="disable">
                        <button type="submit" class="btn btn-remove btn-sm btn-action">Remove</button>
                    </form>
                </td>
            </tr>"""

    active_count = sum(1 for s in all_src if s["status"] == "active")
    disabled_count = sum(1 for s in all_src if s["status"] == "disabled")

    return render_template("admin_sources.html",
        active_rows=active_rows_html,
        removed_rows=removed_rows_html,
        active_count=active_count,
        disabled_count=disabled_count,
        message=request.args.get("message", None),
    )


@app.route("/admin/sources/toggle", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_sources_toggle():
    """Enable or disable a source."""
    source_id = int(request.form.get("source_id", 0))
    action = request.form.get("action", "")

    if action == "disable":
        disable_source(source_id)
    elif action == "enable":
        enable_source(source_id)

    return redirect("/admin/sources")


@app.route("/admin/sources/delete", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_sources_delete():
    """Permanently delete a single removed source."""
    source_id = int(request.form.get("source_id", 0))
    if source_id:
        delete_source(source_id)
    return redirect("/admin/sources")


@app.route("/admin/sources/clear-removed", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_sources_clear_removed():
    """Permanently delete all removed sources."""
    deleted = clear_disabled_sources()
    return redirect(f"/admin/sources?message=Cleared {deleted} removed source(s).")


@app.route("/admin/community-sources")
@require_role("moderator")
def admin_community_sources():
    """Admin page to add sources and approve/reject pending submissions."""
    message = request.args.get("message", None)

    # Get pending community sources
    pending = get_pending_community_sources()

    # Build pending approvals HTML with serial numbers
    pending_html = ""
    pending_serial = 0
    for s in pending:
        pending_serial += 1
        created = datetime.fromtimestamp(s["created_at"]).strftime("%Y-%m-%d %H:%M") if s["created_at"] else "-"
        type_badge = "RSS" if s["source_type"] == "rss" else "Page"
        name = s["source_name"] or s["source_url"]
        pending_html += f"""
        <tr>
            <td>{pending_serial}</td>
            <td><strong>{html_m.escape(str(name))}</strong></td>
            <td style="color:#666;font-size:11px;word-break:break-all;">{html_m.escape(str(s['source_url']))}</td>
            <td>{type_badge}</td>
            <td>{html_m.escape(str(s['subscriber_email']))}</td>
            <td>{created}</td>
            <td>
                <form method="POST" action="/admin/community-sources/review" style="display:inline;">
                    <input type="hidden" name="source_id" value="{s['id']}">
                    <input type="hidden" name="action" value="approved">
                    <button type="submit" class="btn-approve">Approve</button>
                </form>
                <form method="POST" action="/admin/community-sources/review" style="display:inline;">
                    <input type="hidden" name="source_id" value="{s['id']}">
                    <input type="hidden" name="action" value="rejected">
                    <button type="submit" class="btn-reject">Reject</button>
                </form>
            </td>
        </tr>"""

    return render_template("admin_add_source.html",
        message=message,
        pending_rows=pending_html,
        pending_count=len(pending),
    )


@app.route("/admin/community-sources/add", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_community_sources_add():
    """Add a new source from the admin form (goes directly to newsletter_sources as active)."""
    name = request.form.get("name", "").strip()
    url = request.form.get("url", "").strip()

    if not name or not url:
        return redirect("/admin/community-sources")

    # Add directly to newsletter_sources as active (admin-added, platform source)
    try:
        admin_add_source(name, url, "rss", 6)
        return redirect("/admin/community-sources?message=Source added successfully!")
    except Exception:
        return redirect("/admin/community-sources?message=Error adding source.")


@app.route("/admin/community-sources/review", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_community_sources_review():
    """Approve or reject a community source submission."""
    source_id = int(request.form.get("source_id", 0))
    action = request.form.get("action", "")
    if action not in ("approved", "rejected"):
        return "Invalid action", 400
    if not source_id:
        return "Missing source ID", 400

    review_community_source(source_id, action)
    msg = "Source approved!" if action == "approved" else "Source rejected."
    return redirect(f"/admin/community-sources?message={msg}")


# ── Admin Feedback ────────────────────────────────────────────────────


@app.route("/admin/feedback")
@require_role("moderator")
def admin_feedback():
    """Admin feedback review queue — show all feedback with status filter."""
    status_filter = request.args.get("status", "new")
    from db import FEEDBACK_STATUSES
    if status_filter not in FEEDBACK_STATUSES:
        status_filter = None

    feedback_items = get_all_feedback(status=status_filter, limit=200)
    counts = get_feedback_counts()
    total = sum(counts.values())

    items_html = ""
    from datetime import datetime as _dt
    for fb in feedback_items:
        created = _dt.fromtimestamp(fb["created_at"]).strftime("%Y-%m-%d %H:%M") if fb["created_at"] else "-"
        email_col = html_m.escape(fb["email"]) if fb["email"] else '<span style="color:#9aa1a9;">(anonymous)</span>'
        category_labels = {
            "bug": '<span class="badge" style="background:#fbeae8;color:#b3261e;">Bug</span>',
            "broken_link": '<span class="badge" style="background:#f6eed7;color:#7d5a08;">Broken Link</span>',
            "content_issue": '<span class="badge" style="background:#e8ecf7;color:#1d4ed8;">Content Issue</span>',
            "suggestion": '<span class="badge" style="background:#e4f2ec;color:#0a5f41;">Suggestion</span>',
            "other": '<span class="badge" style="background:#e2e3e5;color:#383d41;">Other</span>',
        }.get(fb["category"], fb["category"])
        status_badges = {
            "new": '<span class="badge" style="background:#f6eed7;color:#7d5a08;">New</span>',
            "read": '<span class="badge" style="background:#e2e3e5;color:#383d41;">Read</span>',
            "resolved": '<span class="badge" style="background:#e4f2ec;color:#0a5f41;">Resolved</span>',
            "rejected": '<span class="badge" style="background:#fbeae8;color:#b3261e;">Rejected</span>',
        }.get(fb["status"], fb["status"])
        msg_preview = html_m.escape(fb["message"][:120]) + ("…" if len(fb["message"]) > 120 else "")
        next_status_options = [
            ("read", "Mark Read"),
            ("resolved", "Resolve"),
            ("rejected", "Reject"),
        ]
        buttons = ""
        for val, label in next_status_options:
            if val == fb["status"]:
                continue
            buttons += (
                f'<form method="POST" action="/admin/feedback/{fb["id"]}/review" style="display:inline;">'
                f'<input type="hidden" name="status" value="{val}">'
                f'<button type="submit" class="btn-{"approve" if val == "resolved" else "reject" if val == "rejected" else "remove"}">{label}</button>'
                f'</form>'
            )
        items_html += (
            f'<tr>'
            f'<td>#{fb["id"]}</td>'
            f'<td>{category_labels}</td>'
            f'<td style="font-size:13px;max-width:320px;word-break:break-word;">{msg_preview}</td>'
            f'<td style="font-size:12px;">{email_col}</td>'
            f'<td style="white-space:nowrap;">{created}</td>'
            f'<td>{status_badges}</td>'
            f'<td>{buttons}</td>'
            f'</tr>'
        )

    return render_template("admin_feedback.html",
        feedback_rows=items_html,
        total=total,
        counts=counts,
        current_status=status_filter,
    )


@app.route("/admin/feedback/<int:feedback_id>/review", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_feedback_review(feedback_id):
    """Update a feedback item's status."""
    new_status = request.form.get("status", "")
    from db import FEEDBACK_STATUSES
    if new_status not in FEEDBACK_STATUSES or not feedback_id:
        return redirect("/admin/feedback")
    update_feedback_status(feedback_id, new_status)
    return redirect("/admin/feedback")


# Evergreen "Hub" themes for the archive. Each hub maps to a set of keywords
# that are matched (case-insensitively) against an edition's stored HTML.
# Keep keywords specific to avoid false positives from generic substrings.
ARCHIVE_HUBS = [
    {"key": "ai", "label": "AI & Agents",
     "keywords": ["OpenAI", "Anthropic", "ChatGPT", "LLM", "artificial intelligence",
                  "machine learning", "AI agent"]},
    {"key": "startups", "label": "Startups & Funding",
     "keywords": ["funding", "Series A", "Series B", "raises", "acquisition",
                  "IPO", "valuation"]},
    {"key": "devtools", "label": "Dev Tools & Engineering",
     "keywords": ["open source", "GitHub", "developer", "framework",
                  "Kubernetes", "API"]},
    {"key": "security", "label": "Security",
     "keywords": ["security", "vulnerability", "breach", "malware",
                  "ransomware", "exploit"]},
    {"key": "bigtech", "label": "Big Tech",
     "keywords": ["Google", "Microsoft", "Apple", "Meta", "Nvidia", "Amazon"]},
    {"key": "cloud", "label": "Cloud & Infrastructure",
     "keywords": ["cloud", "AWS", "Azure", "serverless", "datacenter"]},
]


def _hub_for_key(key):
    """Return the Hub definition for a key, or None when not a known hub."""
    if not key:
        return None
    for h in ARCHIVE_HUBS:
        if h["key"] == key:
            return h
    return None


@app.route("/archive")
def archive_listing():
    """Archive page — list all past newsletter editions grouped by month/year.

    Supports an optional ``?topic=<hub-key>`` filter that turns the archive
    into an evergreen "Hub" view for a recurring theme (e.g. AI, Security).
    With no topic the page behaves exactly as before.
    """
    newsletters = get_archive_newsletters()

    # Optional Hub filter. Server-rendered so hub URLs are crawlable.
    topic_key = request.args.get("topic", "").strip().lower()
    hub = _hub_for_key(topic_key)
    if hub:
        matching_dates = get_archive_dates_matching_keywords(hub["keywords"])
        newsletters = [n for n in newsletters if n["date"] in matching_dates]

    # Group by year-month
    from collections import defaultdict
    grouped = defaultdict(list)
    date_tree = defaultdict(set)
    for n in newsletters:
        # date format: "June 05, 2026" (preferred) or "Friday, June 05, 2026" (legacy)
        date_raw = n["date"]
        try:
            # Try without day name first
            dt = datetime.strptime(date_raw, "%B %d, %Y")
        except ValueError:
            try:
                # Try with day name prefix
                dt = datetime.strptime(date_raw, "%A, %B %d, %Y")
            except ValueError:
                key = date_raw
                grouped[key].append(n)
                date_tree[key[:4]].add(key)
                continue
        year = dt.strftime("%Y")
        month = dt.strftime("%B")
        key = f"{month} {year}"
        date_tree[year].add(month)
        
        # Store a clean display date (without day name) for the template
        n["date"] = dt.strftime("%B %d, %Y")
        grouped[key].append(n)
    
    # Sort the tree
    sorted_date_tree = {y: sorted(list(months), key=lambda m: datetime.strptime(m, "%B"), reverse=True) 
                       for y, months in sorted(date_tree.items(), reverse=True)}

    return render_template("archive.html", grouped=grouped, total=len(newsletters),
                           date_tree=sorted_date_tree, hubs=ARCHIVE_HUBS, hub=hub)


@app.route("/api/archive/search")
def api_archive_search():
    query = request.args.get("q", "").strip()
    month_year = request.args.get("month_year", "").strip() # Format: "September 2026"
    topic = request.args.get("topic", "").strip().lower()
    
    conn = get_db()
    
    sql = "SELECT date, article_count FROM newsletter_archive WHERE 1=1"
    params = []
    
    if month_year:
        # Stored dates look like "September 19, 2026" (or legacy
        # "Friday, June 05, 2026"), so matching a plain "September 2026"
        # suffix never hits. Allow anything between the month and the year.
        pattern = "%" + "%".join(month_year.split()) + "%"
        sql += " AND date LIKE ?"
        params.append(pattern)
    
    # Hub filter: match any of the hub's keywords against the stored HTML.
    hub = _hub_for_key(topic)
    if hub:
        clause = " OR ".join("html_content LIKE ?" for _ in hub["keywords"])
        sql += f" AND ({clause})"
        params.extend(f"%{kw}%" for kw in hub["keywords"])
        
    if query:
        # Search in the full HTML content
        sql += " AND html_content LIKE ?"
        params.append(f"%{query}%")
    
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    
    results = []
    for r in sorted(rows, key=lambda r: archive_date_sort_key(r["date"]), reverse=True):
        results.append({
            "date": r["date"],
            "article_count": r["article_count"]
        })
        
    return jsonify({"results": results})





def _email_body_inner(html):
    """Return only the content between <body>...</body> of a full email document.

    Injected into a site page, a nested <body> start tag would merge its own
    inline attributes (background:#eceeea, color:#1a1d21, margin/padding) onto
    the page's real <body> element, pinning the page to the email's light
    palette in both themes. Stripping the shell keeps the embedded edition
    neutral so the site theme applies.
    """
    if not html:
        return html
    import re
    body_match = re.search(r"<body[^>]*>(.*?)</body>", html, re.DOTALL)
    return body_match.group(1).strip() if body_match else html


@app.route("/archive/<date_str>")
def archive_detail(date_str):
    """View a specific archived newsletter edition."""
    # date_str format: "June-05-2026" (URL-friendly) or "Friday,-June-05,-2026" (legacy)
    try:
        dt = datetime.strptime(date_str, "%B-%d-%Y")
    except ValueError:
        try:
            dt = datetime.strptime(date_str, "%A,-%B-%d-%Y")
        except ValueError:
            date_formatted = date_str.replace("-", " ").replace(",", "")
            newsletter = get_archived_newsletter(date_formatted)
            if not newsletter:
                return render_template("archive.html", grouped={}, total=0,
                                       error="Edition not found.", date_tree={},
                                       hubs=ARCHIVE_HUBS, hub=None), 404
            newsletter = dict(newsletter)
            newsletter["html_content"] = _email_body_inner(newsletter["html_content"])
            return render_template("archive_detail.html", newsletter=newsletter, date_str=date_formatted)
    date_formatted = dt.strftime("%B %d, %Y")
    newsletter = get_archived_newsletter(date_formatted)
    if not newsletter:
        return render_template("archive.html", grouped={}, total=0,
                               error="Edition not found.", date_tree={},
                               hubs=ARCHIVE_HUBS, hub=None), 404
    newsletter = dict(newsletter)
    newsletter["html_content"] = _email_body_inner(newsletter["html_content"])
    return render_template("archive_detail.html", newsletter=newsletter, date_str=date_formatted)


@app.route("/preview")
def preview():
    import os
    preview_path = os.path.join(os.path.dirname(__file__), "preview.html")
    if os.path.exists(preview_path):
        with open(preview_path, "r", encoding="utf-8") as f:
            newsletter_html = f.read()
        # Extract body content from the preview HTML
        inner = _email_body_inner(newsletter_html)
        return render_template("sample.html", newsletter_html=inner)
    return "<p style='color:#888;text-align:center;padding:40px;'>No preview available yet. Run the pipeline first.</p>", 404


BANNER_COLORS = [
    ("plum", "Plum"),
    ("green", "Green"),
    ("gold", "Gold"),
    ("rust", "Rust"),
    ("blue", "Blue"),
]


def _source_toggle_list(prefs=None):
    """One unified list of source toggles for the preferences page.

    Returns [{name, key, enabled, source_type}], one row per active source.
    Platform sources (admin-added) are on by default; sources added by other
    subscribers are off until the subscriber enables them. There is no
    community/default split any more."""
    toggles = []
    for s in get_all_active_sources():
        key = source_name_to_key(s["name"])
        default_enabled = s.get("added_by_subscriber_id") is None
        enabled = default_enabled
        if prefs:
            enabled = prefs.get("source", {}).get(key, default_enabled)
        toggles.append({
            "name": s["name"],
            "key": key,
            "enabled": bool(enabled),
            "source_type": s.get("source_type") or "rss",
        })
    toggles.sort(key=lambda t: t["name"].lower())
    return toggles


@app.route("/preferences")
def preferences_page():
    token = request.args.get("token", "")
    row = _subscriber_from_token(token)
    if not row:
        # Only a valid personalized link can open the settings form.
        toggles = _source_toggle_list(None)
        if not token:
            return render_template("preferences.html", error=None, email="", prefs=None,
                                   show_resend=True, cards=[], source_toggles=toggles)
        return render_template("preferences.html", error="Please use the link from your email.",
                               email="", prefs=None, cards=[], source_toggles=toggles)
    prefs = get_preferences(row["id"])
    return render_template("preferences.html", email=row["email"], token=token, prefs=prefs,
                           cards=get_visible_layout(),
                           source_toggles=_source_toggle_list(prefs))


@app.route("/api/preferences", methods=["GET"])
def api_get_preferences():
    token = request.args.get("token", "")
    row = _subscriber_from_token(token)
    if not row:
        return jsonify({"error": "Not found"}), 404
    prefs = get_preferences(row["id"])
    full_row = get_subscriber_by_email(row["email"])
    if full_row:
        prefs["region"] = full_row["region"] or "South Asia"
        prefs["frequency"] = full_row["frequency"] or "daily"
    return jsonify({"preferences": prefs})


@app.route("/api/preferences", methods=["POST"])
def api_update_preferences():
    data = request.json or {}
    token = data.get("token", "")
    changes = data.get("changes", [])  # [{"type": "topic", "key": "hadith", "enabled": false}]

    row = _subscriber_from_token(token)
    if not row:
        return jsonify({"error": "Not found"}), 404

    sub_id = row["id"]
    sub_email = row["email"]

    changed = False

    # Handle region update separately
    new_region = data.get("region")
    if new_region:
        from db import REGIONS, update_subscriber_region
        if new_region in REGIONS:
            update_subscriber_region(sub_email, new_region)
            changed = True

    # Handle frequency update separately (single value, not a changes[] toggle)
    new_frequency = data.get("frequency")
    if new_frequency:
        from db import FREQUENCIES, update_subscriber_frequency
        if new_frequency in FREQUENCIES:
            update_subscriber_frequency(sub_email, new_frequency)
            changed = True

    for ch in changes:
        update_preference(sub_id, ch["type"], ch["key"], ch["enabled"])
        changed = True

    # Saving anything moves the subscriber out of the "Default" preferences
    # bucket and cancels any pending default-preferences reminder.
    if changed:
        mark_preferences_updated(sub_id)

    return jsonify({"message": "Preferences saved!"})


@app.route("/api/custom-source/check", methods=["POST"])
def api_check_custom_source():
    """Check if a URL has a valid RSS/Atom feed or is a scrapable page."""
    data = request.json or {}
    token = data.get("token", "")
    url = data.get("url", "").strip()

    cl_ip = _client_ip()
    if cl_ip and rate_limit_check(f"check-ip:{cl_ip}", 30, 3600):
        return jsonify({"error": "Too many requests. Please try again later."}), 429

    if not url:
        return jsonify({"error": "URL required"}), 400

    # Authenticate subscriber
    row = _subscriber_from_token(token)
    if not row:
        return jsonify({"error": "Not found"}), 404

    sub_id = row["id"]

    # Try to validate the source
    try:
        import requests as req
        from urllib.parse import urlparse
        import ipaddress

        # SSRF protection: validate URL scheme and block internal/private IPs
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return jsonify({"error": "URL must start with http:// or https://"}), 400

        # Resolve hostname and check for private/internal IPs
        import socket
        try:
            resolved = socket.getaddrinfo(parsed.hostname, None)
            for family, _, _, _, sockaddr in resolved:
                ip = ipaddress.ip_address(sockaddr[0])
                if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
                    return jsonify({"error": "Invalid URL"}), 400
        except socket.gaierror:
            return jsonify({"error": "Could not resolve hostname. Please check the URL."}), 400

        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; HalalTechDaily/1.0; +https://halaltechdaily.xyz)",
            "Accept": "application/rss+xml, application/xml, text/xml, application/json, text/html, */*",
        }
        resp = req.get(url, timeout=10, headers=headers, allow_redirects=False)
        if resp.status_code != 200:
            return jsonify({"error": f"Website returned status {resp.status_code}. URL may be invalid."}), 400

        content_type = resp.headers.get("Content-Type", "").lower()
        text = resp.text[:5000]  # Check first 5000 chars

        # Check for RSS/Atom feed
        is_feed = any(tag in text for tag in ["<rss", "<feed", "<channel", "xmlns=\"http://purl.org/rss"])
        if is_feed or "xml" in content_type:
            # Extract feed title
            import re
            title_match = re.search(r'<title>(.*?)</title>', text, re.DOTALL)
            source_name = title_match.group(1).strip() if title_match else url.split("/")[2]
            source_key, was_new, reason = add_custom_source(sub_id, source_name, url, "rss")
            if was_new:
                return jsonify({
                    "ok": True,
                    "source_type": "rss",
                    "source_name": source_name,
                    "source_key": source_key,
                    "pending": True,
                    "message": f"'{source_name}' submitted for review! It'll appear in Sources once approved."
                })
            else:
                if reason == "pending_other":
                    message = f"'{source_name}' is already pending review by another subscriber. You'll get access once it's approved!"
                elif reason == "already_community":
                    message = f"'{source_name}' is already an approved source!"
                else:
                    message = f"'{source_name}' is already in your sources!"
                return jsonify({
                    "ok": True,
                    "source_type": "rss",
                    "source_name": source_name,
                    "source_key": source_key,
                    "pending": False,
                    "message": message
                })

        # Check if it's a regular webpage (we can try scraping)
        is_html = "<html" in text or "<!doctype" in text or "text/html" in content_type
        if is_html:
            import re
            title_match = re.search(r'<title>(.*?)</title>', text, re.DOTALL)
            source_name = title_match.group(1).strip() if title_match else url.split("/")[2]
            source_key, was_new, reason = add_custom_source(sub_id, source_name, url, "page")
            if was_new:
                return jsonify({
                    "ok": True,
                    "source_type": "page",
                    "source_name": source_name,
                    "source_key": source_key,
                    "pending": True,
                    "message": f"'{source_name}' submitted for review! It'll appear in Sources once approved."
                })
            else:
                if reason == "pending_other":
                    message = f"'{source_name}' is already pending review by another subscriber. You'll get access once it's approved!"
                elif reason == "already_community":
                    message = f"'{source_name}' is already an approved source!"
                else:
                    message = f"'{source_name}' is already in your sources!"
                return jsonify({
                    "ok": True,
                    "source_type": "page",
                    "source_name": source_name,
                    "source_key": source_key,
                    "pending": False,
                    "message": message
                })

        return jsonify({"error": "Could not detect a valid RSS feed or webpage at this URL. Make sure it's a valid website or feed URL."}), 400

    except req.exceptions.Timeout:
        return jsonify({"error": "Website took too long to respond. Please check the URL and try again."}), 400
    except req.exceptions.ConnectionError:
        return jsonify({"error": "Could not connect to this URL. Please check if the website is accessible."}), 400
    except Exception as e:
        return jsonify({"error": f"Error checking URL: {str(e)}"}), 500


@app.route("/api/flag", methods=["POST"])
def api_flag():
    """Submit a flag for a source or topic. Requires token or email auth."""
    data = request.json or {}
    token = data.get("token", "")
    flag_type = data.get("flag_type", "")  # 'source' or 'topic'
    flag_value = data.get("flag_value", "").strip()
    reason = data.get("reason", "").strip()

    cl_ip = _client_ip()
    if cl_ip and rate_limit_check(f"flag-ip:{cl_ip}", 30, 3600):
        return jsonify({"error": "Too many requests. Please try again later."}), 429

    if flag_type not in ("source", "topic"):
        return jsonify({"error": "Invalid flag type. Must be 'source' or 'topic'."}), 400
    if not flag_value:
        return jsonify({"error": "Please enter a value to flag."}), 400

    # Authenticate subscriber
    row = _subscriber_from_token(token)
    if not row:
        return jsonify({"error": "Authentication required. Please use the link from your email."}), 401

    subscriber_email = row["email"]
    add_flagged_item(subscriber_email, flag_type, flag_value, reason)
    return jsonify({"message": "Thanks! Your flag has been submitted for review."})


@app.route("/admin/flags")
@require_role("moderator")
def admin_flags():
    """Admin page to review flagged sources and topics."""
    status_filter = request.args.get("status", "pending")
    if status_filter == "all":
        items = get_flagged_items()
    else:
        items = get_flagged_items(status=status_filter)

    all_items = get_flagged_items() if status_filter != "all" else items
    total_pending = len([i for i in all_items if i["status"] == "pending"])
    total_approved = len([i for i in all_items if i["status"] == "approved"])
    total_rejected = len([i for i in all_items if i["status"] == "rejected"])

    rows_html = ""
    for item in items:
        created = datetime.fromtimestamp(item["created_at"]).strftime("%Y-%m-%d %H:%M") if item["created_at"] else "-"
        reviewed = datetime.fromtimestamp(item["reviewed_at"]).strftime("%Y-%m-%d %H:%M") if item.get("reviewed_at") else "-"
        status_badge = {
            "pending": '<span class="badge pending">Pending</span>',
            "approved": '<span class="badge confirmed">Approved</span>',
            "rejected": '<span class="badge rejected">Rejected</span>',
        }.get(item["status"], item["status"])
        type_label = "Source" if item["flag_type"] == "source" else "Topic"
        reason_display = item.get("reason", "") or "-"
        actions = ""
        if item["status"] == "pending":
            actions = f"""
                <form method="POST" action="/admin/flags/review" style="display:inline;">
                    <input type="hidden" name="flag_id" value="{item['id']}">
                    <input type="hidden" name="action" value="approved">
                    <button type="submit" class="btn-approve">Approve</button>
                </form>
                <form method="POST" action="/admin/flags/review" style="display:inline;">
                    <input type="hidden" name="flag_id" value="{item['id']}">
                    <input type="hidden" name="action" value="rejected">
                    <button type="submit" class="btn-reject">Reject</button>
                </form>
            """
        else:
            actions = f'<span style="color:#666; font-size:12px;">{reviewed}</span>'

        rows_html += f"""
        <tr>
            <td>{item['id']}</td>
            <td>{html_m.escape(str(item['subscriber_email']))}</td>
            <td>{type_label}</td>
            <td><code>{html_m.escape(str(item['flag_value']))}</code></td>
            <td style="color:#888; font-size:12px;">{html_m.escape(str(reason_display))}</td>
            <td>{status_badge}</td>
            <td>{created}</td>
            <td>{actions}</td>
        </tr>"""

    return render_template("admin_flags.html",
        rows=rows_html,
        total_pending=total_pending,
        total_approved=total_approved,
        total_rejected=total_rejected,
        status_filter=status_filter,
    )


@app.route("/admin/flags/review", methods=["POST"])
@require_role("moderator")
@require_same_origin
def admin_flags_review():
    """Approve or reject a flagged item."""
    flag_id = int(request.form.get("flag_id", 0))
    action = request.form.get("action", "")
    if action not in ("approved", "rejected"):
        return "Invalid action", 400
    if not flag_id:
        return "Missing flag ID", 400

    review_flagged_item(flag_id, action)
    return redirect("/admin/flags")


# ── Admin User Management (Admin only) ────────────────────────────

@app.route("/admin/users")
@require_role("admin")
def admin_users():
    """Admin user management page — Admin only."""
    admins = get_all_admins()
    message = request.args.get("message", None)
    error = request.args.get("error", None)

    rows_html = ""
    for a in admins:
        created = datetime.fromtimestamp(a["created_at"]).strftime("%Y-%m-%d %H:%M") if a["created_at"] else "-"
        role_badge = {
            "admin": '<span class="badge" style="background:#d4edda;color:#155724;">Admin</span>',
            "moderator": '<span class="badge" style="background:#cce5ff;color:#004085;">Moderator</span>',
            "viewer": '<span class="badge" style="background:#e2e3e5;color:#383d41;">Viewer</span>',
        }.get(a["role"], a["role"])
        active_icon = '<span class="badge confirmed">Active</span>' if a["is_active"] else '<span class="badge rejected">Disabled</span>'
        username_esc = html_m.escape(str(a["username"]))
        username_js = html_m.escape(
            str(a["username"]).replace("\\", "\\\\").replace("'", "\\'"),
            quote=True,
        )
        role_js = html_m.escape(str(a["role"]), quote=True)
        active_js = "true" if a["is_active"] else "false"
        rows_html += f"""
        <tr>
            <td>{a['id']}</td>
            <td><strong>{username_esc}</strong></td>
            <td>{role_badge}</td>
            <td>{active_icon}</td>
            <td>{created}</td>
            <td>
                <span class="btn-group">
                <button type="button" class="btn btn-sm btn-edit btn-action" onclick='openEditUser({a["id"]}, "{role_js}", {active_js})'>Edit</button>
                <form method="POST" action="/admin/users/{a['id']}/delete" style="display:inline;" onsubmit="return confirm('Delete admin user {username_js}?');">
                    <button type="submit" class="btn btn-remove btn-sm btn-action">Delete</button>
                </form>
                </span>
            </td>
        </tr>"""

    return render_template("admin_users.html",
        rows=rows_html,
        message=message,
        error=error,
        admin_count=len(admins),
    )


@app.route("/admin/users/add", methods=["POST"])
@require_role("admin")
@require_same_origin
def admin_users_add():
    """Create a new admin user."""
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    role = request.form.get("role", "viewer")

    if not username or not password:
        return redirect("/admin/users?error=Username and password are required.")

    if role not in ("admin", "moderator", "viewer"):
        return redirect("/admin/users?error=Invalid role.")

    existing = get_admin_by_username(username)
    if existing:
        return redirect(f"/admin/users?error=Username '{username}' already exists.")

    pw_hash = hash_password(password)
    try:
        create_admin_user(username, pw_hash, role)
        return redirect(f"/admin/users?message=Admin user '{username}' created successfully!")
    except Exception as e:
        return redirect(f"/admin/users?error=Error creating user: {e}")


@app.route("/admin/users/update", methods=["POST"])
@require_role("admin")
@require_same_origin
def admin_users_update():
    admin_id = int(request.form.get("admin_id", 0))
    role = request.form.get("role", "viewer")
    is_active = request.form.get("is_active") == "1"

    if role not in ("admin", "moderator", "viewer"):
        return redirect("/admin/users?error=Invalid role.")

    try:
        update_admin_user(admin_id, role, is_active)
        return redirect(f"/admin/users?message=User {admin_id} updated successfully!")
    except Exception as e:
        return redirect(f"/admin/users?error=Error updating user: {e}")


@app.route("/admin/users/<int:admin_id>/delete", methods=["POST"])
@require_role("admin")
@require_same_origin
def admin_users_delete(admin_id):
    """Delete an admin user."""
    try:
        delete_admin_user(admin_id)
        return redirect("/admin/users?message=Admin user deleted successfully!")
    except Exception as e:
        return redirect(f"/admin/users?error=Error deleting user: {e}")


@app.route("/admin/config")
@require_role("moderator")
def admin_config():
    """Admin configuration page."""
    settings = {
        "app_version": get_setting("app_version") or APP_VERSION,
        "min_articles": get_setting("min_articles") or "20",
        "max_articles": get_setting("max_articles") or "30",
        "banner_active": get_setting("banner_active") or "0",
        "banner_title": get_setting("banner_title") or "What's New",
        "banner_message": get_setting("banner_message") or "",
        "banner_link": get_setting("banner_link") or "",
        "banner_link_text": get_setting("banner_link_text") or "",
        "banner_expiry": get_setting("banner_expiry") or "",
        "banner_color": get_setting("banner_color") or "plum",
        "support_enabled": get_setting("support_enabled") or "1",
        "support_heading": get_setting("support_heading") or "Keep it free",
        "support_text": get_setting("support_text") or "If this brings you benefit, consider supporting us.",
        "support_button_text": get_setting("support_button_text") or "Support us",
        "support_url": get_setting("support_url") or SUPPORT_URL,
        "user_notify_active": get_setting("user_notify_active") or "0",
        "user_notify_title": get_setting("user_notify_title") or "Update your preferences",
        "user_notify_message": get_setting("user_notify_message") or "",
        "user_notify_link": get_setting("user_notify_link") or "/preferences",
        "user_notify_link_text": get_setting("user_notify_link_text") or "Update my preferences",
        "user_notify_expiry": get_setting("user_notify_expiry") or "",
        "user_notify_color": get_setting("user_notify_color") or "plum",
    }
    hadiths = get_hadiths()
    sources = get_all_sources()
    active_sources = [s for s in sources if s["status"] == "active"]
    
    return render_template("admin_config.html", 
                           settings=settings, 
                           hadiths=hadiths, 
                           sources=active_sources,
                           banner_colors=BANNER_COLORS,
                           layout_cards=get_layout(),
                           confirmed_count=get_subscriber_count(),
                           unconfirmed_count=get_unconfirmed_count(),
                           default_prefs_count=get_default_preference_count())


@app.route("/admin/unsubscribed")
@require_role("moderator")
def admin_unsubscribed():
    """Unsubscribe history: search/filter, CSV export, and re-engagement."""
    from admin_auth import get_current_admin

    user = get_current_admin()
    role = user["role"] if user else "moderator"

    q_filter = request.args.get("q", "").strip()[:120]
    region_filter = request.args.get("region", "").strip()

    records = get_unsubscribed_subscribers()

    def matches(r):
        if region_filter and (r.get("region") or "") != region_filter:
            return False
        if q_filter:
            hay = " ".join(
                str(r.get(k) or "") for k in ("email", "name", "region", "reason")
            ).lower()
            if q_filter.lower() not in hay:
                return False
        return True

    now = time.time()
    window = 30 * 86400

    def fmt(ts):
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "—"

    eligibility = {r["email"].strip().lower(): get_reengage_status(r["email"]) for r in records}
    rows = []
    for r in records:
        if not matches(r):
            continue
        rows.append({
            "id": r["id"],
            "email": r.get("email") or "",
            "name": r.get("name") or "—",
            "region": r.get("region") or "—",
            "frequency": (r.get("frequency") or "").replace("_", " ") or "—",
            "reason": (r.get("reason") or "").strip(),
            "emails_received": r.get("emails_received") or 0,
            "unsubscribed": fmt(r.get("unsubscribed_at")),
            "reengage_status": eligibility[r["email"].strip().lower()],
        })

    regions = sorted({(r.get("region") or "") for r in records if r.get("region")})
    opted_out = sum(1 for r in records if r.get("do_not_contact"))
    last30 = sum(1 for r in records
                 if r.get("unsubscribed_at") and (now - r["unsubscribed_at"]) <= window)

    return render_template(
        "admin_unsubscribed.html",
        role=role,
        rows=rows,
        total=len(records),
        shown=len(rows),
        opted_out=opted_out,
        eligible_count=sum(s == "eligible" for s in eligibility.values()),
        last30=last30,
        regions=regions,
        q=q_filter,
        region=region_filter,
    )


@app.route("/admin/unsubscribed/export")
@require_role("moderator")
def admin_unsubscribed_export():
    """Download the full unsubscribe history as CSV."""
    import csv
    import io

    records = get_unsubscribed_subscribers()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["email", "name", "region", "frequency", "unsubscribed_at",
                     "reason", "emails_received", "reengage_opted_out"])
    for r in records:
        ts = r.get("unsubscribed_at")
        writer.writerow([
            r.get("email") or "",
            r.get("name") or "",
            r.get("region") or "",
            r.get("frequency") or "",
            datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "",
            r.get("reason") or "",
            r.get("emails_received") or 0,
            "yes" if r.get("do_not_contact") else "no",
        ])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=unsubscribed_subscribers.csv"},
    )


@app.route("/admin/unsubscribed/delete", methods=["POST"])
@require_role("admin")
@require_same_origin
def admin_unsubscribed_delete():
    """Erase a single unsubscribe record (privacy / right-to-erasure request)."""
    record_id = request.form.get("id")
    if not record_id:
        return redirect("/admin/unsubscribed?error=Missing record id.")
    delete_unsubscribed_subscriber(record_id)
    return redirect("/admin/unsubscribed?message=Unsubscribe record deleted.")


@app.route("/api/admin/settings", methods=["POST"])
@require_role("admin")
@require_same_origin
def api_admin_settings():
    data = request.json or {}
    # Each config card posts only its own fields, so update just the keys present
    # (avoids one form resetting the other's settings to defaults).
    known_keys = (
        "app_version",
        "min_articles", "max_articles",
        "banner_active", "banner_title", "banner_message", "banner_link",
        "banner_link_text", "banner_expiry", "banner_color",
        "support_enabled", "support_heading", "support_text",
        "support_button_text", "support_url",
        "user_notify_active", "user_notify_title", "user_notify_message",
        "user_notify_link", "user_notify_link_text", "user_notify_expiry",
        "user_notify_color",
    )
    # Per-issue article counts: validate together before writing. When only one
    # of the pair is posted, fall back to the currently stored value.
    if "min_articles" in data or "max_articles" in data:
        raw_min = data.get("min_articles", get_setting("min_articles") or "20")
        raw_max = data.get("max_articles", get_setting("max_articles") or "30")
        min_a = int(raw_min) if str(raw_min or "").strip().isdigit() else None
        max_a = int(raw_max) if str(raw_max or "").strip().isdigit() else None
        if min_a is None or not (1 <= min_a <= 40):
            return jsonify({"message": "Minimum articles must be a number between 1 and 40."}), 400
        if max_a is None or not (0 <= max_a <= 40):
            return jsonify({"message": "Maximum articles must be a number between 0 and 40 (0 = no limit)."}), 400
        if max_a and max_a < min_a:
            max_a = min_a
        data["min_articles"] = str(min_a)
        data["max_articles"] = str(max_a)
    for key in known_keys:
        if key in data:
            set_setting(key, data.get(key, ""))
    return jsonify({"message": "Settings updated!"})


@app.route("/api/admin/prefs-layout", methods=["POST"])
@require_role("admin")
@require_same_origin
def api_admin_prefs_layout():
    """Save the preferences-page card layout (order / hidden / titles / descriptions).

    Validates strictly: `order` must be an exact permutation of the known card
    ids, and every other field scoped to a known card.
    """
    ok, result = save_layout(request.json or {})
    if not ok:
        return jsonify({"message": result}), 400
    return jsonify({"message": "Preferences page layout saved!"})


@app.route("/api/admin/hadith", methods=["POST"])
@require_role("moderator")
@require_same_origin
def api_admin_hadith():
    data = request.json
    action = data.get("action")
    if action == "add":
        add_hadith(data["content"], data.get("author", ""), data.get("reference", ""))
    elif action == "edit":
        edit_hadith(data["id"], data["content"], data.get("author", ""), data.get("reference", ""))
    elif action == "delete":
        delete_hadith(data["id"])
    return jsonify({"message": "Hadith updated!"})


@app.route("/api/admin/source-limit", methods=["POST"])
@require_role("moderator")
@require_same_origin
def api_admin_source_limit():
    data = request.json
    update_source_fetch_limit(data["source_id"], data["limit"])
    return jsonify({"message": "Source limit updated!"})


@app.route("/api/admin/send-sample", methods=["POST"])
@require_role("moderator")
@require_same_origin
def api_admin_send_sample():
    """Email today's newsletter as a sample to the given address.

    Runs send_sample.py in a background process (202) and persists status to
    site_settings so the config page can poll the real outcome via
    /api/admin/sample-status — the process fetches every feed, so a send takes
    a while and must not block the request.
    """
    import json as _json
    import subprocess as _subprocess

    data = request.json or {}
    recipient = (data.get("recipient") or "").strip()
    if not recipient or "@" not in recipient:
        return jsonify({"error": "A valid recipient email is required."}), 400

    raw = get_setting("sample_send") or "{}"
    try:
        current = _json.loads(raw)
    except Exception:
        current = {}
    if current.get("status") == "running":
        return jsonify({"message": "A sample send is already running.", "status": "running"}), 202

    set_setting("sample_send", _json.dumps({
        "status": "running",
        "message": f"Sending to {recipient}",
        "recipient": recipient,
        "started_at": int(time.time()),
        "finished_at": None,
    }))
    script_path = os.path.join(os.path.dirname(__file__), "send_sample.py")
    _subprocess.Popen([sys.executable, script_path, recipient])
    return jsonify({"message": f"Sample send started for {recipient}. You'll get a status update here when it completes.", "status": "running"}), 202


@app.route("/api/admin/sample-status")
@require_role("moderator")
def api_admin_sample_status():
    """Current sample-send status (polled by the config page)."""
    import json as _json
    raw = get_setting("sample_send") or "{}"
    try:
        return jsonify(_json.loads(raw))
    except Exception:
        return jsonify({"status": "idle", "message": ""})


@app.route("/api/admin/regenerate-preview", methods=["POST"])
@require_role("moderator")
@require_same_origin
def api_admin_regenerate_preview():
    """Regenerate the on-disk /preview edition in a background process.

    Returns immediately (202) so the admin page stays usable while the eager
    build runs. Progress/result is polled via /api/admin/preview-status; the
    status lives in site_settings so it works across gunicorn workers.
    """
    import json as _json
    import subprocess as _subprocess

    raw = get_setting("preview_generation") or "{}"
    try:
        current = _json.loads(raw)
    except Exception:
        current = {}
    if current.get("status") == "running":
        return jsonify({"message": "A preview generation is already running.", "status": "running"}), 202

    set_setting("preview_generation", _json.dumps({
        "status": "running",
        "message": "Started",
        "started_at": int(time.time()),
        "finished_at": None,
    }))
    script_path = os.path.join(os.path.dirname(__file__), "gen_preview.py")
    _subprocess.Popen([sys.executable, script_path])
    return jsonify({"message": "Preview generation started. The page stays usable while it runs.", "status": "running"}), 202


@app.route("/api/admin/preview-status")
@require_role("moderator")
def api_admin_preview_status():
    """Current on-disk preview generation status (polled by the config page)."""
    import json as _json
    raw = get_setting("preview_generation") or "{}"
    try:
        return jsonify(_json.loads(raw))
    except Exception:
        return jsonify({"status": "idle", "message": ""})


# Minimum gap between manual confirmation resends to one address, so a
# double-click cannot fire two emails. The bulk job uses a longer window.
RESEND_ROW_THROTTLE_SECONDS = 60


@app.route("/api/admin/resend-confirmation", methods=["POST"])
@require_role("moderator")
@require_same_origin
def api_admin_resend_confirmation():
    """Resend the confirmation email to a single pending subscriber."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error="A JSON object is required."), 400
    try:
        subscriber_id = int(data.get("subscriber_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "A valid subscriber_id is required."}), 400

    from confirmation_service import send_confirmation
    result = send_confirmation(subscriber_id, RESEND_ROW_THROTTLE_SECONDS)
    return jsonify(result), (502 if result["outcome"] == "failed" else 200)


@app.route("/api/admin/resend-all-pending", methods=["POST"])
@require_role("moderator")
@require_same_origin
def api_admin_resend_all_pending():
    from confirmation_service import create_job, finish_job
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error="A JSON object is required."), 400
    mode = data.get("mode", "all")
    if mode not in ("all", "failed", "remaining"):
        return jsonify(error="Unknown resend mode."), 400
    if mode != "all" and not isinstance(data.get("job_id"), str):
        return jsonify(error="A resend job ID is required."), 400
    try:
        job_id, created = create_job(mode, data.get("job_id"))
    except ValueError as exc:
        return jsonify(error=str(exc)), 404
    if created:
        try:
            script_path = os.path.join(os.path.dirname(__file__), "resend_confirmations.py")
            subprocess.Popen([sys.executable, script_path, job_id], cwd=os.path.dirname(script_path))
        except OSError:
            finish_job(job_id, "interrupted", "Could not start the resend worker. Resume remaining recipients to try again.")
            return jsonify(error="Could not start the resend worker.", job_id=job_id), 503
    return jsonify(message="Resend job started." if created else "A resend job is already running.",
                   job_id=job_id, status="running"), 202


@app.route("/api/admin/resend-status")
@require_role("viewer")
def api_admin_resend_status():
    from confirmation_service import job_report
    try:
        page = int(request.args.get("page", 1))
    except (ValueError, TypeError):
        page = 1
    report = job_report(request.args.get("job_id"), page)
    for item in report["items"]:
        if item["email"]:
            item["email"] = _redact_email(item["email"])
    # Compatibility for consumers using the old aggregate key.
    report["sent"] = report.get("accepted", 0)
    return jsonify(report)


@app.route("/api/admin/we-miss-you/send", methods=["POST"])
@require_role("admin")
@require_same_origin
def api_admin_we_miss_you_send():
    import json as _json
    import subprocess as _subprocess
    data = request.get_json(silent=True)
    if data is None:
        if request.get_data():
            return jsonify({"error": "Expected a valid JSON object."}), 400
        data = {}
    if not isinstance(data, dict):
        return jsonify({"error": "Expected a JSON object."}), 400
    record_id = data.get("record_id")
    if "record_id" in data:
        if type(record_id) is not int or record_id <= 0:
            return jsonify({"error": "Invalid unsubscribe record ID."}), 400
        record = next((r for r in get_unsubscribed_subscribers() if r["id"] == record_id), None)
        if not record:
            return jsonify({"error": "Unsubscribe record not found."}), 404
        if get_reengage_status(record["email"]) != "eligible":
            return jsonify({"error": "This address is not eligible for re-engagement."}), 409
    # Claim the shared worker slot atomically so bulk and row actions cannot overlap.
    conn = get_db()
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT value FROM site_settings WHERE key = 'we_miss_you_send'").fetchone()
            try:
                cur = _json.loads(row["value"]) if row else {}
            except (ValueError, TypeError):
                cur = {}
            if isinstance(cur, dict) and cur.get("status") == "running":
                return jsonify({"message": "A send is already running.", "status": "running"}), 202
            conn.execute("INSERT OR REPLACE INTO site_settings (key, value) VALUES (?, ?)", (
                "we_miss_you_send", _json.dumps({
                    "status": "running", "message": "Starting...",
                    "started_at": int(time.time()), "finished_at": None,
                    "total": 0, "sent": 0, "skipped": 0, "failed": 0,
                }),
            ))
    finally:
        conn.close()
    script_path = os.path.join(os.path.dirname(__file__), "send_we_miss_you.py")
    args = [sys.executable, script_path]
    if record_id is not None:
        args.extend(["--record-id", str(record_id)])
    try:
        _subprocess.Popen(args)
    except Exception:
        set_setting("we_miss_you_send", _json.dumps({"status": "error", "message": "Unable to start sending."}))
        app.logger.exception("Unable to start re-engagement worker")
        return jsonify({"error": "Unable to start sending."}), 500
    return jsonify({"message": "We-miss-you send started in the background.", "status": "running"}), 202


@app.route("/api/admin/we-miss-you/status")
@require_role("viewer")
def api_admin_we_miss_you_status():
    import json as _json
    raw = get_setting("we_miss_you_send") or "{}"
    try:
        return jsonify(_json.loads(raw))
    except Exception:
        return jsonify({"status": "idle", "message": ""})


@app.route("/api/admin/subscribers/clear", methods=["POST"])
@require_role("admin")
@require_same_origin
def api_admin_subscribers_clear():
    data = request.json
    subscriber_id = data.get("subscriber_id")
    clear_unconfirmed_subscribers(subscriber_id)
    return jsonify({"message": "Subscribers cleared!"})


@app.route("/admin/logout")
def admin_logout():
    """Clear basic auth credentials by forcing a 401."""
    return Response(
        "<h1>Logged out.</h1><p>You have been logged out. Close your browser to fully secure your session.</p>"
        '<p><a href="/">Return to home</a></p>',
        401,
        {"WWW-Authenticate": 'Basic realm="Halal Tech Daily Admin"'}
    )


def _handle_report_callback(callback_query, action, date_str):
    """Handle report callback — show date picker or send report for a specific date."""
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN
    answer_url = f"https://api.telegram.org/bot{bot_token}/answerCallbackQuery"
    edit_url = f"https://api.telegram.org/bot{bot_token}/editMessageText"
    send_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    chat_id = callback_query.get("message", {}).get("chat", {}).get("id")
    message_id = callback_query.get("message", {}).get("message_id")
    cb_id = callback_query.get("id")

    if action == "menu":
        # Show date picker menu
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        two_days_ago = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")

        keyboard = {
            "inline_keyboard": [
                [
                    {"text": f"📅 Today ({today})", "callback_data": f"report:date:{today}"},
                    {"text": f"📅 Yesterday ({yesterday})", "callback_data": f"report:date:{yesterday}"},
                ],
                [
                    {"text": f"📅 {two_days_ago}", "callback_data": f"report:date:{two_days_ago}"},
                ],
                [
                    {"text": "🔙 Back", "callback_data": "report:back"},
                ],
            ]
        }

        requests.post(answer_url, json={"callback_query_id": cb_id, "text": "📊 Pick a date"}, timeout=10)
        if chat_id and message_id:
            requests.post(edit_url, json={
                "chat_id": chat_id,
                "message_id": message_id,
                "text": "📊 <b>Newsletter Send Report</b>\n\nPick a date to view the send report:",
                "parse_mode": "HTML",
                "reply_markup": keyboard,
            }, timeout=10)

    elif action == "date":
        # Send the report for the specified date
        report = get_newsletter_send_report(date_str)
        report_text = _build_report_text(report)

        requests.post(answer_url, json={"callback_query_id": cb_id, "text": f"📊 Report for {date_str}"}, timeout=10)
        if chat_id:
            requests.post(send_url, json={
                "chat_id": chat_id,
                "text": report_text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }, timeout=15)

    elif action == "back":
        requests.post(answer_url, json={"callback_query_id": cb_id, "text": "🔙 Back to menu"}, timeout=10)
        if chat_id and message_id:
            requests.post(edit_url, json={
                "chat_id": chat_id,
                "message_id": message_id,
                "text": "🔔 <b>Halal Tech Daily — Admin Panel</b>\n\nSelect an option:",
                "parse_mode": "HTML",
                "reply_markup": {
                    "inline_keyboard": [[
                        {"text": "📊 Get Send Report", "callback_data": "report:menu"},
                    ]]
                },
            }, timeout=10)


def _build_report_text(report):
    """Build a formatted Telegram message from a send report dict."""
    date = report["date"]
    total = report["total_subscribers"]
    sent_count = len(report["sent"])
    failed_count = len(report["failed"])
    not_sent_count = len(report["not_sent"])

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

    # Group sent by region
    if report["sent"]:
        lines.append("")
        region_groups = {}
        for s in report["sent"]:
            region = s.get("region", "Unknown")
            if region not in region_groups:
                region_groups[region] = []
            region_groups[region].append(s["email"])
        for region, emails in sorted(region_groups.items()):
            lines.append(f"✅ <b>{region}</b> ({len(emails)}):")
            for email in emails:
                lines.append(f"  • {email}")

    if report["failed"]:
        lines.append("")
        lines.append("❌ <b>Failed:</b>")
        for s in report["failed"]:
            error = s.get("error", "Unknown error")
            lines.append(f"  • {s['email']} ({s.get('region', '?')}) — {error}")

    if report["not_sent"]:
        lines.append("")
        lines.append("⏳ <b>Not sent (outside window):</b>")
        for s in report["not_sent"]:
            lines.append(f"  • {s['email']} ({s.get('region', '?')})")

    return "\n".join(lines)


def _telegram_chat_id(data):
    """Extract the originating chat id from a Telegram webhook payload."""
    cq = data.get("callback_query") or {}
    msg = cq.get("message") or data.get("message") or {}
    return (msg.get("chat") or {}).get("id")


def _telegram_authorized(data, headers):
    """Only honor updates from the admin's own bot chat (and optionally a
    Telegram webhook secret token). Fails closed: with no admin chat id set,
    nothing is processed."""
    secret = (TELEGRAM_WEBHOOK_SECRET or "").strip()
    if secret and headers.get("X-Telegram-Bot-Api-Secret-Token", "") != secret:
        return False
    try:
        admin_chat = int(ADMIN_TELEGRAM_CHAT_ID)
    except (TypeError, ValueError):
        return False
    return _telegram_chat_id(data) == admin_chat


@app.route("/api/telegram/callback", methods=["POST"])
def telegram_callback():
    """Handle Telegram webhooks — inline button callbacks AND bot commands.

    Only processes updates from the admin's Telegram chat (ADMIN_TELEGRAM_CHAT_ID)
    and, when configured, ones carrying the X-Telegram-Bot-Api-Secret-Token.

    Supports:
      - Callback queries: source/report/flag actions
      - Bot commands: /report [date] — send newsletter send report
      - Bot commands: /feedbacks [all] — list user feedback (/feedback works too)
      - Bot commands: /logs [N|errors] — recent lines from the newsletter journal
      - Bot commands: /search <text> — search recent journal lines
      - Bot commands: /live [minutes] — stream new journal lines live
      - Bot commands: /stop — end a /live stream
      - Bot commands: /status — newsletter service status
      - Bot commands: /sources check — probe all active sources, report health

    Setup:
      curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
           -H "Content-Type: application/json" \
           -d '{"url": "https://halaltechdaily.xyz/api/telegram/callback"}'
      # Optional (recommended): add a secret_token that Telegram sends back:
      -d '{"url": "https://halaltechdaily.xyz/api/telegram/callback",
           "secret_token": "<TELEGRAM_WEBHOOK_SECRET>"}'

      # Register bot commands:
      curl -X POST "https://api.telegram.org/bot<TOKEN>/setMyCommands" \
           -H "Content-Type: application/json" \
           -d '{"commands": [
                 {"command": "report", "description": "Get newsletter send report (usage: /report [YYYY-MM-DD])"},
                 {"command": "feedback", "description": "Get user feedback (usage: /feedback or /feedbacks [all])"},
                 {"command": "logs", "description": "Show recent app logs (usage: /logs [lines | errors])"},
                 {"command": "search", "description": "Search recent app logs (usage: /search text)"},
                 {"command": "live", "description": "Stream live app logs (usage: /live [minutes])"},
                 {"command": "stop", "description": "Stop a /live log stream"},
                 {"command": "status", "description": "Show newsletter service status"},
                 {"command": "sources", "description": "Check source health (usage: /sources check)"}
               ]}''
    """
    data = request.json or {}

    if not _telegram_authorized(data, request.headers):
        return jsonify({"ok": False, "error": "Forbidden"}), 403

    # ── Handle inline button callbacks ──
    callback_query = data.get("callback_query")
    if callback_query:
        return _handle_callback_query(callback_query)

    # ── Handle bot commands (messages) ──
    message = data.get("message", {})
    text = message.get("text", "")

    if text and text.startswith("/report"):
        return _handle_report_command(text, message)

    if text and text.startswith("/feedback"):  # covers /feedback and /feedbacks
        return _handle_feedbacks_command(text, message)

    if text and text.startswith("/logs"):
        return _handle_logs_command(text, message)

    if text and text.startswith("/search"):
        return _handle_search_command(text, message)

    if text and text.startswith("/live"):
        return _handle_live_command(text, message)

    if text and text.startswith("/stop"):
        return _handle_stop_command(text, message)

    if text and text.startswith("/status"):
        return _handle_status_command(text, message)

    if text and text.startswith("/sources"):
        return _handle_sources_command(text, message)

    # Unknown message — silently ignore
    return jsonify({"ok": True})


def _handle_callback_query(callback_query):
    """Handle inline button callback queries."""
    callback_data = callback_query.get("data", "")
    cb_message = callback_query.get("message", {})
    message_id = cb_message.get("message_id")
    chat_id = cb_message.get("chat", {}).get("id")

    if not callback_data or ":" not in callback_data:
        return jsonify({"ok": False, "error": "Invalid callback data"}), 400

    parts = callback_data.split(":", 2)
    action_type = parts[0]
    action = parts[1] if len(parts) > 1 else ""
    item_id_str = parts[2] if len(parts) > 2 else ""

    # Handle report callbacks
    if action_type == "report":
        _handle_report_callback(callback_query, action, item_id_str)
        return jsonify({"ok": True})

    # Source/flag callbacks require integer ID
    try:
        item_id = int(item_id_str)
    except (ValueError, TypeError):
        return jsonify({"ok": False, "error": f"Invalid ID: {item_id_str}"}), 400

    new_status = "approved" if action == "approve" else "rejected"

    if action_type == "source":
        review_community_source(item_id, new_status)
    elif action_type == "flag":
        review_flagged_item(item_id, new_status)
    else:
        return jsonify({"ok": False, "error": "Unknown action type"}), 400

    # Answer the callback query (removes the "loading" spinner)
    answer_url = f"https://api.telegram.org/bot{ADMIN_TELEGRAM_BOT_TOKEN}/answerCallbackQuery"
    requests.post(answer_url, json={
        "callback_query_id": callback_query.get("id"),
        "text": f"{'✅ Approved' if action == 'approve' else '❌ Rejected'}!",
    }, timeout=10)

    # Update the original message
    if chat_id and message_id:
        edit_url = f"https://api.telegram.org/bot{ADMIN_TELEGRAM_BOT_TOKEN}/editMessageText"
        requests.post(edit_url, json={
            "chat_id": chat_id,
            "message_id": message_id,
            "text": f"{cb_message.get('text', '')}\n\n<i>✓ Reviewed: <b>{'Approved' if action == 'approve' else 'Rejected'}</b> (ID {item_id})</i>",
            "parse_mode": "HTML",
        }, timeout=10)

    return jsonify({"ok": True})


def _handle_report_command(text, message):
    """Handle /report [YYYY-MM-DD] slash command from Telegram."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    # Parse date from command: /report 2026-06-08 or just /report (defaults to today)
    parts = text.strip().split()
    date_str = parts[1] if len(parts) > 1 else None

    if date_str:
        # Validate date format
        try:
            datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            _bot_send(bot_token, chat_id, "❌ Invalid date format. Use: <code>/report YYYY-MM-DD</code>\n\nExample: <code>/report 2026-06-08</code>")
            return jsonify({"ok": True})

    report = get_newsletter_send_report(date_str)
    report_text = _build_report_text(report)
    report_text_with_hint = report_text + "\n\n💡 Tip: Type <code>/report YYYY-MM-DD</code> for any date"

    _bot_send(bot_token, chat_id, report_text_with_hint)
    return jsonify({"ok": True})


def _handle_feedbacks_command(text, message):
    """Handle /feedbacks [all] slash command from Telegram."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    # Parse mode: /feedbacks all lists everything, default shows new items.
    parts = text.strip().split()
    show_all = len(parts) > 1 and parts[1].lower() == "all"

    counts = get_feedback_counts()
    total = sum(counts.values())

    if show_all:
        items = get_all_feedback(status=None, limit=30)
    else:
        items = get_all_feedback(status="new", limit=30)

    category_labels = {
        "bug": "bug",
        "broken_link": "broken link",
        "content_issue": "content",
        "suggestion": "suggestion",
        "other": "other",
    }

    lines = [
        f"💬 <b>User Feedback</b> — {total} total · {counts['new']} new"
    ]
    if not items:
        lines.append("\nNo feedback yet." if show_all else "\nNo new feedback. 🎉")
    else:
        label = "latest" if show_all else "new"
        lines.append(f"\n{label.capitalize()} ({len(items)}):")
        for fb in items:
            created = datetime.fromtimestamp(fb["created_at"]).strftime("%b %d") if fb["created_at"] else "-"
            sender = fb["email"] or "anonymous"
            cat = category_labels.get(fb["category"], fb["category"])
            status_marker = f" · {fb['status']}" if show_all else ""
            msg_preview = fb["message"].replace("\n", " ")[:100]
            lines.append(
                f"<b>[#{fb['id']}]</b> {cat} · {msg_preview}…\n"
                f"   · {sender} · {created}{status_marker}"
            )

    lines.append("\n💡 Use <code>/feedbacks all</code> to see everything.")
    _bot_send(bot_token, chat_id, "\n".join(lines))
    return jsonify({"ok": True})


# ── Telegram /logs — remote log viewer for the newsletter service ────
# Uses the existing admin bot webhook (same chat-id lock + webhook secret).
# Zero extra processes: journalctl/systemctl run in-process per command.

NEWSLETTER_SERVICE_UNIT = os.environ.get("NEWSLETTER_SERVICE_UNIT", "newsletter")
LIVE_LOG_DEFAULT_MINUTES = 5
LIVE_LOG_MAX_MINUTES = 30
LIVE_LOG_IDLE_FLUSH_SECS = 2  # send a trickle of lines after this brief pause
LIVE_LOG_LINES_PER_CHUNK = 15
LIVE_LOG_CHARS_PER_CHUNK = 3500
HEALTH_PROBE_MAX_WORKERS = 6
HEALTH_PROBE_LOCK_SECONDS = 300  # stale-lock horizon for a /sources check sweep
ERROR_KEYWORDS = ("error", "critical", "warning", "traceback",
                  "exception", "oom", "failed")

_live_log_sessions = {}  # THIS worker only: chat_id -> {"proc", "stop", "timer"}

# Gunicorn runs 2 workers, so the in-memory dict only knows about streams
# started in this worker — but Telegram may deliver /stop to the OTHER worker.
# A tiny state file in the temp dir lets every worker see (and stop) the
# journalctl child of an active /live stream.


def _live_state_path():
    chat = str(ADMIN_TELEGRAM_CHAT_ID or "admin")
    safe = "".join(ch for ch in chat if ch.isalnum() or ch in "-_") or "admin"
    return os.path.join(tempfile.gettempdir(), f"htd-live-log-{safe}.json")


def _pid_looks_like_journalctl(pid):
    """True when pid is alive AND really is a journalctl process we started."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False  # exists but not ours — never touch it
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            cmdline = fh.read().decode("utf-8", "replace")
        return "journalctl" in cmdline
    except OSError:
        return True  # no /proc (non-Linux dev box) — liveness is all we know


def _read_live_state():
    """Return the active live-stream state (from any worker), or None."""
    import json as _json
    try:
        with open(_live_state_path()) as fh:
            state = _json.load(fh)
    except (OSError, ValueError):
        return None
    if _pid_looks_like_journalctl(state.get("journal_pid")):
        return state
    _clear_live_state()  # stale (stream/crashed worker gone)
    return None


def _write_live_state(journal_pid, minutes):
    import json as _json
    try:
        with open(_live_state_path(), "w") as fh:
            _json.dump({"journal_pid": journal_pid, "worker_pid": os.getpid(),
                        "minutes": minutes, "started": time.time()}, fh)
    except OSError:
        pass  # non-fatal — falls back to per-worker behaviour


def _clear_live_state(journal_pid=None):
    """Remove the state file (optionally only if it still refers to journal_pid)."""
    import json as _json
    path = _live_state_path()
    try:
        if journal_pid is not None:
            try:
                with open(path) as fh:
                    if _json.load(fh).get("journal_pid") != journal_pid:
                        return  # a newer session already took over
            except (OSError, ValueError):
                return
        os.remove(path)
    except OSError:
        pass


def _run_cmd(cmd, timeout=15):
    """Run a command and return (stdout, stderr). Never raises."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return None, f"{cmd[0]} is not available on this host."
    except subprocess.TimeoutExpired:
        return None, f"{cmd[0]} timed out."
    return proc.stdout or "", (proc.stderr or "").strip()


def _run_journalctl(args, timeout=15):
    """Run journalctl for the newsletter unit. Returns (stdout, error_note)."""
    out, errstr = _run_cmd(
        ["journalctl", "-u", NEWSLETTER_SERVICE_UNIT, "--no-pager"] + args,
        timeout=timeout,
    )
    combined = f"{out}\n{errstr}"
    if "Hint:" in combined and "not seeing" in combined:
        errstr = (f"{errstr} — journal read access is restricted for the "
                  "newsletter service user. One-time fix on the server:\n"
                  "sudo groupadd -f systemd-journal\n"
                  f"sudo usermod -aG systemd-journal <that-user>\n"
                  "then: sudo systemctl restart " + NEWSLETTER_SERVICE_UNIT)
    if not out:
        return None, errstr or "no output"
    return out, None


def _filter_journal(out, keywords, tail=200):
    """Keep lines containing any keyword (case-insensitive), last `tail` of them."""
    lines = [l for l in out.splitlines() if any(k in l.lower() for k in keywords)]
    return "\n".join(lines[-tail:])


def _send_log_chunks(bot_token, chat_id, title, text, empty_note="No matching log lines."):
    """Send possibly-long log output as HTML-escaped, 4096-char-safe chunks."""
    if not (text or "").strip():
        msg = empty_note if not title else f"{title}\n\n{empty_note}"
        _bot_send(bot_token, chat_id, msg)
        return
    lines = html_m.escape(text).splitlines()
    chunks, cur, cur_len = [], [], 0
    for line in lines:
        if cur and cur_len + len(line) + 1 > 3800:
            chunks.append("\n".join(cur))
            cur, cur_len = [], 0
        cur.append(line)
        cur_len += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    for i, chunk in enumerate(chunks[:10]):
        prefix = f"{title}\n" if (title and i == 0) else ""
        _bot_send(bot_token, chat_id, prefix + chunk)
    if len(chunks) > 10:
        _bot_send(bot_token, chat_id,
                  f"… output truncated — showing 10 of {len(chunks)} chunks. "
                  "Use /search or a smaller /logs N.")


def _readline_with_timeout(stream, timeout):
    """readline with a POSIX select() timeout; returns None if idle, '' on EOF.
    Falls back to a blocking readline where select() is not supported."""
    try:
        import select
        ready, _, _ = select.select([stream], [], [], timeout)
        if not ready:
            return None
    except (ImportError, OSError, ValueError):
        pass  # select unavailable — blocking read (termination still works via EOF)
    return stream.readline()


def _handle_logs_command(text, message):
    """Handle /logs [N|errors] — recent lines from the newsletter service journal."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    parts = text.strip().split()
    arg = parts[1].lower() if len(parts) > 1 else ""

    if arg == "errors":
        title = "🧯 <b>Errors / warnings</b> (last 2000 lines, newest last)"
        out, err = _run_journalctl(["-n", "2000"])
        body = None
        if out is not None:
            body = _filter_journal(out, ERROR_KEYWORDS) or ""
    elif arg:
        try:
            n = max(1, min(int(arg), 500))
        except ValueError:
            _bot_send(bot_token, chat_id, "❌ Usage: <code>/logs</code>, <code>/logs 100</code> or <code>/logs errors</code>")
            return jsonify({"ok": True})
        title = f"📜 <b>Last {n} lines</b>"
        out, err = _run_journalctl(["-n", str(n)])
        body = out
    else:
        title = "📜 <b>Last 40 lines</b>"
        out, err = _run_journalctl(["-n", "40"])
        body = out

    if err:
        body = f"⚠️ Could not read the journal: {err}"
    _send_log_chunks(bot_token, chat_id, title, body or "")
    return jsonify({"ok": True})


def _handle_search_command(text, message):
    """Handle /search <text> — grep the recent journal window."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    parts = text.strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        _bot_send(bot_token, chat_id, "🔎 Usage: <code>/search something</code>")
        return jsonify({"ok": True})
    query = parts[1].strip()

    title = f'🔎 <b>Search "{html_m.escape(query)}"</b> (last 2000 lines)'
    out, err = _run_journalctl(["-n", "2000"])
    body = ""
    if out is not None:
        body = "\n".join(l for l in out.splitlines() if query.lower() in l.lower())
    if err:
        body = f"⚠️ Could not read the journal: {err}"
    _send_log_chunks(bot_token, chat_id, title, body)
    return jsonify({"ok": True})


def _live_log_timeout(chat_id):
    """Cap a /live stream after its window (default 5, max 30 minutes)."""
    entry = _live_log_sessions.pop(chat_id, None)
    if not entry or entry["stop"].is_set():
        return
    entry["stop"].set()
    _clear_live_state(entry["proc"].pid)
    try:
        entry["proc"].terminate()
    except OSError:
        pass
    _bot_send(ADMIN_TELEGRAM_BOT_TOKEN, chat_id,
              f"⏱ Live log window ended ({entry.get('minutes')} min). Send /live to stream again.")


def _handle_live_command(text, message):
    """Handle /live [minutes] — stream new journal lines to the admin chat.

    Note: only lines the app actually prints reach the journal during the
    window — a quiet server produces an idle stream by design.
    """
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    parts = text.strip().split()
    minutes = LIVE_LOG_DEFAULT_MINUTES
    if len(parts) > 1:
        try:
            minutes = max(1, min(int(parts[1]), LIVE_LOG_MAX_MINUTES))
        except ValueError:
            _bot_send(bot_token, chat_id, f"❌ Usage: <code>/live minutes</code> — default {LIVE_LOG_DEFAULT_MINUTES}, max {LIVE_LOG_MAX_MINUTES}")
            return jsonify({"ok": True})

    existing = _read_live_state() or _live_log_sessions.get(chat_id)
    if existing:
        _bot_send(bot_token, chat_id, "📡 Live log stream already running — send <code>/stop</code> first.")
        return jsonify({"ok": True})

    try:
        proc = subprocess.Popen(
            ["journalctl", "-u", NEWSLETTER_SERVICE_UNIT, "-f", "-n", "0", "--no-pager"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
    except (FileNotFoundError, OSError) as exc:
        _bot_send(bot_token, chat_id, f"⚠️ Could not start journalctl -f: {exc}")
        return jsonify({"ok": True})

    stop_event = threading.Event()
    entry = {"proc": proc, "stop": stop_event, "minutes": minutes,
             "timer": threading.Timer(minutes * 60, _live_log_timeout, args=(chat_id,))}
    entry["timer"].daemon = True
    _live_log_sessions[chat_id] = entry
    _write_live_state(proc.pid, minutes)

    def stream():
        title_once = "📡 <b>Live logs</b> — send <code>/stop</code> to end early"
        buf = []
        sent_any = False
        buf_since = None  # when the first line entered the current buffer

        def flush_buf():
            nonlocal buf, sent_any, buf_since
            if buf:
                _send_log_chunks(bot_token, chat_id,
                                 None if sent_any else title_once,
                                 "\n".join(buf), empty_note="")
                sent_any = True
                buf = []
                buf_since = None

        try:
            while not stop_event.is_set():
                line = _readline_with_timeout(proc.stdout, 1.0)
                if line is None:  # idle second — flush small nettlesome buffers
                    if buf and buf_since and (
                        time.time() - buf_since >= LIVE_LOG_IDLE_FLUSH_SECS
                    ):
                        flush_buf()
                    continue
                if line == "":
                    break  # journalctl exited (EOF)
                if not buf:
                    buf_since = time.time()
                buf.append(line.rstrip("\n"))
                if (len(buf) >= LIVE_LOG_LINES_PER_CHUNK
                        or sum(len(b) for b in buf) >= LIVE_LOG_CHARS_PER_CHUNK):
                    flush_buf()
            flush_buf()
        finally:
            if _live_log_sessions.get(chat_id) is entry:
                _live_log_sessions.pop(chat_id, None)
                entry["timer"].cancel()
            _clear_live_state(proc.pid)
            try:
                proc.terminate()
            except OSError:
                pass
            rc = proc.poll()
            if not sent_any and rc is not None and rc not in (0, -15):
                _bot_send(bot_token, chat_id,
                          f"⚠️ Live stream could not start (journalctl exited with "
                          f"code {rc}). Likely a journal-permission "
                          "problem — try /logs first.")
            _bot_send(bot_token, chat_id, "🔴 Live log stream ended.")

    threading.Thread(target=stream, daemon=True).start()
    entry["timer"].start()
    _bot_send(bot_token, chat_id,
              f"📡 <b>Live logging started</b> — new journal lines will stream here for the next {minutes} minute(s). Send <code>/stop</code> to end early.")
    return jsonify({"ok": True})


def _handle_stop_command(text, message):
    """Handle /stop — end the admin chat's live log stream, whichever
    gunicorn worker is serving this request."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    state = _read_live_state()
    if state:
        # Whoever owns the stream sees EOF and sends the "ended" notice.
        try:
            os.kill(int(state["journal_pid"]), 15)  # SIGTERM journalctl child
        except (OSError, TypeError, ValueError):
            pass
        _bot_send(bot_token, chat_id, "🛑 Stopping live log stream…")
        return jsonify({"ok": True})

    # Fallback: stream started in this worker but state file unavailable.
    entry = _live_log_sessions.pop(chat_id, None)
    if not entry or entry["proc"].poll() is not None:
        _bot_send(bot_token, chat_id, "ℹ️ No live log stream is running.")
        return jsonify({"ok": True})
    entry["stop"].set()
    entry["timer"].cancel()
    try:
        entry["proc"].terminate()
    except OSError:
        pass
    _bot_send(bot_token, chat_id, "🛑 Stopping live log stream…")
    return jsonify({"ok": True})


def _handle_status_command(text, message):
    """Handle /status — newsletter service state from systemctl (plus errors)."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    out, err = _run_cmd([
        "systemctl", "show", NEWSLETTER_SERVICE_UNIT,
        "-p", "ActiveState", "-p", "SubState", "-p", "NRestarts",
        "-p", "MemoryCurrent", "-p", "ExecMainStartTimestamp",
    ])
    props = {}
    for line in (out or "").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            props[key.strip()] = value.strip()

    state = props.get("ActiveState") or "unknown"
    sub_state = props.get("SubState", "")
    emoji = "✅" if state == "active" else "🔴"
    lines = [
        f"{emoji} <b>newsletter service status</b>",
        "",
        f"State: <b>{html_m.escape(state)} ({html_m.escape(sub_state)})</b>",
    ]
    restarts = props.get("NRestarts", "")
    if restarts and restarts.isdigit():
        lines.insert(3, f"Restarts since boot: <b>{restarts}</b>")
    if props.get("ExecMainStartTimestamp"):
        lines.append(f"Running since: {html_m.escape(props['ExecMainStartTimestamp'])}")
    mem = props.get("MemoryCurrent", "")
    if mem and mem.isdigit():
        lines.append(f"Memory: <b>{int(mem) / 1024 / 1024:.1f} MB</b>")
    if err:
        lines.append(f"\n⚠️ systemctl query failed: {err}")

    jout, _ = _run_journalctl(["-n", "300"])
    if jout is not None:
        recent = _filter_journal(jout, ERROR_KEYWORDS, tail=3)
        if recent:
            lines.append("\n🧯 <b>Recent error lines:</b>")
            lines.append(recent)

    _bot_send(bot_token, chat_id, "\n".join(lines))
    return jsonify({"ok": True})


# ── Telegram /sources check — on-demand source health probe ──────────

def _pid_alive(pid):
    """Best-effort liveness check for a pid we recorded ourselves."""
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except (TypeError, ValueError):
        return False
    except PermissionError:
        return True  # exists (not ours to signal) — treat as alive


def _health_probe_lock_path():
    chat = str(ADMIN_TELEGRAM_CHAT_ID or "admin")
    safe = "".join(ch for ch in chat if ch.isalnum() or ch in "-_") or "admin"
    return os.path.join(tempfile.gettempdir(), f"htd-sources-check-{safe}.json")


def _health_probe_running():
    """True while a /sources check sweep runs in ANY gunicorn worker."""
    import json as _json
    path = _health_probe_lock_path()
    try:
        with open(path) as fh:
            state = _json.load(fh)
    except (OSError, ValueError):
        return False
    fresh = time.time() - float(state.get("started") or 0) < HEALTH_PROBE_LOCK_SECONDS
    if fresh and _pid_alive(state.get("pid")):
        return True
    try:
        os.remove(path)  # stale — worker crashed mid-sweep
    except OSError:
        pass
    return False


def _mark_health_probe_started():
    import json as _json
    try:
        with open(_health_probe_lock_path(), "w") as fh:
            _json.dump({"pid": os.getpid(), "started": time.time()}, fh)
    except OSError:
        pass  # non-fatal: worst case a duplicate sweep can start


def _clear_health_probe():
    try:
        os.remove(_health_probe_lock_path())
    except OSError:
        pass


def _health_detail(r):
    """One-line detail suffix for a probe result in the report."""
    kind = r["kind"]
    if kind == "http_403":
        return f" — HTTP {r.get('http_status')} (bot-blocked)"
    if kind == "http_429":
        return " — HTTP 429 (rate-limited)"
    if kind == "http_4xx":
        return f" — HTTP {r.get('http_status')}"
    if kind == "html":
        return " — URL serves HTML, not a feed"
    if kind == "no_fresh":
        bits = f"0 fresh · {r.get('old', 0)} older than 24h"
        if r.get("filtered"):
            bits += f" · {r['filtered']} filtered"
        return f" — {bits}"
    if kind == "filtered":
        return f" — {r.get('filtered', 0)} item(s) matched haram keywords"
    if kind in ("feed_error", "exception"):
        return f" — {r.get('error') or 'unknown error'}"[:160]
    if kind == "unsafe":
        return " — blocked by URL safety check / redirect loop"
    return ""


def _format_source_health(results, duration):
    """Plain-text report (sender HTML-escapes; no tags needed here)."""
    ok = [r for r in results if r["kind"] == "ok"]
    groups = [
        ("🔴 Blocked (bot protection)", "http_403",
         "these may need a browser-UA retry or removal"),
        ("⏱ Throttled (HTTP 429)", "http_429", "fetched too often — retry later"),
        ("🌐 Not a feed (HTML page)", "html", "replace with the site's real RSS/Atom URL"),
        ("⏳ No fresh articles in 24h", "no_fresh",
         "candidates for a longer per-source window"),
        ("🚫 All items hit content filters", "filtered", None),
        ("📡 Other HTTP errors", "http_4xx", None),
        ("🧩 Feed parse errors", "feed_error", None),
        ("📭 Feed is empty", "empty_feed", None),
        ("⚠️ Fetch failed (network/timeout)", "exception", None),
        ("🔒 Unsafe URL / redirect loop", "unsafe", None),
    ]
    lines = [f"🩺 Source health — {len(ok)}/{len(results)} OK ({duration:.0f}s)", ""]
    for title, kind, hint in groups:
        members = [r for r in results if r["kind"] == kind]
        if not members:
            continue
        lines.append(f"{title} ({len(members)})")
        for r in members:
            lines.append(f"  • {r['name']}{_health_detail(r)}")
        if hint:
            lines.append(f"  → {hint}")
        lines.append("")
    if ok:
        lines.append("✅ OK: " + ", ".join(r["name"] for r in ok))
    return "\n".join(lines).rstrip()


def _probe_one_safe(src):
    """probe_source with a hard safety net — one bad source can't fail the sweep."""
    try:
        from pipeline import probe_source
        return probe_source(src)
    except Exception as exc:
        return {"name": src.get("name", "?"), "url": src.get("url", ""),
                "kind": "exception", "http_status": None, "total_items": None,
                "old": 0, "filtered": 0, "count": 0, "error": str(exc)}


def _run_sources_probe(bot_token, chat_id):
    """Background sweep: probe every active source, send one report."""
    started = time.time()
    try:
        from concurrent.futures import ThreadPoolExecutor
        sources = get_all_active_sources()
        if not sources:
            _bot_send(bot_token, chat_id, "🩺 No active sources to check.")
            return
        with ThreadPoolExecutor(max_workers=HEALTH_PROBE_MAX_WORKERS) as pool:
            results = list(pool.map(_probe_one_safe, sources))
        report = _format_source_health(results, time.time() - started)
        _send_log_chunks(bot_token, chat_id, None, report)
    except Exception as exc:
        _bot_send(bot_token, chat_id,
                  f"⚠️ Source check failed: {html_m.escape(str(exc))}")
    finally:
        _clear_health_probe()


def _handle_sources_command(text, message):
    """Handle /sources check — probe all active sources and report health."""
    chat_id = message.get("chat", {}).get("id")
    bot_token = ADMIN_TELEGRAM_BOT_TOKEN

    parts = text.strip().split()
    sub = parts[1].lower() if len(parts) > 1 else ""
    if sub != "check":
        _bot_send(bot_token, chat_id,
                  "🩺 Usage: <code>/sources check</code> — probes every active source and reports health.")
        return jsonify({"ok": True})

    if _health_probe_running():
        _bot_send(bot_token, chat_id,
                  "🩺 A source check is already running — the report will arrive here when it finishes.")
        return jsonify({"ok": True})

    sources = get_all_active_sources()
    if not sources:
        _bot_send(bot_token, chat_id, "🩺 No active sources to check.")
        return jsonify({"ok": True})

    _mark_health_probe_started()
    _bot_send(bot_token, chat_id,
              f"🩺 Probing {len(sources)} sources… the report will arrive here in ~1–2 minutes.")
    threading.Thread(target=_run_sources_probe,
                     args=(bot_token, chat_id), daemon=True).start()
    return jsonify({"ok": True})


def _bot_send(bot_token, chat_id, text):
    """Send a Telegram message via bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    requests.post(url, json={
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }, timeout=15)


@app.route("/opt-out/reengage")
def opt_out_reengage():
    """Separate opt-out for 'we miss you' re-engagement emails."""
    from db import get_confirmed_subscriber_by_token_full, set_reengage_opt_out
    token = request.args.get("token", "")
    # Older links did not encode plus signs; query parsing turns those into spaces.
    email = request.args.get("email", "").strip().replace(" ", "+").lower()
    try:
        if token:
            sub = get_confirmed_subscriber_by_token_full(token)
            email = sub["email"] if sub else ""
        elif email:
            # Email-only links were sent to unsubscribe history addresses.
            records = get_unsubscribed_subscribers()
            if not any(r["email"].strip().lower() == email for r in records):
                email = ""
        if not email or not set_reengage_opt_out(email):
            return render_template("reengage_opted_out.html", state="invalid"), 400
    except Exception:
        app.logger.exception("Unable to save re-engagement opt-out")
        return render_template("reengage_opted_out.html", state="error"), 503
    return render_template("reengage_opted_out.html", state="stopped")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
