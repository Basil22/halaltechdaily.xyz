# Halal Tech Daily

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
- [Email Design](#email-design)
- [Dark Mode](#dark-mode)
- [Telegram Admin Bot](#telegram-admin-bot)
- [Cron Jobs](#cron-jobs)
- [Security](#security)
- [Backup](#backup)

---

## What It Is

Halal Tech Daily aggregates tech news from 20+ active sources (RSS, Hacker News API, and community-submitted feeds), filters out haram content (crypto, gambling, adult, movies/TV, matrimonial matchmaking, etc.), and delivers a cleanly curated, region-timed email every morning at 8:30 AM in each subscriber's timezone.

**Features:**

- **Daily news** — curated tech news from 20+ sources (9 defaults + approved community sources)
- **Halal filter** — automatic haram content filtering (keywords + community flagging)
- **Muslim Tech Spotlight** — featured section in every edition
- **Daily hadith** — in every email (plus special Friday hadith + Quran block)
- **Region-aware delivery** — each subscriber receives the newsletter around 8:30 AM in their own region/timezone (10 regions)
- **Subscriber preferences** — topic toggles + source toggles, region, per-source limits
- **Community flagging** — readers can flag sources/topics as haram
- **Community sources** — subscribers submit sources, admins approve, others opt-in
- **Archive page** — past editions grouped by month
- **User feedback** — public feedback form + admin review queue, and a `/feedbacks` Telegram command
- **Support system** — secure UPI QR-reveal, PayPal, and Ko-fi links for donations
- **Dark mode** — automatic (follows device/browser theme) + manual toggle, persisted per visitor
- **Timezone-aware delivery** — delivery time display on landing page
- **Emoji-free design** — mobile-responsive light-themed email (editorial serif typography)
- **Double opt-in** — subscription flow with SHA256 token auth
- **Admin dashboard** — role-based access control, rate-limited public APIs, bcrypt-hashed admin accounts, explicit logout
- **Preference insights** — aggregate topic/source/region/frequency stats for confirmed subscribers, plus an admin/moderator editor to view and change any subscriber's preferences on their behalf
- **Telegram admin bot** — `/report` send reports, `/feedbacks`, inline Approve/Reject buttons for flag and community-source reviews
- **Telegram log viewer** — `/logs`, `/logs errors`, `/search`, `/live` + `/stop`, `/status`, `/sources check`: fetch, search, and stream the service's journal logs and probe source health from the bot (see `docs/telegram-log-bot.md`)

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| **Language** | Python 3 |
| **Web Framework** | Flask |
| **WSGI Server** | Gunicorn (2 workers) |
| **Reverse Proxy** | Nginx |
| **Database** | SQLite (`subscribers.db`) |
| **Email Service** | Resend API; optional Amazon SES for scheduled newsletters |
| **SSL** | Let's Encrypt (Certbot) |
| **RSS Parsing** | feedparser |
| **Auth** | bcrypt (admin accounts), SHA256 subscriber tokens |
| **Frontend** | Jinja2 templates, vanilla HTML/CSS/JS |
| **Scheduling** | Hermes cron (region pipeline runs), systemd (service) |
| **Hosting** | AWS EC2 t3.micro, 24/7 |
| **OS** | Amazon Linux 2023 |
| **DNS** | GoDaddy |
| **Version Control** | GitHub (`Basil22/halaltechdaily.xyz`) |

---

## Project Structure

```
newsletter/
├── app.py                      # Flask app — all web routes, Telegram webhook
├── pipeline.py                 # Newsletter pipeline — fetch, filter, build, send
├── db.py                       # Database helpers + schema (all tables)
├── config.py                   # Loads .env config
├── admin_auth.py               # Role-based auth (viewer/moderator/admin), bcrypt
├── admin_notifier.py           # Telegram notifications for pending reviews
├── email_design.py             # Email HTML builder (design tokens, sections, footer)
├── email_templates/
│   └── newsletter.html         # Reference email shell (light theme, mobile-responsive)
├── seed_sources.py             # Seeds the default sources into newsletter_sources
├── migrate_sources.py          # One-off migration for the unified sources table
├── gen_preview.py              # Regenerates preview.html with live data
├── staging.sh                  # Staging server on port 8081 (test before deploy)
├── run_newsletter.sh           # Runs the pipeline for one region (cron entrypoint)
├── newsletter.service          # systemd service file (Gunicorn)
├── subscribers.db              # SQLite database (gitignored)
├── .env                        # Secrets — API keys, passwords (gitignored)
├── templates/
│   ├── landing.html            # Homepage — signup form (region + email)
│   ├── success.html            # Post-signup confirmation page
│   ├── unsubscribe.html        # Unsubscribe page (token protected)
│   ├── unsubscribed.html       # Confirmation after unsubscribing
│   ├── preferences.html        # Subscriber preferences (topics, sources, region, flag, add source)
│   ├── feedback.html           # Public feedback form
│   ├── archive.html            # Archive listing grouped by month/year
│   ├── archive_detail.html     # Single archived edition
│   ├── sample.html             # Newsletter preview (live, read-only footer)
│   ├── admin.html              # Admin dashboard — stats + subscriber lists
│   ├── admin_preferences.html  # Admin — aggregate preference insights
│   ├── admin_subscriber.html   # Admin — per-subscriber preference editor
│   ├── admin_users.html        # Admin — account management (admin role only)
│   ├── admin_flags.html        # Admin — flag review queue
│   ├── admin_sources.html      # Admin — all sources (toggle active/disabled)
│   ├── admin_add_source.html   # Admin — add a source manually + review pending community sources
│   └── admin_feedback.html     # Admin — feedback review queue
├── static/
│   ├── style.css               # Design-token stylesheet (light + dark themes)
│   └── theme.js                # Dark mode toggle + persistence
├── data/
│   ├── hadiths.py              # Collection of hadiths (rotated daily)
│   ├── friday.py               # Friday-specific hadith, Quran verses, blessings
│   └── haram_keywords.py       # Blocked keywords + halal filter logic
├── preview.html                # Auto-generated preview (regen via gen_preview.py)
├── requirements.txt            # Python dependencies
├── docs/                       # Architecture, feature-tracking, workflows
├── HOSTING.md                  # Hosting architecture document
└── tools/                      # Helper scripts
```

---

## URL Routes

### Public Routes

| Route | Method | Description |
|-------|--------|-------------|
| `/` | GET | Landing page — signup form with region selector |
| `/confirm?token=...` | GET | Email confirmation page (double opt-in) |
| `/unsubscribe?token=...` | GET | Unsubscribe page (token required) |
| `/preferences?token=...` | GET | Subscriber preferences (topics, sources, region, flagging) |
| `/feedback` | GET | Public feedback form (category + optional email + message) |
| `/archive` | GET | Archive listing of past editions grouped by month |
| `/archive/<date_str>` | GET | Single archived edition (e.g. `June 05, 2026`) |
| `/preview` | GET | Newsletter preview (live data, footer read-only, links open new tab) |
| `/robots.txt` | GET | Robots policy (disallows `/admin`, `/api/`, private pages) |

### API Routes

| Route | Method | Auth | Description |
|-------|--------|------|-------------|
| `/api/subscribe` | POST | Public + rate-limited | Submit email + region for subscription (generic anti-enumeration reply) |
| `/api/unsubscribe` | POST | Token | Unsubscribe by token (never email-only) |
| `/api/subscribers/count` | GET | Public | Returns `{"count": N}` of confirmed subscribers |
| `/api/preferences?token=...` | GET | Token | Get subscriber preferences |
| `/api/preferences` | POST | Token | Update subscriber preferences (topics, sources, region) |
| `/api/custom-source/check` | POST | Token + rate-limited | Validate + submit a custom source URL (goes to pending) |
| `/api/flag` | POST | Token + rate-limited | Flag a source or topic as haram |
| `/api/feedback` | POST | Public + rate-limited | Submit user feedback (10/IP/hour) |
| `/api/telegram/callback` | POST | Webhook secret | Telegram bot updates (commands + inline callbacks) |

### Admin Routes

| Route | Method | Min Role | Description |
|-------|--------|----------|-------------|
| `/admin` | GET | viewer | Dashboard — subscriber stats + confirmed/pending lists |
| `/admin/preferences` | GET | moderator | Aggregate preference insights (topics, sources, regions, frequency) |
| `/admin/subscribers/<id>` | GET | moderator | View one subscriber's preferences (admin sees full email; moderator sees masked) |
| `/admin/subscribers/<id>/preferences` | POST | moderator | Save preference changes on a subscriber's behalf |
| `/admin/subscribers/<id>/reset-preferences` | POST | moderator | Reset a subscriber's topics/sources to platform defaults |
| `/admin/sources` | GET | moderator | All sources — toggle active/disabled |
| `/admin/sources/toggle` | POST | moderator | Enable/disable a source |
| `/admin/community-sources` | GET | moderator | Community sources — review pending submissions |
| `/admin/community-sources/add` | POST | moderator | Add a source manually |
| `/admin/community-sources/review` | POST | moderator | Approve or reject a community source |
| `/admin/flags` | GET | moderator | Flag review queue — approve/reject |
| `/admin/flags/review` | POST | moderator | Approve or reject a flagged item |
| `/admin/feedback` | GET | moderator | Feedback review queue with status filters |
| `/admin/feedback/<id>/review` | POST | moderator | Mark feedback read/resolved/rejected |
| `/admin/users` | GET | admin | Admin account management |
| `/admin/users/add` | POST | admin | Create an admin account |
| `/admin/users/<id>/delete` | POST | admin | Delete an admin account |

### Query Parameters

- `token` — SHA256 subscriber token, used everywhere subscriber identity is needed (never rely on bare email)
- `region` — Delivery region captured at signup and editable in preferences
- `#flag` — Anchor to auto-open the flag form on the preferences page

---

## How It Works

### Subscription Flow

1. User enters email + region on landing page → `POST /api/subscribe`
2. System generates a SHA256 token, stores an unconfirmed subscriber
3. A confirmation email is sent with `halaltechdaily.xyz/confirm?token=...`
4. User clicks the link → subscriber marked `confirmed = 1`
5. User is redirected to preferences to customize topics/sources/region
6. Public subscribe/unsubscribe/flag/feedback endpoints are rate-limited and reply generically so they never reveal whether an address exists

### Newsletter Pipeline (runner: `run_newsletter.sh "Region"`)

```
Fetch → Filter → Deduplicate → Round-Robin → Flag Filter → Categorize → Build Email → Send
```

1. **Fetch** — Pulls from all active sources in the `newsletter_sources` table (RSS feeds, Hacker News API, community sources). RSS articles are filtered to the last 24 hours only.
2. **Filter** — Removes articles matching haram keywords (crypto, gambling, adult, movies/TV, matrimonial matchmaking, etc.) via `data/haram_keywords.py`.
3. **Deduplicate** — By URL across all sources.
4. **Round-Robin** — Fair distribution — one article per source in rotation until the category targets are filled.
5. **Flag Filter** — Drops articles from community-flagged sources or matching flagged topic keywords.
6. **Categorize** — AI & Agents, Startups & Funding, MENA & Asia Tech, Dev Tools & Engineering, Security, Big Tech, Cloud & Infrastructure, General Tech.
7. **Build Email** — Light-themed editorial HTML via `email_design.py`: What's New banner, spotlight, per-category sections, daily hadith (+ Friday block), personalized footer.
8. **Send** — Via the configured newsletter provider (Resend by default, or SES) to confirmed subscribers in the target region, with their topic/source prefs applied.

Regions are sent independently: the cron invokes one `run_newsletter.sh "Region"` per region at its 8:30 AM window. A `.sent_today.json` marker and the `newsletter_sends` table prevent duplicate sends.

### Community Flagging Flow

1. Reader clicks "Flag Content" in the email footer → `/preferences?token=...#flag`
2. Submits flag: type (source/topic) + value + reason
3. Flag stored in `flagged_items` with status `pending`
4. Admin reviews at `/admin/flags` (or approves/rejects inline via the Telegram bot)
5. Approved flags automatically block future articles from that source or keyword

### Community Sources Flow

1. Subscriber enters a URL in "Add Custom Source" on the preferences page (validated, rate-limited)
2. Source is added to `custom_sources` / `newsletter_sources` with status `pending`
3. Admin reviews pending submissions at `/admin/community-sources` (or via Telegram inline buttons)
4. Once approved, the source joins the shared pool — visible to all subscribers, **off by default** unless the submitter or a subscriber opts in
5. The original submitter keeps it enabled automatically

### Feedback Flow

1. Reader clicks "Report Issue" in the email footer or landing page footer (or visits `/feedback`)
2. Submits category + optional email + message (`/api/feedback`, 10/IP/hour)
3. Admin reviews at `/admin/feedback` — New/Read/Resolved/Rejected filters with counts
4. Admin can also pull feedback via the Telegram bot (`/feedbacks`, `feedbacks all`)

---

## Deployment

### Server

- **AWS EC2 t3.micro** (2 vCPU, 1 GB RAM, Amazon Linux 2023) — running 24/7
- **Nginx** on ports 80/443 → reverse proxies to Gunicorn on 127.0.0.1:8080
- **Gunicorn** runs the Flask app with 2 workers
- **systemd** service (`newsletter.service`) auto-starts Gunicorn on boot
- **Let's Encrypt** SSL via Certbot with auto-renewal

### DNS

| Record | Type | Value |
|--------|------|-------|
| `@` | A | EC2 Elastic IP |
| `www` | CNAME | halaltechdaily.xyz |

### Staging Workflow (MANDATORY — NO EXCEPTIONS)

Every feature is tested on staging **before** production:

1. Create a feature branch
2. Test on EC2 port 8081 — `./staging.sh start`
3. Basil tests and explicitly approves
4. Create PR on GitHub → merge to main
5. Deploy to production (port 8080) — `sudo systemctl restart newsletter`

> **Never push directly to main, and never deploy to production without Basil's explicit approval.** See `docs/staging-workflow.md`.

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

# Telegram Admin Bot (optional)
ADMIN_TELEGRAM_BOT_TOKEN=
ADMIN_TELEGRAM_CHAT_ID=

# Optional: webhook secret. If set, pass it as secret_token when calling
# setWebhook and the callback verifies the X-Telegram-Bot-Api-Secret-Token header.
TELEGRAM_WEBHOOK_SECRET=

# Optional: external support/donation page (Ko-fi / Buy Me a Coffee).
# When set, a support card is added to the newsletter email and the Ko-fi
# overlay widget loads on public site pages (not preferences/admin). Leave empty to disable.
SUPPORT_URL=https://ko-fi.com/halaltechnews
```

An `.env.example` template is committed; never commit `.env` itself.

### SES for scheduled newsletters

Set `NEWSLETTER_EMAIL_PROVIDER=ses`, `SES_REGION=us-east-1`, and
`SES_CONFIGURATION_SET=halaltechdaily-newsletters` only after the approved cutover.
The default remains Resend. Signup confirmations, confirmation resends, reminders,
and samples always stay on Resend; keep `RESEND_API_KEY`.

See [SES newsletter setup](docs/ses-newsletters.md) for EC2 IAM permissions,
suppression/feedback configuration, read-only preflight, testing, and rollback.
Newsletter attempts retain provider message IDs and prevent replay of accepted
or uncertain submissions. Automatic provider fallback is not enabled.

### Haram Keywords

Edit `data/haram_keywords.py` to add/remove blocked keywords. `is_halal_friendly()` checks both title and summary, and `FILTERED_TITLE_KEYWORDS` catches matrimonial/matchmaking listings.

### Hadiths

Edit `data/hadiths.py` (daily rotation) and `data/friday.py` (Friday-specific hadith + Quran). One daily hadith is picked per day.

### Sources

The default source list lives in `seed_sources.py` (10 sources: Hacker News, TechCrunch, Ars Technica, Lobste.rs, Inc42, The Verge, Wired, Rest of World, Muslim Tech Wire, Fintechnews ME). The pipeline reads **all** active sources from the `newsletter_sources` table — including approved community sources and the 5 added Muslim/MENA sources. Enable/disable any source from `/admin/sources`.

### What's New Banner

`WHATS_NEW` in `pipeline.py` controls the announcement banner in the email — set `title`, `description`, `link_url`, `link_text`, and `expires_at` (UTC). Once the timestamp passes, the banner auto-disables.

### Email Design

The email is assembled at runtime by `email_design.py` (design tokens, masthead, What's New, spotlight, article grids, hadith/Friday blocks, footer) via `pipeline.build_email()`. `email_templates/newsletter.html` is a reference-only shell. All styles are inline (email-client safe) with a mobile-responsive `@media` rule. **Edit the email only through `email_design.py`.**

---

## Database Schema

Tables created by `init_db()` in `db.py`:

| Table | Purpose |
|-------|---------|
| `admin_users` | Admin accounts — bcrypt password hash, role (`viewer`/`moderator`/`admin`), active flag |
| `subscribers` | Subscribers — email, SHA256 token, region, confirmed status, timestamps |
| `subscriber_preferences` | Topic/source toggle rows per subscriber (`preference_type`, `preference_key`, `enabled`) |
| `admin_audit_log` | Admin/moderator actions taken on behalf of subscribers (actor, action, target, JSON details, timestamp) |
| `custom_sources` | Subscriber-submitted sources with admin approval status |
| `newsletter_sources` | Unified source pool — name, URL, type (`rss`/`hn`/`api`), fetch limit, status (`active`/`disabled`/`pending`) |
| `newsletter_archive` | Past editions — date, full HTML, article count |
| `newsletter_sends` | Send log per subscriber per region per date (+ status/errors) |
| `flagged_items` | Community haram flags with review status |
| `rate_limits` | Sliding-window rate limit counters |
| `feedback` | User feedback submissions with review status |

### `subscribers` Table

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | Auto-increment ID |
| `email` | TEXT UNIQUE | Subscriber email |
| `token` | TEXT | SHA256 token for URL auth |
| `region` | TEXT | Delivery region (10 supported) |
| `confirmed` | INTEGER | 0 = pending, 1 = confirmed |
| `created_at` | INTEGER | Unix timestamp |
| `confirmed_at` | INTEGER | Unix timestamp |

### `admin_users` Table

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | Auto-increment ID |
| `username` | TEXT UNIQUE | Login name |
| `password_hash` | TEXT | bcrypt hash (12 rounds) |
| `role` | TEXT | `viewer`, `moderator`, or `admin` |
| `created_at` | INTEGER | Unix timestamp |
| `is_active` | INTEGER | 1 = active, 0 = disabled |

---

## Email Design

- **Design:** Light editorial theme — warm paper background, green accent `#0d7a54`, gold `#a4740c`, plum accents, serif typography, emoji-free
- **Fonts:** Georgia (body), Inter (headings) — web-safe fallbacks
- **Responsive:** `@media` queries for screens ≤600px
- **Sections per email:**
  - Masthead with date + tagline
  - What's New banner (configurable)
  - Muslim Tech Spotlight
  - Article categories (AI & Agents, Startups & Funding, MENA & Asia Tech, Dev Tools, Security, Big Tech, Cloud & Infrastructure, General)
  - Daily Hadith (Friday editions add a special hadith + Quran blessing block)
  - Personalized footer: Preferences · Flag Content · Report Issue · Unsubscribe · Visit Site

---

## Dark Mode

- Every site page supports light and dark themes — driven by design tokens in `static/style.css` (`:root` custom properties; `html { color-scheme: light dark }`).
- **Auto-detect:** on first visit the site follows the device/browser theme via `prefers-color-scheme`.
- **Manual toggle:** a fixed sun/moon button (`class="theme-toggle"`) on every page switches themes instantly.
- **Persistence:** the visitor's explicit choice is stored in `localStorage` key `htd-theme` (`light` | `dark`) and always wins over the OS setting (cascade order: `:root` → `@media (prefers-color-scheme: dark)` → `:root[data-theme="dark"]` → `:root[data-theme="light"]`).
- A FOUC-blocking inline snippet reads the stored choice before the stylesheet loads, and `static/theme.js` (deferred) drives the toggle + a `matchMedia` listener so auto mode follows live OS changes.
- Colors were chosen for WCAG AA contrast (text/background ≈ 15.6:1, muted/surface ≈ 5.1:1). The email preview card follows the site theme; the actual email itself stays light.

---

## Telegram Admin Bot

See `docs/telegram-admin-notifications.md` for full setup. The bot:

- Reports pending community sources and flags, with inline **Approve/Reject** buttons (no web login needed)
- `/report` — newsletter send report (default today, `/report YYYY-MM-DD` for any date)
- `/feedbacks` — new feedback by default, `/feedbacks all` for everything (`/feedback` alias works as well)
- `/logs [N|errors]` — recent journal lines of the newsletter service (`/logs 100`, `/logs errors`)
- `/search <text>` — search the last 2000 journal lines
- `/live [minutes]` — stream new journal lines live (default 5 min, max 30); `/stop` ends it
- `/status` — service state, restarts, memory, last start time + recent error lines
- `/sources check` — probe every active source and get a classified health report (blocked / not-a-feed / no-fresh / filtered / OK)
- Webhook payloads are verified via the `TELEGRAM_WEBHOOK_SECRET` header when configured

Registering commands:

```bash
curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://<DOMAIN>/api/telegram/callback"}'

curl -X POST "https://api.telegram.org/bot<TOKEN>/setMyCommands" \
  -H "Content-Type: application/json" \
  -d '{"commands": [
        {"command":"report","description":"Get newsletter send report (usage: /report [YYYY-MM-DD])"},
        {"command":"feedback","description":"Get user feedback (usage: /feedback or /feedbacks [all])"},
        {"command":"logs","description":"Show recent app logs (usage: /logs [lines | errors])"},
        {"command":"search","description":"Search recent app logs (usage: /search text)"},
        {"command":"live","description":"Stream live app logs (usage: /live [minutes])"},
        {"command":"stop","description":"Stop a /live log stream"},
        {"command":"status","description":"Show newsletter service status"},
        {"command":"sources","description":"Check source health (usage: /sources check)"}]}'
```

See `docs/telegram-log-bot.md` for the one-time journal permission setup.

---

## Cron Jobs

| Job | Schedule | Description |
|-----|----------|-------------|
| Newsletter pipeline per region | Each region's 8:30 AM | `./run_newsletter.sh "Region"` for every supported region |
| Telegram pending-review notifier | Daily (~03:30 UTC) | Alerts admin to pending flags / community sources |
| GitHub backup | Hourly | Auto-push code to `Basil22/hermes-backup` |

---

## Security

- Admin access uses **role-based access control** (`admin_auth.py`): `admin` (full + user management), `moderator` (sources, flags, feedback, community approvals — no PII), `viewer` (dashboard stats only). Passwords hashed with bcrypt (12 rounds); login failure is timing-hardened against username enumeration.
- All secrets in `.env` (gitignored) — never hardcoded.
- Subscriber tokens are SHA256 hashes — unguessable, and unsubscribe is token-only (an email address alone can never remove a subscription).
- Public endpoints (subscribe, flag, feedback, custom-source check) are rate-limited via the `rate_limits` table and reply generically to prevent enumeration.
- Gunicorn binds to localhost only (127.0.0.1:8080 / 8081 for staging).
- SSL enforced — all HTTP redirected to HTTPS; `robots.txt` disallows admin/private paths.
- SQLite DB is local only (no network exposure).
- Telegram webhook optionally verified via `TELEGRAM_WEBHOOK_SECRET`.

---

## Backup

| What | Where | Frequency |
|------|-------|-----------|
| Code | GitHub `Basil22/halaltechdaily.xyz` | Every push |
| Full system snapshot | GitHub `Basil22/hermes-backup` | Hourly (Hermes cron) |
| Subscriber DB | EC2 local disk only | Not backed up |

> **Note:** `subscribers.db` is only on EC2 disk. If the instance is terminated, subscriber data is lost. Consider migrating to RDS or regular S3 backups as the list grows (see `HOSTING.md`).

---

## Subscriber management and confirmation resends

The public floating support button uses the green accent and **Keep it free**.
Admin subscriber lists use Confirmed/Pending tabs with 25 rows per page (50 and
100 are optional). Search, filters and pagination run in SQLite. The visible
list and counts refresh every 15 seconds while the page is visible and on focus.

- `/admin`: accepts `status=confirmed|pending`, `page`, and `per_page=25|50|100`, alongside existing filters.
- `/admin/subscriber-table`: authenticated JSON containing the rendered current table and filtered counts.
- `POST /api/admin/resend-confirmation`: accepts `subscriber_id`; returns an `outcome`, `code`, explanation, and next eligible time when relevant. Already-confirmed/removed recipients are skipped normally.
- `POST /api/admin/resend-all-pending`: starts a global job (filters do not limit recipients). Optional `mode=failed|remaining` plus `job_id` retries failed recipients or resumes unattempted recipients from that job.
- `GET /api/admin/resend-status`: accepts optional `job_id` and result `page`; returns progress, paginated recipient reasons, and recent job history. Older results remain available by job ID.

Sends have bounded timeouts, up to three transient attempts, and one provider
idempotency key per attempted message. Bulk jobs retain request keys when resuming
within the provider's 24-hour window. Account-wide failures and quotas pause a
job; remaining recipients are not attempted. Existing cooldowns remain 24 hours
for bulk and 60 seconds for manual sends. Both paths recheck subscriber status
before every provider attempt and share a database lease against concurrent sends.
An email accepted by the provider is not proof of inbox delivery.

Jobs, recipient results, and worker heartbeats persist in SQLite. An unresponsive
worker is marked interrupted after three minutes. **Resend history** lets an
operator revisit a paused job after retrying failures, then resume its remaining
recipients. Notification errors are sanitized and existing role restrictions and
email masking apply to the new reports. Historical sends without saved error
details cannot have their failure reasons reconstructed.

### Validation and rollout

Run from the project directory (no additional test dependencies):

```bash
python3 -m unittest discover -s tests -v
node tests/test_admin_subscribers.cjs
node --check static/admin_subscribers.js
```

Tests use a temporary SQLite database, synthetic subscribers, and mocked provider
responses. They do not send email to subscribers.

Before deploying, let any old resend worker finish and back up the active database
using SQLite's backup API. Stage the change against a separate database first.
`init_db()` applies additive, repeatable schema changes: three confirmation job/
lease tables, notification diagnostic columns, and lookup indexes. Existing
subscribers, confirmation tokens, and preferences are retained. After restarting
the app, verify both themes and mobile/desktop layouts, and smoke-test sends using
controlled test addresses before starting a subscriber-wide job.

---

## Future Improvements

See **[docs/feature-tracking.md](docs/feature-tracking.md)** for the full consolidated feature checklist and the mandatory staging workflow.

Planned / in discussion:
- Infrastructure: PostgreSQL via RDS, static landing page on S3/CloudFront, search, more advanced API limiting
- Community: Muslim Creator of the Week, Discord news source
- Content: Region-based curation, configurable pages (What's New toggle, hadith management)
- Delivery: RSS feed, Telegram/WhatsApp delivery, subscriber frequency selection
- Admin: Data-visibility controls for limited roles
- Analytics: Open/click tracking, per-subscriber engagement scores
- Cleanup: Remove pending (unconfirmed) subscribers automatically + manually
- Donations: "Buy me a coffee" section

---

*Built with sincerity for the ummah. No crypto, no gambling, no noise.*