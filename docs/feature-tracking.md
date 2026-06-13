# Halal Tech Daily — Feature Tracking
# Last updated: June 12, 2026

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
- [ ] Muslim Tech Wire RSS feed is dead (no new articles since May 2024) — replace with active Muslim tech sources (e.g. IlmFeed, The Muslim Vibe, Middle East Eye)
- [ ] Community approved sources not fetched by pipeline — pipeline only uses hardcoded 10 sources, ignores `custom_sources` DB table. Subscribers who added sources never see articles from them.
- [ ] Archive page shows per-user article personalization — archipelago detail pages show articles filtered by the first subscriber's prefs, not the general archive version

## Content & Curation
- [x] Region-based send times — 8:30 AM per subscriber's region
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
- [ ] Admin roles system:
  - Master Admin (full access)
  - Content Moderator (Telegram approve/reject, no PII)
  - Community Manager (sources + subscriber count, no emails)
  - Editor (content sections)

## Analytics
- [ ] Email open/click tracking — click-through rate per source, topic, and article; weekly + monthly admin report
- [ ] Per-subscriber engagement score — identify most/least engaged readers over time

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
- Cron runs every 30 min, sends to regions in their 8:30 AM window
- One template per day, sent to all regions at their local time
- No paid services until newsletter generates income
