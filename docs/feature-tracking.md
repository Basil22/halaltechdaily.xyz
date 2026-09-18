# Halal Tech Daily — Feature Tracking
# Last updated: September 18, 2026

## Deployment Workflow (MANDATORY — NO EXCEPTIONS)
1. Create feature branch
2. Test on EC2 port 8081 (staging) — `./staging.sh start`
3. Basil tests and explicitly approves
4. Create PR on GitHub
5. Merge to main
6. Deploy to production (port 8080) — `sudo systemctl restart newsletter`

⚠️ **NEVER push directly to main or deploy to production without Basil's explicit approval. No exceptions — not even for "small" fixes.**

## Infrastructure
- [x] Landing page + signup + double opt-in
- [x] Flask + Gunicorn + Nginx + SSL
- [x] Resend email delivery
- [x] Content pipeline (5+ sources) + halal filter
- [x] Telegram Admin Bot (@halal_tech_admin_bot)
- [x] Telegram Admin "Get Send Report" button — date picker, per-region breakdown
- [x] EC2 24/7 — AWS scheduler deleted
- [x] Staging workflow (port 8081)
- [x] "What's New" section in email
- [ ] Static landing page on S3/CloudFront (site stays up when EC2 is off)
- [ ] PostgreSQL via RDS (managed DB with automated backups)
- [ ] Search functionality
- [ ] API rate limiting

## Community Features
- [x] Subscriber preferences (topic + source toggles)
- [x] Community flagging system
- [x] Archive page for past editions
- [ ] Muslim Creator of the Week — spotlight section
- [ ] Discord channel news source

## Bugs
- [x] Muslim Tech Wire RSS feed is dead — replaced with 5 active Muslim/MENA news sources (Islamic Voice, The Islamic Information, Islam Awareness, Muslim Matters, Islamic College). Muslim Tech Wire disabled in DB.
- [x] Community approved sources not fetched by pipeline — pipeline now uses dynamic `newsletter_sources` table. All 20 sources (9 default + 11 community) fetched automatically.
- [x] Archive page shows per-user article personalization — fixed June 13
- [x] Yesterday's news in today's mail — RSS feeds now filter to last 24h only (fixed June 14)
- [x] What's New "Manage preferences" broken — duplicated token in URL `?token=xxx?token=xxx` (fixed June 14)
- [x] What's New box appearing in next day's mail — expires_at timestamp corrected (fixed June 14)

## Sources
- [x] Dynamic sources from DB — `newsletter_sources` table with `is_community`, `status`, `fetch_limit` columns
- [x] Replaced hardcoded sources list in pipeline.py with `get_all_active_sources()`
- [x] Sources cleanup — disabled dead Muslim Tech Wire + Y Combinator, fixed 6 community source URLs, removed test entries
- [x] Added 5 Muslim/MENA news sources with 2-week fetch window (limit 10-15)
- [x] Matrimonial filter — `FILTERED_TITLE_KEYWORDS` added to haram_keywords.py (wanted groom/bride, matrimonial, matchmaking, etc.)
- [x] What's New expiration — only shows in today's mail, expires end of day IST

## Content & Curation
- [x] Region-based send times — 8:30 AM per subscriber's region
- [x] RSS date filtering — only articles from last 24h included in newsletter
- [ ] Region-based curation — tag sources by region, 2x weight
- [ ] RSS feed — static feed.xml, full content per item, feed discovery tag

## Delivery Channels
- [x] Email (Resend)
- [ ] RSS feed — static feed.xml, full content per item, feed discovery tag
- [ ] Telegram newsletter delivery
- [ ] WhatsApp newsletter delivery

## Admin & Roles
- [x] Admin page (HTTP Basic Auth)
- [x] Telegram inline Approve/Reject buttons
- [x] Admin roles system:
  - Admin (full access + user management)
  - Moderator (sources, flags, community approvals — no PII)
  - Viewer (dashboard stats only)
  - `/admin/users` page for managing admin accounts
  - bcrypt password hashing, role-based access control

## Analytics
- [ ] Email open/click tracking — click-through rate per source, topic, and article; weekly + monthly admin report
- [ ] Per-subscriber engagement score — identify most/least engaged readers over time

## Feedback
- [x] User feedback page (`/feedback`) — category + optional email + message
- [x] Rate-limited submit endpoint (`/api/feedback`, 10/IP/hour)
- [x] Admin feedback review queue (`/admin/feedback`, moderator+) + status actions
- [x] "User Feedbacks" quick link on admin dashboard
- [x] Telegram `/feedbacks` command — lists new by default, `/feedbacks all` for everything
- [x] "Report Issue" link in newsletter footer + landing page footer
- [x] Preview footer — all 5 footer items (Preferences, Flag Content, Report Issue, Unsubscribe, Visit Site) render read-only in preview mode; article links stay clickable
- [ ] Attach feedback to the reporting subscriber's token when submitted from a personalized email link (currently optional free-text email field only)

## Dark Mode
- [x] Dark theme on every site page (landing, sample/preview, archive, archive detail, preferences, unsubscribe, unsubscribed, success, feedback, all admin pages) — token-driven via `:root` custom properties; `html { color-scheme: light dark }` present
- [x] Follows device theme (`prefers-color-scheme`) on first visit — no flash (FOUC-blocking inline snippet reads `localStorage['htd-theme']` before the stylesheet loads)
- [x] Manual light/dark toggle — fixed sun/moon button (`class="theme-toggle"`, top-right, `aria-pressed` + dynamic `aria-label`) on every page
- [x] Persistence — choice stored in `localStorage` key `htd-theme` (`light` | `dark`); explicit choice always wins over the OS via cascade order `:root` → `@media dark` → `:root[data-theme="dark"]` → `:root[data-theme="light"]`
- [x] Shared `static/theme.js` (defer) drives toggle + `matchMedia` listener; icon state handled in CSS so there is no flash on load
- [x] All hardcoded hex colors migrated to design tokens, including new dark-friendly tokens (`--accent-bg`, `--accent-line`, `--gold-bg`, `--blue-line`, `--rust-line`, `--neutral-bg`, `--btn-text`, `--overlay`, `--select-arrow`)
- [x] app.py-injected inline badge/status colors (admin feedback/users tables) rethemed via CSS attribute-selector overrides (`!important`), no backend changes
- [x] Email preview card (`#newsletter-content`) rethemed via CSS attribute-selector overrides: stays light in light theme, follows the site toggle/OS in dark (inline palette remapped to dark tokens; container + stacked-half borders use `var(--surface)`/`var(--line)`); email templates untouched
- [x] Contrast verified against WCAG AA for text (ink/bg ≈ 15.6:1, muted/surface ≈ 5.1:1, accent/bg ≈ 7.5:1); button text uses dark-on-bright `--btn-text` in dark mode to preserve legibility on `#3fb98b`
- [x] Stylesheet cache-buster bumped `?v=25` → `?v=27` in all templates

## Security
- [ ] Weekly API key rotation — cron reminder to rotate keys every 7 days
- [ ] Switch to direct provider (Anthropic/OpenAI) when monetizing

## Regions for Send Times
- South Asia (Asia/Kolkata)
- Middle East (Asia/Dubai)
- UK & Ireland (Europe/London)
- Europe (Europe/Berlin)
- Africa (Africa/Lagos)
- North America (America/New_York)
- Latin America (America/Sao_Paulo)
- East Asia (Asia/Tokyo)
- Southeast Asia (Asia/Singapore)
- Oceania (Australia/Sydney)

## Notes
- All features must have .md documentation in /docs
- Every feature tested on staging before production
- No paid services until newsletter generates income

## Newly Added Features (Sept 15)
- [ ] Archive page — show only from 1st of month to latest (not full archive)
- [ ] Configuration page — enable/disable elements dynamically: toggle What's New banner on/off, set banner message/expiry; plus section for adding/deleting hadiths (daily/inspirational quotes for newsletter content)
- [ ] What's New section on website (needs discussion — required?)
- [ ] Personalization — subscriber selects sources + per-source article count; needs discussion on combo-load and upper limits
- [ ] RSS feed delivery option — subscribers choose email or RSS; 1 combined RSS article or multiple articles (subject to discussion)
- [ ] Subscriber frequency selection — dropdown: daily, every 2 days, weekly, monthly (frequency open to discussion)
- [ ] Data visibility control — admin data button/filter; lesser roles cannot see subscriber data
- [ ] Token rotation — stateless HMAC (secret + period window), self-rotating, grace period, no DB writes needed
- [ ] Modify the read me file — update README.md to reflect current architecture (sources, pipeline, RBAC)
- [ ] Cleanup md files — separate repo for docs, keep newsletter repo only for code
- [ ] Cleanup of pending subscribers — remove subscribers who registered but didn't complete double opt-in verification (unverified subs clutter DB, no delivery value)
- [ ] "Buy me a coffee" donation section — optional subscriber donation for those who value the newsletter; simple link/button, no paywall gating
