# Halal Tech Daily — Feature Tracking
# Last updated: June 6, 2026

## Deployment Workflow
1. Create feature branch
2. Test on EC2 port 8081 (staging) — `./staging.sh start`
3. Basil approves
4. Create PR on GitHub
5. Merge to main
6. Deploy to production (port 8080) — `sudo systemctl restart newsletter`

## Infrastructure
- [x] Landing page + signup + double opt-in
- [x] Flask + Gunicorn + Nginx + SSL
- [x] Resend email delivery
- [x] Content pipeline (5+ sources) + halal filter
- [x] Telegram Admin Bot (@halal_tech_admin_bot)
- [x] EC2 24/7 — AWS scheduler deleted
- [x] Staging workflow (port 8081)
- [ ] "What's New" section in email

## Community Features
- [x] Subscriber preferences (topic + source toggles)
- [x] Community flagging system
- [x] Archive page for past editions
- [ ] Muslim Creator of the Week — spotlight section
- [ ] Discord channel news source

## Content & Curation
- [ ] Region-based curation — 5-6 regions, tag sources, 2x weight
- [ ] Regional send times — 8:30 AM per subscriber's timezone

## Delivery Channels
- [x] Email (Resend)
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

## Security
- [ ] Weekly API key rotation — cron reminder to rotate keys every 7 days
- [ ] Switch to direct provider (Anthropic/OpenAI) when monetizing — bypass OpenRouter for data privacy

## Regions for Curation
- Global, India, US, UK, Middle East, SE Asia

## Notes
- All features must have .md documentation in /docs
- Every feature tested on staging before production
- One-time email to existing users when regional send times launch
- No paid services until newsletter generates income
