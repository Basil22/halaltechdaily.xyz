# ☀️ Halal Tech Daily

A daily tech newsletter curated through an ethical lens — no crypto shilling, no gambling, no clickbait, no haram content. Built for the ummah, one newsletter at a time.

**Live site:** [halaltechdaily.xyz](https://halaltechdaily.xyz)

---

## Table of Contents

- [What It Is](#what-it-is)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [URL Routes](#url-routes)
- [How It Works](#how-it-works)
- [Deployment](#deployment)
- [Configuration](#configuration)
- [Database Schema](#database-schema)
- [Email Template](#email-template)
- [Cron Jobs](#cron-jobs)
- [Security](#security)
- [Backup](#backup)

---

## What It Is

Halal Tech Daily is a daily newsletter that aggregates tech news from 10+ sources, filters out haram content (crypto, gambling, adult, movies/TV), and delivers a clean, curated email every morning at 8:30 AM IST.

**Features:**
- 📰 Daily curated tech news from 10 sources
- 🚫 Automatic haram content filtering (keywords + community flagging)
- 🌙 Muslim Tech Spotlight section
- 📖 Daily hadith in every email
- ⚙️ Subscriber preferences (topic toggles + source toggles)
- 🏷️ Community flagging — readers can flag sources/topics as haram
- 🌐 Community sources — subscribers can submit sources, admin approves them, others can opt-in
- 🕐 Timezone-aware delivery time display on landing page
- 📱 Mobile-responsive light-themed email design (editorial serif typography, emoji-free)
- 🔐 Double opt-in subscription flow
- 🛡️ Admin dashboard for subscriber + flag + community source management

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| **Language** | Python 3 |
| **Web Framework** | Flask |
| **WSGI Server** | Gunicorn (2 workers) |
| **Reverse Proxy** | Nginx |
| **Database** | SQLite (`subscribers.db`) |
| **Email Service** | Resend API |
| **SSL** | Let's Encrypt (Certbot) |
| **RSS Parsing** | feedparser |
| **Frontend** | Jinja2 templates, vanilla HTML/CSS |
| **Scheduling** | Hermes cron (pipeline), systemd (service) |
| **Hosting** | AWS EC2 t3.micro |
| **OS** | Amazon Linux 2023 |
| **DNS** | GoDaddy |
| **Version Control** | GitHub (`Basil22/halaltechdaily.xyz`) |

---

## Project Structure

```
newsletter/
├── app.py                      # Flask app — all web routes
├── pipeline.py                 # Newsletter pipeline — fetch, filter, build, send
├── db.py                       # Database helpers — subscribers, preferences, flags
├── config.py                   # Loads .env config
├── gen_preview.py              # Regenerates preview.html with live data
├── newsletter.service          # systemd service file (Gunicorn)
├── subscribers.db              # SQLite database (gitignored)
├── .env                        # Secrets — API keys, passwords (gitignored)
├── email_templates/
│   └── newsletter.html         # Reference email shell (light theme, mobile-responsive)
├── templates/
│   ├── landing.html            # Homepage — signup form with source list
│   ├── success.html            # Post-signup confirmation page
│   ├── unsubscribe.html        # Unsubscribe page
│   ├── preferences.html        # Subscriber preferences (topics, sources, flagging)
│   ├── admin.html              # Admin dashboard — subscriber list
│   ├── admin_flags.html        # Admin — flag review queue
│   ├── admin_sources.html      # Admin — custom sources list
│   ├── admin_community_sources.html  # Admin — community source review
│   └── sample.html             # Preview page wrapper
├── data/
│   ├── hadiths.py              # Collection of hadiths (rotated daily)
│   └── haram_keywords.py       # Blocked keywords + halal filter logic
├── preview.html                # Auto-generated preview (regen via gen_preview.py)
└── HOSTING.md                  # Hosting architecture document
```

---

## URL Routes

### Public Routes

| Route | Method | Description |
|-------|--------|-------------|
| `/` | GET | Landing page — signup form with source list |
| `/confirm?token=...` | GET | Email confirmation page (double opt-in) |
| `/unsubscribe` | GET | Unsubscribe page |
| `/preview` | GET | Newsletter preview (read-only, links stripped) |
| `/preferences?token=...` | GET | Subscriber preferences page (topics, sources, flagging) |

### API Routes

| Route | Method | Auth | Description |
|-------|--------|------|-------------|
| `/api/subscribe` | POST | Public | Submit email for subscription (sends confirmation email) |
| `/api/unsubscribe` | POST | Public | Unsubscribe by email |
| `/api/subscribers/count` | GET | Public | Returns `{"count": N}` of confirmed subscribers |
| `/api/preferences?token=...` | GET | Token | Get subscriber preferences |
| `/api/preferences` | POST | Token | Update subscriber preferences |
| `/api/custom-source/check` | POST | Token | Submit a custom source URL (goes to pending for admin approval) |
| `/api/community-sources?token=...` | GET | Token | Get approved community sources for the subscriber |
| `/api/flag` | POST | Token | Flag a source or topic as haram |

### Admin Routes

| Route | Method | Auth | Description |
|-------|--------|------|-------------|
| `/admin` | GET | HTTP Basic Auth | Subscriber dashboard — list, export, manage |
| `/admin/flags` | GET | HTTP Basic Auth | Flag review queue — approve/reject community flags |
| `/admin/flags/review` | POST | HTTP Basic Auth | Approve or reject a flagged item |
| `/admin/sources` | GET | HTTP Basic Auth | Custom sources list (subscriber-added) |
| `/admin/community-sources` | GET | HTTP Basic Auth | Community sources — review pending submissions |
| `/admin/community-sources/review` | POST | HTTP Basic Auth | Approve or reject a community source submission |

### Query Parameters

- `token` — SHA256 subscriber token (used in preferences, flagging, confirmation)
- `email` — Subscriber email (alternative to token in some routes)
- `#flag` — Anchor to auto-open flag form on preferences page

---

## How It Works

### Subscription Flow

1. User enters email on landing page → `POST /api/subscribe`
2. System generates SHA256 token, stores subscriber as unconfirmed
3. Confirmation email sent via Resend with `halaltechdaily.xyz/confirm?token=...`
4. User clicks link → subscriber marked as `confirmed = 1`
5. User redirected to preferences page to customize topics

### Newsletter Pipeline (Daily, 8:30 AM IST)

```
Fetch → Filter → Deduplicate → Categorize → Build Email → Send
```

1. **Fetch** — Pulls from 10 sources: Hacker News, TechCrunch, Ars Technica, Lobste.rs, Inc42, The Verge, Wired, Rest of World, Muslim Tech Wire, Fintechnews ME
2. **Filter** — Removes articles matching haram keywords (crypto, gambling, adult, movies/TV, etc.)
3. **Deduplicate** — By URL across all sources
4. **Round-Robin** — Fair distribution: picks one article from each source in rotation until 20 articles selected
5. **Flag Filter** — Removes articles from community-flagged sources or matching flagged topic keywords
6. **Categorize** — AI & Agents, Startups, MENA & Asia, Dev Tools, Security, Big Tech, Cloud, General
7. **Build Email** — Dark-themed HTML with sections, Muslim Tech Spotlight, daily hadith, personalized footer links
8. **Send** — Via Resend API to all confirmed subscribers with their topic preferences applied

### Community Flagging Flow

1. Reader clicks "Flag Content" in email footer → goes to `/preferences?token=...#flag`
2. Submits flag form: type (source/topic) + value + reason
3. Flag stored in `flagged_items` table with status `pending`
4. Admin reviews at `/admin/flags` → approves or rejects
5. Approved flags automatically block future articles from that source or matching that keyword

### Community Sources Flow

1. Subscriber enters a URL in "Add Custom Source" on preferences page
2. System validates the URL (RSS or webpage) → adds to `custom_sources` with status `pending`
3. Submitter gets a confirmation that the source is under review
4. Admin reviews pending submissions at `/admin/community-sources`
5. Admin approves or rejects the source
6. Once approved, the source appears in **Community Sources** section for ALL subscribers
7. Community sources are **disabled by default** for other subscribers — they must opt-in via preferences
8. The original submitter keeps it enabled for themselves automatically

---

## Deployment

### Server

- **AWS EC2 t3.micro** (2 vCPU, 1 GB RAM, Amazon Linux 2023)
- **Nginx** on port 80/443 → reverse proxies to Gunicorn on 127.0.0.1:8080
- **Gunicorn** runs Flask app with 2 workers
- **systemd** service (`newsletter.service`) auto-starts Gunicorn on boot
- **Let's Encrypt** SSL via Certbot with auto-renewal

### DNS

| Record | Type | Value |
|--------|------|-------|
| `@` | A | EC2 Elastic IP |
| `www` | CNAME | halaltechdaily.xyz |

### Schedule

| Time (IST) | Event |
|------------|-------|
| 8:00 AM | EC2 boots, systemd starts Flask + Nginx |
| 8:30 AM | Newsletter pipeline runs |
| 12:00 AM | EC2 stops |

### How to Deploy Changes

```bash
# SSH into EC2
ssh -i key.pem ec2-user@<EC2-IP>

# Pull latest code
cd /home/ec2-user/newsletter
git pull

# Restart Flask
sudo systemctl restart newsletter

# Regenerate preview (optional)
python3 gen_preview.py
```

---

## Configuration

### Environment Variables (`.env`)

```env
RESEND_API_KEY=re_xxxxxxxxxxxx
FROM_EMAIL=newsletter@halaltechdaily.xyz
DOMAIN=halaltechdaily.xyz
ADMIN_USER=admin
ADMIN_PASS=<secure-password>
```

### Haram Keywords

Edit `data/haram_keywords.py` to add/remove blocked keywords. The `is_halal_friendly()` function checks both title and summary against the blocklist.

### Hadiths

Edit `data/hadiths.py` to add/remove hadiths. One is selected per day based on day-of-year rotation.

### Email Design

The email is assembled at runtime by `email_design.py` (design tokens, masthead, article grids,
hadith/friday/spotlight blocks, footer) via `pipeline.build_email()`. `email_templates/newsletter.html`
is a reference-only shell that mirrors the same layout. All styles are inline (email-client safe),
mobile responsive via the single `@media` rule.

---

## Database Schema

### `subscribers` Table

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | Auto-increment ID |
| `email` | TEXT UNIQUE | Subscriber email |
| `name` | TEXT | Optional name |
| `token` | TEXT | SHA256 token for URL auth |
| `confirmed` | INTEGER | 0 = pending, 1 = confirmed |
| `created_at` | INTEGER | Unix timestamp |
| `confirmed_at` | INTEGER | Unix timestamp |

### `preferences` Table

| Column | Type | Description |
|--------|------|-------------|
| `subscriber_id` | INTEGER FK | Links to subscribers.id |
| `pref_key` | TEXT | e.g. `topic_ai`, `source_techcrunch` |
| `pref_value` | TEXT | `1` (enabled) or `0` (disabled) |

### `flagged_items` Table

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | Auto-increment ID |
| `subscriber_id` | INTEGER FK | Who submitted the flag |
| `flag_type` | TEXT | `source` or `topic` |
| `flag_value` | TEXT | Domain or keyword |
| `reason` | TEXT | Why it was flagged |
| `status` | TEXT | `pending`, `approved`, `rejected` |
| `created_at` | INTEGER | Unix timestamp |
| `reviewed_at` | INTEGER | Unix timestamp |

### `custom_sources` Table

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | Auto-increment ID |
| `subscriber_id` | INTEGER FK | Who added the source |
| `source_name` | TEXT | Display name |
| `source_url` | TEXT | RSS feed or webpage URL |
| `source_type` | TEXT | `rss` or `page` |
| `enabled` | INTEGER | 1 = active for this subscriber, 0 = removed |
| `status` | TEXT | `pending`, `approved`, `rejected` (admin approval workflow) |
| `created_at` | INTEGER | Unix timestamp |
| `reviewed_at` | INTEGER | Unix timestamp (when admin reviewed) |

---

## Email Template

- **Design:** Dark theme (#111 background, #4ade80 green accent, #fbbf24 gold for spotlight)
- **Fonts:** Georgia (body), Inter (headings) — web-safe fallbacks
- **Responsive:** `@media` queries for screens ≤600px
- **Sections per email:**
  - Header with date + tagline
  - Article categories (AI, Startups, MENA, Dev Tools, Security, Big Tech, Cloud, General)
  - Muslim Tech Spotlight (articles from Muslim Tech Wire + Fintechnews ME)
  - Daily Hadith
  - Footer: Preferences · Flag Content · Unsubscribe · Visit Site

---

## Cron Jobs

| Job | Schedule | Description |
|-----|----------|-------------|
| Newsletter pipeline | 8:30 AM IST daily | Fetch, filter, build, send newsletter |
| GitHub backup | Hourly | Auto-push code to `Basil22/hermes-backup` |

---

## Security

- All secrets in `.env` (gitignored) — never hardcoded
- Admin routes protected by HTTP Basic Auth
- Subscriber tokens are SHA256 hashes (unguessable)
- Gunicorn binds to localhost only (127.0.0.1:8080)
- SSL enforced — all HTTP redirected to HTTPS
- EC2 security group: ports 80, 443 open; SSH restricted
- SQLite DB is local only (no network exposure)
- No PII stored in Notion or external services

---

## Backup

| What | Where | Frequency |
|------|-------|-----------|
| Code | GitHub `Basil22/halaltechdaily.xyz` | Every push |
| Full system snapshot | GitHub `Basil22/hermes-backup` | Hourly (Hermes cron) |
| Subscriber DB | EC2 local disk only | Not backed up |

> ⚠️ **Note:** `subscribers.db` is only on EC2 disk. If the instance is terminated, subscriber data is lost. Consider migrating to RDS or regular S3 backups as the list grows.

---

## Future Improvements

See **[docs/feature-tracking.md](docs/feature-tracking.md)** for the full consolidated feature checklist.

Completed:
- [x] Community sources — shared source pool with admin approval
- [x] Timezone-aware delivery time on landing page

Pending (16 items across 7 categories):
- Infrastructure: Static landing page (S3/CloudFront), PostgreSQL (RDS), Search, API rate limiting
- Community: Muslim Creator of the Week, Discord news source
- Content: Region-based curation
- Delivery: RSS feed, Telegram, WhatsApp
- Admin: Role-based access control
- Analytics: Email open/click tracking
- Security: Weekly API key rotation, switch to direct provider

---

*Built with ❤️ for the ummah. No crypto, no gambling, no noise.*
