# Halal Tech Daily — Hosting Architecture Document

**Last updated:** May 27, 2026
**Author:** OWL (for Basil)

---

## 1. Overview

Halal Tech Daily is hosted entirely on a single AWS EC2 instance. The website (`halaltechdaily.xyz`), newsletter pipeline, subscriber database, and email sending all run on this one machine.

**Key facts:**
- **Server:** AWS EC2 t3.micro (2 vCPU, 1 GB RAM)
- **OS:** Amazon Linux 2023
- **Public IP:** <EC2 Elastic IP>
- **Domain:** `halaltechdaily.xyz` (GoDaddy)
- **SSL:** Let's Encrypt via Certbot
- **Cost:** ~$8-10/month (EC2) + Rs.99/year (domain)

---

## 2. Architecture Diagram

```
                    Internet
                       │
                       ▼
              ┌─────────────────┐
              │   GoDaddy DNS   │
              │  A record → IP  │
              └────────┬────────┘
                       │
                       ▼
              ┌─────────────────┐
              │  AWS EC2        │
              │  t3.micro       │
              │                 │
              │  ┌───────────┐  │
              │  │  Nginx    │  │  ← Port 80/443 (reverse proxy)
              │  │  (proxy)  │  │
              │  └─────┬─────┘  │
              │        │        │
              │  ┌─────▼─────┐  │
              │  │  Gunicorn │  │  ← Port 8080 (WSGI server)
              │  │  (2 workers)│ │
              │  └─────┬─────┘  │
              │        │        │
              │  ┌─────▼─────┐  │
              │  │  Flask    │  │  ← app.py (landing page, signup, admin)
              │  │  app      │  │
              │  └───────────┘  │
              │                 │
              │  ┌───────────┐  │
              │  │ pipeline  │  │  ← pipeline.py (cron, 8:30 AM IST)
              │  │ .py       │  │
              │  └───────────┘  │
              │                 │
              │  ┌───────────┐  │
              │  │ SQLite DB │  │  ← subscribers.db
              │  └───────────┘  │
              │                 │
              │  ┌───────────┐  │
              │  │  .env     │  │  ← Secrets (API keys, passwords)
              │  └───────────┘  │
              └─────────────────┘
```

---

## 3. Request Flow (Website Visit)

1. User visits `https://halaltechdaily.xyz`
2. DNS resolves to EC2 public IP
3. Request hits **Nginx** on port 443 (HTTPS)
4. Nginx terminates SSL (Let's Encrypt certificate)
5. Nginx proxies to **Gunicorn** on `127.0.0.1:8080`
6. Gunicorn runs the **Flask** app (`app.py`)
7. Flask returns the landing page HTML
8. Response flows back through Gunicorn → Nginx → User

---

## 4. Key Components

### 4.1 Nginx (Reverse Proxy)

**Config:** `/etc/nginx/conf.d/halaltechdaily.conf`

- Listens on port 80 (HTTP) and 443 (HTTPS)
- Redirects all HTTP to HTTPS
- Proxies all requests to Flask via Gunicorn on port 8080
- Handles SSL termination (Let's Encrypt certs)
- Passes real IP and protocol headers to Flask

### 4.2 Gunicorn (WSGI Server)

**Started by:** systemd service `newsletter.service`

- Binds to `127.0.0.1:8080` (local only, not exposed to internet)
- Runs 2 worker processes
- Serves the Flask app (`app:app`)
- Auto-restarts on failure (systemd `Restart=always`)
- Uses the hermes-agent venv Python

### 4.3 Flask App (`app.py`)

**Location:** `/home/ec2-user/newsletter/app.py`

Handles:
- **Landing page** (`/`) — signup form, source list
- **Subscribe API** (`POST /api/subscribe`) — double opt-in flow
- **Confirm** (`/confirm?token=...`) — email confirmation
- **Unsubscribe** (`/unsubscribe`) — removal page
- **Admin** (`/admin`) — subscriber dashboard (HTTP Basic Auth)
- **Subscriber count** (`GET /api/subscribers/count`)

### 4.4 Newsletter Pipeline (`pipeline.py`)

**Location:** `/home/ec2-user/newsletter/pipeline.py`

Runs daily at 8:30 AM IST via Hermes cron job:
1. Fetches articles from 11 sources (HN, TechCrunch, Ars Technica, Lobste.rs, Inc42, The Verge, Wired, Rest of World, Muslim Tech Wire, Fintechnews ME)
2. Filters out haram content (crypto, gambling, adult, movies/TV)
3. Deduplicates by URL
4. Round-robin selection (20 articles, fair source distribution)
5. Builds HTML email (dark theme, Georgia + Inter fonts)
6. Sends via Resend API to confirmed subscribers
7. Silent on success, alerts on failure

### 4.5 Subscriber Database

**Location:** `/home/ec2-user/newsletter/subscribers.db` (SQLite)

Schema:
```
subscribers (
    id INTEGER PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    name TEXT,
    token TEXT NOT NULL,
    confirmed INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    confirmed_at INTEGER
)
```

### 4.6 Secrets (`.env`)

**Location:** `/home/ec2-user/newsletter/.env` (gitignored)

```
RESEND_API_KEY=<your-resend-api-key>
FROM_EMAIL=newsletter@halaltechdaily.xyz
DOMAIN=halaltechdaily.xyz
ADMIN_USER=<admin-username>
ADMIN_PASS=<admin-password>
```

Both `app.py` and `pipeline.py` load these via `python-dotenv`.

---

## 5. DNS Configuration

**Provider:** GoDaddy

| Record | Type | Value |
|--------|------|-------|
| `@` | A | <EC2 Elastic IP> |
| `www` | CNAME | halaltechdaily.xyz |

---

## 6. SSL/HTTPS

- **Provider:** Let's Encrypt via Certbot
- **Cert location:** `/etc/letsencrypt/live/halaltechdaily.xyz/`
- **Auto-renewal:** Certbot timer (systemd)
- **Nginx config:** Managed by Certbot (auto-configured)

---

## 7. EC2 Schedule

| Time (IST) | Event |
|------------|-------|
| 12:00 AM | EC2 stops (website goes down) |
| 8:00 AM | EC2 boots (systemd starts Flask + Nginx) |
| 8:30 AM | Newsletter pipeline runs (Hermes cron) |

**Downtime:** ~8 hours/day (12 AM – 8 AM)

---

## 8. Security

- All secrets in `.env` (not in code, not in git)
- `.env` is in `.gitignore`
- Admin page uses HTTP Basic Auth
- SSL enforced (HTTP → HTTPS redirect)
- Gunicorn binds to localhost only (127.0.0.1)
- EC2 security group: ports 80, 443 open; port 22 (SSH) restricted
- SQLite DB is local (no network exposure)

### 8.1 Subscriber token rotation (one-time, after C2)

A stale `subscribers.db.backup` (with real emails + tokens) was once committed to
git. Although it has been purged from history, rotate every token once so any copy
of the leaked tokens is dead even before the empty-clone sync:

```bash
cd /home/ec2-user/newsletter
git fetch origin && git reset --hard origin/<deployed-branch>   # one-time, after the history rewrite
python3 tools/rotate_subscriber_tokens.py                       # dry-run first
python3 tools/rotate_subscriber_tokens.py --leaked-tokens leaked.txt   # optional: abort if leaked tokens live
python3 tools/rotate_subscriber_tokens.py --apply
```

The script backs the DB up first, writes an `old → new` mapping to
`subscribers.db.token-rotation-*.log` (keep it server-side, never commit it), and
works even if the leaked file is gone from every clone.

Effects of rotation:
- All previously-issued `/preferences?token=...` / unsubscribe links stop working
  until each subscriber's next newsletter is sent (they get a fresh token in the footer).
- The admin page is unaffected — it reads the DB directly, not subscriber tokens.
- Pending confirmation links for unconfirmed subscribers are invalidated; they
  re-confirm via a fresh subscribe.

Verification after rotation:

```bash
# No live token may equal any value from the old backup
python3 tools/rotate_subscriber_tokens.py --leaked-tokens leaked.txt
# → "none of the N known leaked tokens are live"

# Admin page still lists everyone (logged-in browser check)
curl -u <admin> https://halaltechdaily.xyz/admin
```

---

## 9. Backup

- **GitHub:** `Basil22/halaltechdaily.xyz` (code only, private repo)
- **GitHub:** `Basil22/hermes-backup` (full system snapshot)
- **Auto-push:** Hourly via Hermes cron job
- **NOT backed up:** `subscribers.db` (only on EC2 disk)

---

## 10. Known Limitations

1. **8-hour daily downtime** — EC2 stops at midnight, boots at 8 AM
2. **Single point of failure** — one EC2 instance, no redundancy
3. **SQLite on local disk** — if EC2 disk fails, subscriber data is lost
4. **No CDN** — all traffic hits EC2 directly
5. **1 GB RAM** — limited headroom for growth

---

## 11. Future Improvements (When Traction Justifies)

1. **Static landing page on S3/CloudFront** — website stays up 24/7 even when EC2 is off
2. **RDS (PostgreSQL)** — managed database, automated backups
3. **Auto Scaling** — handle traffic spikes
4. **CloudFront CDN** — faster global delivery
5. **Route 53** — migrate DNS from GoDaddy for better AWS integration
