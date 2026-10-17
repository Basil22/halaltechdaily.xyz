# Halal Tech Daily — Feature Tracking

## Deployment Workflow (MANDATORY — NO EXCEPTIONS)
1. Create feature branch
2. Create PR on GitHub
3. Merge to main
4. Deploy to production (port 8080) — `sudo systemctl restart newsletter`

⚠️ **NEVER push directly to main or deploy to production without Basil's explicit approval. No exceptions — not even for "small" fixes.**

## Infrastructure
- [ ] PostgreSQL via RDS (managed DB with automated backups)
- [ ] Search functionality
- [ ] API rate limiting

## Community Features
- [ ] Muslim Creator of the Week — spotlight section

## Content & Curation
- [ ] Region-based curation — tag sources by region, 2x weight
- [ ] RSS feed — static feed.xml, full content per item, feed discovery tag

## Configuration Page (dynamic content)
- [ ] Full email templating — make **every** email string editable from the config page: masthead tagline + subtitle, footer link labels + imprint, and section titles/kickers ("Top Story", "Spotlight", "Hadith of the Day", "Friday", and the category section labels). Currently these remain hardcoded in `email_design.py`.

## Analytics
- [ ] Email open/click tracking — click-through rate per source, topic, and article; weekly + monthly admin report
- [ ] Per-subscriber engagement score — identify most/least engaged readers over time

## Security
- [ ] Switch to direct provider (Anthropic/OpenAI) when monetizing

## Monitoring
- [ ] Telegram bot /logs command — dedicated sidecar Telegram bot service (separate systemd unit, independent of the newsletter app) that reads the app's logs and sends the latest N lines to the admin chat on `/logs`. Must survive a full newsletter-app crash, so it runs as its own process — NOT as a route inside the newsletter app. Approach confirmed: Telegram-only (no web dashboard /logs page, since the dashboard is unavailable when the system is down).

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
- No paid services until newsletter generates income

## Newly Added Features (Sept 15)
- [ ] Archive page — Enable search functionality using dates or figure out another way
- [ ] Personalization — subscriber selects sources + per-source article count; needs discussion on combo-load and upper limits
- [ ] RSS feed delivery option — subscribers choose email or RSS; 1 combined RSS article or multiple articles (subject to discussion)
- [ ] Subscriber frequency selection — dropdown: daily, every 2 days, weekly, monthly (frequency open to discussion)
- [ ] Data visibility control — admin data button/filter; lesser roles cannot see subscriber data
- [ ] Token rotation — stateless HMAC (secret + period window), self-rotating, grace period, no DB writes needed
- [ ] Cleanup md files — separate repo for docs, keep newsletter repo only for code
- [ ] "What is Halal?" explanation page (transparency/ethical curation)
- [ ] Full preferences page form builder in config page which allows admins to create custom cards, add info and customize completely. 
- [ ] Fix contents. Check how to get coding language contents and all those stuff also.
- [ ] Keep a track of who unsubbed so later we can send a mail saying things like 'we miss you' etc
- [ ] need filters in admin page. Filter by region, signed up before, monthly signups etc.
- [ ] Resend confirmation button for users who subbed but did not confirm. Button can be added in configuration page or admin dashboard page. Check if we need it as per user resend button or resend for all.
- [ ] Reset preferences notification.
- [ ] User Notification card in config page. Check if it can be user specific option or all option.
- [ ] Section to add custom news articles?

## SEO Strategy
- [x] **Technical SEO Foundation**:
    - [ ] Implement `NewsArticle` schema markup on archive/edition templates.
    - [x] Ensure canonical tags for all newsletter pages.
    - [x] Generate and submit XML sitemap to Google Search Console.
- [x] **Content Optimization**:
    - [x] Dynamic `<title>` tags for each edition (e.g., "Halal Tech Daily — Issue #X: [Theme]").
    - [x] Meta description implementation for archive/edition pages.
    - [ ] Create evergreen "Hub" pages for recurring themes to improve long-tail search ranking.
- [ ] **Authority & Engagement**:
    - [ ] Add OpenGraph/Twitter card tags for better social sharing.
    - [ ] Implement backlink-friendly sharing snippets in every newsletter edition.