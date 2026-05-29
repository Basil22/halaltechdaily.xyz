import hashlib
import time
import sqlite3
from datetime import datetime
from flask import Flask, request, jsonify, render_template, Response
import requests

from config import RESEND_API_KEY, FROM_EMAIL, DOMAIN, ADMIN_USER, ADMIN_PASS
from db import (
    init_db, get_db, insert_subscriber, get_subscriber_by_email,
    confirm_subscriber, delete_subscriber, get_subscriber_count,
    get_all_subscribers, get_confirmed_subscribers,
)

app = Flask(__name__, template_folder="templates")
init_db()


def send_email(to, subject, html):
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
        json={"from": f"Halal Tech Daily <{FROM_EMAIL}>", "to": [to], "subject": subject, "html": html},
    )
    print(f"Resend response: {resp.status_code} {resp.text}")
    return resp.ok


def send_newsletter(subject, html_content):
    subscribers = get_confirmed_subscribers()
    if not subscribers:
        print("No subscribers yet.")
        return 0
    sent = 0
    for email in subscribers:
        if send_email(email, subject, html_content):
            sent += 1
    print(f"Sent to {sent}/{len(subscribers)} subscribers.")
    return sent


def unauthorized():
    return Response(
        "<h1>401 — Unauthorized</h1>",
        401,
        {"WWW-Authenticate": 'Basic realm="Halal Tech Daily Admin"'},
    )


@app.route("/")
def home():
    return render_template("landing.html")


@app.route("/api/subscribe", methods=["POST"])
def subscribe():
    data = request.json
    if not data or not data.get("email"):
        return jsonify({"message": "Email is required"}), 400

    email = data["email"].strip().lower()
    token = hashlib.sha256(f"{email}{time.time()}{__import__('os').urandom(8).hex()}".encode()).hexdigest()

    existing = get_subscriber_by_email(email)
    if existing:
        if existing["confirmed"]:
            return jsonify({"message": "You're already subscribed!"}), 200
        else:
            send_email(email, "Confirm your Halal Tech Daily subscription",
                f"<p>Click to confirm: <a href='https://{DOMAIN}/confirm?token={token}'>Subscribe</a></p>"
                f"<p>If you didn't request this, ignore this email.</p>")
            return jsonify({"message": "Confirmation email resent! Check your inbox."}), 200

    insert_subscriber(email, token)
    send_email(email, "Confirm your Halal Tech Daily subscription",
        f"<p>Click to confirm: <a href='https://{DOMAIN}/confirm?token={token}'>Subscribe</a></p>"
        f"<p>If you didn't request this, ignore this email.</p>")
    return jsonify({"message": "Check your email to confirm your subscription!"}), 201


@app.route("/confirm")
def confirm():
    token = request.args.get("token", "")
    if not token:
        return "Invalid link.", 400
    if confirm_subscriber(token):
        return render_template("success.html")
    return "Invalid or expired link.", 400


@app.route("/unsubscribe")
def unsubscribe():
    return render_template("unsubscribe.html")


@app.route("/api/unsubscribe", methods=["POST"])
def api_unsubscribe():
    email = (request.form.get("email") or (request.json.get("email", "") if request.json else "")).strip().lower()
    if not email:
        return jsonify({"message": "Email required"}), 400
    delete_subscriber(email)
    return render_template("success.html")


@app.route("/api/subscribers/count")
def subscriber_count():
    return jsonify({"confirmed": get_subscriber_count()})


@app.route("/admin")
def admin():
    auth = request.authorization
    if not auth or auth.username != ADMIN_USER or auth.password != ADMIN_PASS:
        return unauthorized()

    rows = get_all_subscribers()
    confirmed = sum(1 for r in rows if r["confirmed"] == 1)
    pending = sum(1 for r in rows if r["confirmed"] == 0)
    total = len(rows)

    row_html = ""
    for r in rows:
        status = '<span class="badge confirmed">Confirmed</span>' if r["confirmed"] else '<span class="badge pending">Pending</span>'
        created = datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d %H:%M") if r["created_at"] else "-"
        confirmed_at = datetime.fromtimestamp(r["confirmed_at"]).strftime("%Y-%m-%d %H:%M") if r["confirmed_at"] else "-"
        row_html += f"<tr><td>{r['id']}</td><td>{r['email']}</td><td>{status}</td><td>{created}</td><td>{confirmed_at}</td></tr>"

    return render_template("admin.html", confirmed=confirmed, pending=pending, total=total, rows=row_html)


@app.route("/preview")
def preview():
    import os
    preview_path = os.path.join(os.path.dirname(__file__), "preview.html")
    if os.path.exists(preview_path):
        with open(preview_path, "r") as f:
            newsletter_html = f.read()
        # Extract body content from the preview HTML
        import re
        body_match = re.search(r'<body[^>]*>(.*?)</body>', newsletter_html, re.DOTALL)
        inner = body_match.group(1).strip() if body_match else newsletter_html
        # Remove the outer body/wrapper table from email HTML, keep article content
        return render_template("sample.html", newsletter_html=inner)
    return "<p style='color:#888;text-align:center;padding:40px;'>No preview available yet. Run the pipeline first.</p>", 404


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
