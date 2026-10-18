# Halal Tech Daily — Feature Tracking

## Infrastructure
- [ ] PostgreSQL via RDS (managed DB with automated backups)
- [ ] Search functionality
- [ ] API rate limiting

## Community Features
- [ ] Muslim Creator of the Week — spotlight section

## Content & Curation
- [ ] Region-based curation — tag sources by region, 2x weight

## Configuration Page (dynamic content)
- [ ] Full email templating — make **every** email string editable from the config page: masthead tagline + subtitle, footer link labels + imprint, and section titles/kickers ("Top Story", "Spotlight", "Hadith of the Day", "Friday", and the category section labels). Currently these remain hardcoded in `email_design.py`.

## Sources & Sample Sends (Oct 18)
- [x] Source health check — `/sources check` Telegram command probes every active source (6 parallel, classified: blocked/throttled/HTML/no-fresh/filtered/parse/network/unsafe) and replies with a grouped report + fix hints. Built on `pipeline.probe_source`, the same fetch engine the daily pipeline uses. (Admin-page variant still optional.) `fetch_rss` also logs per-source 0-result reasons for `/logs`/`/search`.
- [ ] Validate feed URL on admin add — reject non-feed URLs (reuse the /api/custom-source/check validation)
- [ ] Per-source freshness — consider relaxing the 24-hour window for low-volume blogs (Stratechery, martinfowler, Meta AI show 0)

## Analytics
- [ ] Email open/click tracking — click-through rate per source, topic, and article; weekly + monthly admin report
- [ ] Per-subscriber engagement score — identify most/least engaged readers over time

## Monitoring
- [x] Telegram bot /logs command — implemented inside the **existing** admin bot webhook (chat-id lock + webhook secret inherited). Commands: `/logs [N|errors]`, `/search <text>`, `/live [minutes]` + `/stop`, `/status`. Reads `journalctl -u newsletter` in-process — no sidecar service, no extra EC2 process/disk. Known tradeoff (accepted): while the service is fully down the webhook can't answer; journald keeps the crash logs and systemd auto-restart delivers the queued `/logs` update with the traceback after restart. Setup: `docs/telegram-log-bot.md` (one-time: grant `systemd-journal` group to the service user).

## Newly Added Features (Sept 15)
- [ ] Personalization — subscriber selects sources + per-source article count; needs discussion on combo-load and upper limits
- [ ] RSS feed delivery option — subscribers choose email or RSS; 1 combined RSS article or multiple articles (subject to discussion)
- [ ] Subscriber frequency selection — dropdown: daily, every 2 days, weekly, monthly (frequency open to discussion)
- [ ] Data visibility control — admin data button/filter; lesser roles cannot see subscriber data
- [ ] Token rotation — stateless HMAC (secret + period window), self-rotating, grace period, no DB writes needed
- [ ] Cleanup md files — separate repo for docs, keep newsletter repo only for code
- [ ] Full preferences page form builder in config page which allows admins to create custom cards, add info and customize completely. 
- [ ] Fix contents. Check how to get coding language contents and all those stuff also.
- [ ] Keep a track of who unsubbed so later we can send a mail saying things like 'we miss you' etc
- [ ] need filters in admin page. Filter by region, signed up before, monthly signups etc.
- [ ] Resend confirmation button for users who subbed but did not confirm. Button can be added in configuration page or admin dashboard page. Check if we need it as per user resend button or resend for all.
- [ ] Reset preferences notification.
- [ ] User Notification card in config page. Check if it can be user specific option or all option.
- [ ] Section to add custom news articles?