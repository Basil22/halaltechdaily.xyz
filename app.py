from flask import Flask, request, jsonify, render_template_string
import sqlite3
import hashlib
import time
import requests
import json
import os
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

RESEND_API_KEY = os.environ["RESEND_API_KEY"]
FROM_EMAIL = os.environ["FROM_EMAIL"]
DOMAIN = os.environ["DOMAIN"]

# --- Database setup ---
DB_PATH = "/home/ec2-user/newsletter/subscribers.db"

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

init_db()

# --- Email via Resend ---
def send_email(to, subject, html):
    resp = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
        json={"from": f"Halal Tech Daily <{FROM_EMAIL}>", "to": [to], "subject": subject, "html": html}
    )
    print(f"Resend response: {resp.status_code} {resp.text}")
    return resp.ok

# --- Landing page ---
LANDING_PAGE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Halal Tech Daily — Daily Tech News</title>
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body { font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0a0a0a; color: #e0e0e0; min-height: 100vh; display: flex; align-items: center; justify-content: center; }
    .container { max-width: 520px; width: 90%; padding: 44px 36px; background: #111; border-radius: 14px; border: 1px solid #1a1a1a; }
    h1 { font-size: 30px; margin-bottom: 12px; color: #fff; font-family: 'Inter', sans-serif; font-weight: 700; }
    .subtitle { color: #888; margin-bottom: 32px; font-size: 15px; line-height: 1.6; font-family: 'Inter', sans-serif; }
    .form-group { margin-bottom: 16px; }
    label { display: block; color: #aaa; font-size: 13px; margin-bottom: 6px; text-transform: uppercase; letter-spacing: 0.5px; }
    input[type="email"] { width: 100%; padding: 12px 16px; background: #1a1a1a; border: 1px solid #333; border-radius: 8px; color: #fff; font-size: 15px; outline: none; }
    input[type="email"]:focus { border-color: #4ade80; }
    button { width: 100%; padding: 14px; background: #4ade80; color: #000; border: none; border-radius: 8px; font-size: 16px; font-weight: 600; cursor: pointer; margin-top: 6px; }
    button:hover { background: #22c55e; }
    .message { margin-top: 16px; padding: 12px; border-radius: 8px; font-size: 14px; display: none; }
    .success { background: #052e16; color: #4ade80; border: 1px solid #166534; }
    .error { background: #2e0505; color: #f87171; border: 1px solid #651616; }
    .sources { margin-top: 30px; padding-top: 20px; border-top: 1px solid #222; }
    .sources h3 { font-size: 13px; color: #666; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 10px; }
    .sources ul { list-style: none; display: flex; flex-wrap: wrap; gap: 8px; }
    .sources li { background: #1a1a1a; padding: 4px 10px; border-radius: 4px; font-size: 12px; color: #888; }
</style>
</head>
<body>
<div class="container">
    <h1>☀️ Halal Tech Daily</h1>
    <p class="subtitle">Daily tech news without the noise. No crypto shilling, no gambling, no clickbait. Just honest tech coverage — curated every morning at 8:30 AM IST.</p>

    <form id="signupForm">
        <div class="form-group">
            <label for="email">Your email</label>
            <input type="email" id="email" name="email" placeholder="you@example.com" required>
        </div>
        <button type="submit">Subscribe — it's free</button>
    </form>

    <div id="msg" class="message"></div>

    <div class="sources">
        <h3>Sources we follow</h3>
        <ul>
            <li>Hacker News</li>
            <li>TechCrunch</li>
            <li>Ars Technica</li>
            <li>Lobste.rs</li>
            <li>Inc42</li>
            <li>The Verge</li>
            <li>Wired</li>
            <li>Rest of World</li>
            <li>Muslim Tech Wire</li>
            <li>Fintechnews ME</li>
        </ul>
    </div>
</div>

<script>
document.getElementById('signupForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const email = document.getElementById('email').value;
    const msg = document.getElementById('msg');
    try {
        const resp = await fetch('/api/subscribe', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({email})
        });
        const data = await resp.json();
        msg.style.display = 'block';
        msg.className = 'message ' + (resp.ok ? 'success' : 'error');
        msg.textContent = data.message;
    } catch (err) {
        msg.style.display = 'block';
        msg.className = 'message error';
        msg.textContent = 'Something went wrong. Please try again.';
    }
});
</script>
</body>
</html>
"""

@app.route("/")
def home():
    return render_template_string(LANDING_PAGE)

@app.route("/api/subscribe", methods=["POST"])
def subscribe():
    data = request.json
    if not data or not data.get("email"):
        return jsonify({"message": "Email is required"}), 400

    email = data["email"].strip().lower()
    token = hashlib.sha256(f"{email}{time.time()}{os.urandom(8).hex()}".encode()).hexdigest()

    conn = get_db()
    # Check if already subscribed
    existing = conn.execute("SELECT confirmed FROM subscribers WHERE email = ?", (email,)).fetchone()
    if existing:
        conn.close()
        if existing["confirmed"]:
            return jsonify({"message": "You're already subscribed! Check your email for issues."}), 200
        else:
            # Resend confirmation
            send_email(email, "Confirm your Halal Tech Daily subscription",
                f"<p>Hey! You requested to subscribe to Halal Tech Daily. Click the link below to confirm:</p>"
                f"<p><a href='http://{DOMAIN}/confirm?token={token}'>Confirm Subscription</a></p>"
                f"<p>If you didn't request this, ignore this email.</p>")
            return jsonify({"message": "Confirmation email resent! Please check your inbox."}), 200

    # New subscriber
    conn.execute("INSERT INTO subscribers (email, token, confirmed, created_at) VALUES (?, ?, 0, ?)",
                 (email, token, int(time.time())))
    conn.commit()
    conn.close()

    # Send confirmation email
    send_email(email, "Confirm your Halal Tech Daily subscription",
        f"<p>Hey! You requested to subscribe to Halal Tech Daily. Click the link below to confirm:</p>"
        f"<p><a href='https://{DOMAIN}/confirm?token={token}'>Confirm Subscription</a></p>"
        f"<p>If you didn't request this, ignore this email.</p>")

    return jsonify({"message": "Check your email to confirm your subscription!"}), 201

@app.route("/confirm")
def confirm():
    token = request.args.get("token", "")
    if not token:
        return "Invalid link.", 400

    conn = get_db()
    row = conn.execute("UPDATE subscribers SET confirmed = 1, confirmed_at = ? WHERE token = ? AND confirmed = 0",
                       (int(time.time()), token)).rowcount
    conn.commit()
    conn.close()

    if row:
        return render_template_string("""
            <html><body style="background:#0a0a0a;color:#4ade80;font-family:sans-serif;
            display:flex;align-items:center;justify-content:center;height:100vh;text-align:center">
            <div><h1>✅ You're in!</h1><p style="color:#888">Your first issue drops tomorrow morning.</p></div></body></html>
        """)
    return "Invalid or expired link.", 400

@app.route("/unsubscribe")
def unsubscribe():
    email = request.args.get("email", "")
    token = request.args.get("token", "")
    if not email:
        return render_template_string("""
            <html><body style="background:#0a0a0a;color:#e0e0e0;font-family:sans-serif;
            display:flex;align-items:center;justify-content:center;height:100vh;text-align:center">
            <div><h1 style="color:#f87171">Unsubscribe</h1>
            <form method="POST" action="/api/unsubscribe">
                <input type="email" name="email" placeholder="Your email" required
                       style="padding:12px;background:#1a1a1a;border:1px solid #333;border-radius:8px;color:#fff;width:250px;margin:10px 0">
                <br><button type="submit" style="padding:12px 24px;background:#f87171;color:#000;border:none;border-radius:8px;cursor:pointer">Unsubscribe</button>
            </form></div></body></html>
        """)

@app.route("/api/unsubscribe", methods=["POST"])
def api_unsubscribe():
    email = (request.form.get("email") or request.json.get("email", "") if request.json else "").strip().lower()
    if not email:
        return jsonify({"message": "Email required"}), 400
    conn = get_db()
    conn.execute("DELETE FROM subscribers WHERE email = ?", (email,))
    conn.commit()
    conn.close()
    return render_template_string("""
        <html><body style="background:#0a0a0a;color:#4ade80;font-family:sans-serif;
        display:flex;align-items:center;justify-content:center;height:100vh;text-align:center">
        <div><h1>✅ Unsubscribed</h1><p style="color:#888">You've been removed from Halal Tech Daily.</p></div></body></html>
    """)

@app.route("/api/subscribers/count")
def subscriber_count():
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) as c FROM subscribers WHERE confirmed = 1").fetchone()["c"]
    conn.close()
    return jsonify({"confirmed": count})

# --- Admin: send newsletter (called by cron) ---
def get_confirmed_subscribers():
    conn = get_db()
    rows = conn.execute("SELECT email FROM subscribers WHERE confirmed = 1").fetchall()
    conn.close()
    return [r["email"] for r in rows]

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

# --- Admin page ---
ADMIN_USER = "basil"
ADMIN_USER = os.environ["ADMIN_USER"]
ADMIN_PASS = os.environ["ADMIN_PASS"]

def unauthorized():
    from flask import Response
    return Response(
        '<html><body style="background:#0a0a0a;color:#f87171;font-family:sans-serif;'
        'display:flex;align-items:center;justify-content:center;height:100vh;">'
        '<div><h1>401 - Unauthorized</h1><p>Invalid credentials.</p></div></body></html>',
        401,
        {'WWW-Authenticate': 'Basic realm="Halal Tech Daily Admin"'}
    )

ADMIN_PAGE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Admin - Halal Tech Daily</title>
<style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0a0a0a; color: #e0e0e0; padding: 30px; }
    .container { max-width: 900px; margin: 0 auto; }
    h1 { color: #4ade80; font-size: 24px; margin-bottom: 5px; }
    .subtitle { color: #666; font-size: 13px; margin-bottom: 30px; }
    .stats { display: flex; gap: 20px; margin-bottom: 30px; }
    .stat-box { background: #141414; border: 1px solid #222; border-radius: 8px; padding: 20px; flex: 1; text-align: center; }
    .stat-box .number { font-size: 36px; font-weight: 700; color: #4ade80; }
    .stat-box .label { font-size: 12px; color: #888; text-transform: uppercase; letter-spacing: 1px; margin-top: 5px; }
    h2 { color: #fff; font-size: 16px; margin: 30px 0 15px; padding-bottom: 8px; border-bottom: 1px solid #222; }
    table { width: 100%; border-collapse: collapse; }
    th { text-align: left; color: #888; font-size: 11px; text-transform: uppercase; letter-spacing: 1px; padding: 10px 12px; border-bottom: 1px solid #333; }
    td { padding: 10px 12px; border-bottom: 1px solid #1a1a1a; font-size: 13px; }
    tr:hover td { background: #141414; }
    .badge { padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }
    .confirmed { background: #052e16; color: #4ade80; }
    .pending { background: #2e2a05; color: #fbbf24; }
    .schema { background: #141414; border: 1px solid #222; border-radius: 8px; padding: 15px; font-family: 'Courier New', monospace; font-size: 12px; color: #888; white-space: pre; }
    .logout { float: right; color: #f87171; text-decoration: none; font-size: 13px; }
</style>
</head>
<body>
<div class="container">
    <a href="/" class="logout">Logout</a>
    <h1>Admin Dashboard</h1>
    <p class="subtitle">Halal Tech Daily - Subscriber Management</p>

    <div class="stats">
        <div class="stat-box">
            <div class="number">{{ confirmed }}</div>
            <div class="label">Confirmed</div>
        </div>
        <div class="stat-box">
            <div class="number">{{ pending }}</div>
            <div class="label">Pending</div>
        </div>
        <div class="stat-box">
            <div class="number">{{ total }}</div>
            <div class="label">Total</div>
        </div>
    </div>

    <h2>Subscribers</h2>
    <table>
        <tr>
            <th>ID</th>
            <th>Email</th>
            <th>Status</th>
            <th>Signed Up</th>
            <th>Confirmed</th>
        </tr>
        {{ rows }}
    </table>

    <h2>Database Schema</h2>
    <div class="schema">CREATE TABLE subscribers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    name TEXT,
    token TEXT NOT NULL,
    confirmed INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    confirmed_at INTEGER
);</div>
</div>
</body>
</html>
"""

@app.route("/admin")
def admin():
    auth = request.authorization
    if not auth or auth.username != ADMIN_USER or auth.password != ADMIN_PASS:
        return unauthorized()

    conn = get_db()
    rows = conn.execute("""
        SELECT id, email, confirmed, created_at, confirmed_at 
        FROM subscribers ORDER BY id DESC
    """).fetchall()

    confirmed = sum(1 for r in rows if r["confirmed"] == 1)
    pending = sum(1 for r in rows if r["confirmed"] == 0)
    total = len(rows)

    row_html = ""
    from datetime import datetime
    for r in rows:
        status = '<span class="badge confirmed">Confirmed</span>' if r["confirmed"] else '<span class="badge pending">Pending</span>'
        created = datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d %H:%M") if r["created_at"] else "-"
        confirmed_at = datetime.fromtimestamp(r["confirmed_at"]).strftime("%Y-%m-%d %H:%M") if r["confirmed_at"] else "-"
        row_html += f"<tr><td>{r['id']}</td><td>{r['email']}</td><td>{status}</td><td>{created}</td><td>{confirmed_at}</td></tr>"

    page = ADMIN_PAGE
    page = page.replace("{{ confirmed }}", str(confirmed))
    page = page.replace("{{ pending }}", str(pending))
    page = page.replace("{{ total }}", str(total))
    page = page.replace("{{ rows }}", row_html)

    conn.close()
    return render_template_string(page)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
