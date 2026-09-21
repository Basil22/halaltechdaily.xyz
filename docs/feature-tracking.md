# Halal Tech Daily — Feature Tracking
# Last updated: September 21, 2026

## Deployment Workflow (MANDATORY — NO EXCEPTIONS)
1. Create feature branch
2. Test on EC2 port 8081 (staging) — `./staging.sh start`
3. Basil tests and explicitly approves
4. Create PR on GitHub
5. Merge to main
6. Deploy to production (port 8080) — `sudo systemctl restart newsletter`

⚠️ **NEVER push directly to main or deploy to production without Basil's explicit approval. No exceptions — not even for "small" fixes.**

## Infrastructure
- [ ] Static landing page on S3/CloudFront (site stays up when EC2 is off)
- [ ] PostgreSQL via RDS (managed DB with automated backups)
- [ ] Search functionality
- [ ] API rate limiting

## Community Features
- [ ] Muslim Creator of the Week — spotlight section
- [ ] Discord channel news source

## Content & Curation
- [ ] Region-based curation — tag sources by region, 2x weight
- [ ] RSS feed — static feed.xml, full content per item, feed discovery tag

## Configuration Page (dynamic content)
- [x] What's New banner — on/off, title, message, link URL, link text, expiry, accent color (all from the config page; defaults seeded into `site_settings`)
- [x] Support card — on/off, heading, body text, button text, URL (config page + site-wide `support_url`)
- [ ] Full email templating — make **every** email string editable from the config page: masthead tagline + subtitle, footer link labels + imprint, and section titles/kickers ("Top Story", "Spotlight", "Hadith of the Day", "Friday", and the category section labels). Currently these remain hardcoded in `email_design.py`.

## Delivery Channels
- [ ] RSS feed — static feed.xml, full content per item, feed discovery tag
- [ ] Telegram newsletter delivery
- [ ] WhatsApp newsletter delivery

## Analytics
- [ ] Email open/click tracking — click-through rate per source, topic, and article; weekly + monthly admin report
- [ ] Per-subscriber engagement score — identify most/least engaged readers over time

## Feedback
- [ ] Attach feedback to the reporting subscriber's token when submitted from a personalized email link (currently optional free-text email field only)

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
- [x] Configuration page — enable/disable elements dynamically: toggle What's New banner on/off, set banner message/expiry; plus section for adding/deleting hadiths (daily/inspirational quotes for newsletter content) — extended Sept 21 with editable banner title/link/link text/color and a Support card section; all values seeded into `site_settings`
- [ ] What's New section on website (needs discussion — required?)
- [ ] Personalization — subscriber selects sources + per-source article count; needs discussion on combo-load and upper limits
- [ ] RSS feed delivery option — subscribers choose email or RSS; 1 combined RSS article or multiple articles (subject to discussion)
- [ ] Subscriber frequency selection — dropdown: daily, every 2 days, weekly, monthly (frequency open to discussion)
- [ ] Data visibility control — admin data button/filter; lesser roles cannot see subscriber data
- [ ] Token rotation — stateless HMAC (secret + period window), self-rotating, grace period, no DB writes needed
- [ ] Cleanup md files — separate repo for docs, keep newsletter repo only for code
- [ ] Cleanup of pending subscribers — remove subscribers who registered but didn't complete double opt-in verification (unverified subs clutter DB, no delivery value)
- [x] Secure self-hosted support system (UPI QR reveal + PayPal/Ko-fi links)
- [ ] "What is Halal?" explanation page (transparency/ethical curation)
