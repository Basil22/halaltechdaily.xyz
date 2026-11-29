# Halal Tech Daily — Feature Tracking

## Infrastructure
- [ ] PostgreSQL via RDS (managed DB with automated backups)

## Content & Curation
- [ ] Region-based curation — tag sources by region, 2x weight

## Configuration Page (dynamic content)
- [ ] Full email templating — make **every** email string editable from the config page: masthead tagline + subtitle, footer link labels + imprint, and section titles/kickers ("Top Story", "Spotlight", "Hadith of the Day", "Friday", and the category section labels). Currently these remain hardcoded in `email_design.py`.

## Sources & Sample Sends (Oct 18)
- [ ] Validate feed URL on admin add — planned as fetch-and-test via `pipeline.probe_source` (pull from the URL, classify, show the result to the admin — inform, don't auto-reject)
- [ ] Per-source freshness — fetch engine already supports it (`_fetch_feed(..., max_age_hours=)`); needs a per-source `max_age_hours` column + admin field, with values chosen from real `/sources check` data

## Analytics
- [ ] Email open/click tracking — click-through rate per source, topic, and article; weekly + monthly admin report
- [ ] Per-subscriber engagement score — identify most/least engaged readers over time

## Newly Added Features (Sept 15)
- [ ] Token rotation — bulk DB rotation tool exists (`tools/rotate_subscriber_tokens.py`, with DB backup + leaked-token check); the stateless HMAC self-rotating variant is not implemented.
- [ ] Cleanup md files — separate repo for docs, keep newsletter repo only for code
- [ ] Full preferences page form builder in config page which allows admins to create custom cards, add info and customize completely. (Groundwork: `prefs_layout.py` is data-driven — admins can already reorder/hide/rename cards.)
- [ ] Fix contents. Check how to get coding language contents and all those stuff also.
- [ ] Section to add custom news articles?