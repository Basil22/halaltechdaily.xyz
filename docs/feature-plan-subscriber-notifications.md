# Feature Plan — Subscriber Lifecycle & Notifications

**Status:** IMPLEMENTED (see note below) — originally planning-only.
**Date:** October 11, 2026
**Owner:** Basil
**Scope:** The 5 items added to `docs/feature-tracking.md` on Oct 11, 2026.

> **Implementation update (Oct 11, 2026):** Features 1–5 are implemented on the
> `release-2.5.0` branch. Two design changes were made during review:
> 1. The **one-off announcement sender / "Send now" trigger was dropped** at the
>    owner's request. The "User Notifications" card is now **configuration-only**
>    (toggle + title/message/link/expiry/color + Save + audience count). Test
>    sending is handled by the existing **Send Sample** card, which now includes
>    the reminder banner. The `POST /api/admin/notify/send`,
>    `GET /api/admin/notify/status` endpoints, `send_notifications.py`, and
>    `emails.build_notification_email()` were removed.
> 2. The reminder also rides along on the **preview** and **sample** emails
>    (`gen_preview.py`, `send_sample.py`) so admins can see it before real sends.
>
> The description below (announcements, send-now trigger, `announcement` log kind)
> is retained as the original design record; treat the above as authoritative.

---

## 1. Scope & resolved decisions

| # | Backlog item | Resolved shape |
|---|--------------|----------------|
| 1 | Keep track of who unsubbed (for "we miss you" later) | **Snapshot table** on unsubscribe; keep hard-delete for active-list safety |
| 2 | Admin page filters | **Region dropdown, signup date range, frequency, monthly signups summary** (no status pill — confirmed/pending are already separate tables). Plus a **Preferences (Default/Custom)** column + filter, added for Features 4/5 |
| 3 | Resend confirmation button | **Both**: per-row button in the dashboard + "resend to all pending" in the config page |
| 4 | "Reset preferences notification" | **Reframed** — NOT a reset. A reminder for subscribers still on **default preferences**, shown at the top of the email (banner-style, with expiry) while an admin keeps it active |
| 5 | User Notification card in config page | The admin UI that configures the #4 reminder (plus one-off announcements). Audience is **hard-limited to default-prefs users** for the reminder; announcements go to **all** or a **specific user**. Includes a **Default/Custom column** + filter in the dashboard and a **Send now** trigger |

Features **4 and 5 are merged** into one "User Notifications" system (below).

### Explicitly dropped / corrected
- There is **no "reset preferences"** action in this plan. The original wording was clarified by Basil to mean the default-preferences reminder.

---

## 2. Shared foundation (used by #3, #4/#5, and future "we miss you")

These small pieces are built once and reused:

1. **`send_confirmation_email(email, token)`** — extracts the confirmation email
   currently duplicated inline at `app.py:308-310` and `app.py:315-317`.
   Used by `/api/subscribe` (new + existing) and the new admin resend route.
2. **`notifications` log table** — audit + abuse protection so we never re-send
   the same thing twice by accident:
   ```sql
   CREATE TABLE IF NOT EXISTS notifications (
       id INTEGER PRIMARY KEY AUTOINCREMENT,
       subscriber_id INTEGER,          -- nullable (survives subscriber deletion)
       email TEXT NOT NULL,
       kind TEXT NOT NULL,             -- confirmation | prefs_reminder | announcement | miss_you
       subject TEXT,
       status TEXT DEFAULT 'queued',   -- queued | sent | failed | skipped
       error_message TEXT,
       created_at INTEGER NOT NULL,
       sent_at INTEGER
   );
   ```
   Helpers: `log_notification(...)`, `mark_notification_sent(id)`,
   `mark_notification_failed(id, error)`, `was_recently_sent(email, kind, seconds)`.
3. **`emails.py`** (new, small) — builders for the new transactional emails
   (prefs reminder, announcement), styled with the existing `email_design`
   tokens so they match the brand. Keeps `app.py`/`pipeline.py` from growing.

> Migration style stays as-is: new tables inside `init_db()`; new columns via
> `try: conn.execute("ALTER TABLE ... ADD COLUMN") / except: pass`
> (see the existing `frequency` migration at `db.py:53-58`).

---

## 3. Feature 1 — Track who unsubscribed

### Current behaviour
- `/api/unsubscribe` (`app.py:350-356`) → `delete_subscriber_by_token`
  (`db.py:394-409`) → hard `DELETE`.
- All child rows (`subscriber_preferences`, `custom_sources`,
  `newsletter_sends`) cascade-delete (`db.py:66, 82, 965`). **Nothing survives.**
- `/unsubscribe` GET (`app.py:342-347`) only renders a confirm page.

### Proposed design
**Snapshot-then-delete.** Because every `confirmed = 1` query stays correct with a
hard delete, this is the lowest-risk option — we can never accidentally email an
ex-subscriber.

New table (no foreign key → no cascade):
```sql
CREATE TABLE IF NOT EXISTS unsubscribed_subscribers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    name TEXT,
    region TEXT,
    frequency TEXT,
    created_at INTEGER,            -- original signup
    confirmed_at INTEGER,
    unsubscribed_at INTEGER NOT NULL,
    reason TEXT,                   -- optional, from the unsubscribe form
    emails_received INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_unsub_email ON unsubscribed_subscribers(email);
```

New `db.py` helpers:
- `archive_unsubscribed_subscriber(row, reason=None, emails_received=0)`
- `get_unsubscribed_subscribers(limit=None)`
- `get_unsubscribed_count()`
- `is_email_unsubscribed(email)`
- `delete_unsubscribed_subscriber(id)` (GDPR-style cleanup)

### Changes
- `app.py:350-356` (`api_unsubscribe`): resolve the **full** row by token first
  (new `get_confirmed_subscriber_by_token_full(token)`), insert the snapshot,
  then delete exactly as today. Return the same generic message.
- `templates/unsubscribe.html`: add an optional "reason" select (privacy: keep it
  optional and store as-is).
- Archiving must be atomic-ish: snapshot + delete in **one transaction** so a
  crash can't lose the record.

### "We miss you" (phase 2, out of scope for the first PR)
- `get_reengagement_candidates()` = unsubscribed rows whose email is **not**
  currently in `subscribers` (in case they re-subscribed).
- Sending reuses the notifications foundation; link to the landing page with the
  email prefilled (`/?email=`), or a future signed resubscribe token.
- Guardrails: exclude hard-bounce addresses, cap to one "we miss you" per address,
  and honour any future "do not contact" flag.
- **Its own opt-out (required):** a re-engagement email must carry a one-click
  "stop these reminders" link (separate from the normal newsletter unsubscribe),
  backed by a `do_not_contact` flag on the snapshot / subscriber so the person can
  stop the "we miss you" mail specifically. Deferred to the phase that builds the
  sending, but the data model should allow for it.

### Edge cases
- Re-subscribe after unsubscribe creates a **new** `subscribers` row/token; the
  old snapshot remains and is excluded from re-engagement while the new row exists.
- Duplicate snapshots for the same email across multiple unsubscribes are expected
  and fine (each is a separate event).

---

## 4. Feature 2 — Admin dashboard filters

### Current behaviour
- `/admin` (`app.py:406-467`) loads **all** rows via `get_all_subscribers()`
  (`db.py:342-348`), no filters, no pagination, and builds row HTML as f-strings
  (per-subscriber `id` is **not** emitted).
- Region breakdown via `get_subscriber_region_counts()` (`db.py:332-339`).
- Last 12 months of signups is not computed anywhere.

### Proposed design
**New `db.py` helpers**
```python
def get_subscribers_filtered(region=None, date_from=None, date_to=None,
                             frequency=None, preferences=None, q=None,
                             limit=None, offset=None)
def get_signup_counts_by_month(months=12)   # -> [{"month": "2026-08", "count": N}, ...]
def get_filtered_subscriber_counts(region=None, date_from=None, date_to=None,
                                   frequency=None, preferences=None, q=None)
```
Monthly grouping SQL: `strftime('%Y-%m', datetime(created_at,'unixepoch'))`.

**Route** (`app.py:406`)
- Parse `request.args`: `region`, `from`, `to`, `frequency`, `preferences`, `q`.
- Validate region against `REGIONS` (`db.py:866`); validate frequency against
  `FREQUENCIES` (`db.py:925`); parse `YYYY-MM-DD` → inclusive epoch bounds.
- Pass filter state + option lists (`REGIONS`, `FREQUENCIES`) + monthly summary to
  the template.

**Template** (`templates/admin.html`)
- A `GET` filter bar (this is a **new pattern** here — existing filters use pill
  `<a>` links, e.g. `admin_flags.html:36-41`): region `<select>`, from/to `<input
  type="date">`, frequency `<select>`, text search, plus quick presets
  (**Last 7 days / Last 30 days / This month / This year / All**).
- **Monthly signups** summary block above the tables (reuse `.stat-box` / `.stats`).
- **Refactor** the pre-rendered row strings into structured rows passed to Jinja
  and looped. This is required anyway for the Feature 3 action buttons, and fixes
  the current unescaped `region` interpolation (`app.py:451/454`) and needs
  `urlencode` for filter values.
- **New "Preferences" column** (`Custom` / `Default`, from
  `subscribers.preferences_updated_at`) with a matching `Preferences` filter —
  this is the "who is on default vs custom" list from the backlog (see §6.1).

### Notes
- Keep the top stat cards as overall totals; show filtered counts next to them
  (e.g. "Confirmed (filtered: N)").
- With the list currently unbounded, add an optional LIMIT (default e.g. 500) with
  a "showing first N" note — a cheap safeguard until pagination exists.
- `toggleEmails()` (`admin.html:71-83`) operates on `.email-cell` textContent — the
  refactor must keep that intact.

### Test plan (staging :8081)
- Each filter alone and in combination; presets; empty results; invalid
  region/date ignored gracefully; monthly counts correct at month boundaries.

---

## 5. Feature 3 — Resend confirmation

### Current behaviour
- Resend logic already exists inline in `/api/subscribe` (`app.py:306-311`) using
  the **existing** token (no regeneration → safe/idempotent).
- Pending table (`app.py:452-454`, `admin.html:85-96`) has **no action buttons** and
  doesn't emit the subscriber `id`.

### Proposed design
- Extract `send_confirmation_email(email, token)` (shared foundation).
- **New route** `POST /api/admin/subscribers/resend-confirmation`
  - `@require_role("moderator")` + `@require_same_origin`, JSON body.
  - **Single:** `{"subscriber_id": N}` → load row, require `confirmed = 0`, send.
  - **All:** `{"all": true}` → **do not block the request**. Spawn a throttled
    background script (`resend_pending.py`) modelled on the `send_sample.py`
    pattern (`app.py:1384-1385`), using Resend's **batch** endpoint (≤100/call),
    writing progress to a `site_settings` key (same pattern as
    `preview_generation`, `app.py:1390-1431`). Poll it like the preview status.
  - **Rate limit** per subscriber via `rate_limits` (e.g. at most 1 resend / 10 min)
    so the button can't be used to spam. Log to `notifications` (`kind=confirmation`).
- **UI**
  - `admin.html` pending table → **Actions** column with a per-row **Resend** button
    (role-gated to non-viewer; emit `data-subscriber-id`).
  - `admin_config.html` **Subscriber Maintenance** card → **"Resend to all pending
    (N)"** button with a confirm dialog + progress readout.

### Guardrails
- Only ever target `confirmed = 0`.
- Bounce/complaint handling is out of scope (Resend webhooks not wired today).
- "All" capped per run and resumable; never double-send within the rate window.

---

## 6. Features 4 + 5 — User Notifications (default-preferences reminder + config card)

### Goal (as clarified)
- **See** who is on default preferences: a **Default / Custom column in the
  dashboard** (and a matching filter, folded into Feature 2).
- **Configure** a reminder like the What's New banner — on/off, title, message,
  CTA link + text, expiry, colour — but with the audience **hard-limited to
  default-preferences subscribers**.
- **Trigger** a one-off send from the admin side (a button), rather than relying on
  it always riding along with the newsletter.
- Also support one-off **announcements** to **all** or a **specific user** (same card).
- Nothing appears for anyone until an admin activates/configures it.

### 6.1 Detecting default vs custom preferences
- New column `subscribers.preferences_updated_at INTEGER` (nullable, migration).
- Set it in the `/api/preferences` POST (`app.py:886-916`) **only when at least one
  change is actually applied** (a toggle, region, or frequency).
- **Status:** `Default` when `preferences_updated_at IS NULL`, else `Custom`.
- Surfaced as:
  - a **"Preferences" column** in the dashboard tables (`Custom` / `Default`), and
  - an optional **filter**: `Preferences: all / custom / default` (extends Feature 2),
    so admins get the list the backlog asked for.
- **Backfill (decided):** existing confirmed rows migrate to `NULL` → shown as
  `Default`. Legacy rows are left as-is (no backfill); safe because the reminder is
  off until an admin enables it.

### 6.2 Delivery model — two modes, one card
1. **Persistent reminder (banner-style).** While `user_notify_active = 1` and not
   past `user_notify_expiry`, the reminder is injected at the **top of every
   newsletter**, but **only for subscribers whose status is `Default`**. No send
   action needed — it rides along on each issue, exactly like the What's New banner,
   just with a fixed audience.
2. **Send now (trigger button).** An admin button sends a one-off reminder email
   immediately to all `Default` subscribers without waiting for the next issue.
   The same mechanism powers **announcements** (all / a single email).

Cadence therefore follows the What's New semantics: active + unexpired ⇒ present on
every issue (and/or sent once via the trigger).

### 6.3 Config keys (`site_settings`, same store as `banner_*`)
```
user_notify_active       "0" | "1"
user_notify_title        ""
user_notify_message      ""
user_notify_link         ""     # default /preferences → personalised per subscriber
user_notify_link_text    ""
user_notify_expiry       ""     # optional YYYY-MM-DD
user_notify_color        "plum"
# announcement-only (used by the "send now" form)
user_notify_target       "default_prefs" | "all" | "single"
user_notify_email        ""     # when target = single
```

### 6.4 Admin UI & endpoints
- **New card "User Notifications"** in `admin_config.html`, mirroring Banner
  Settings (`admin_config.html:90-130`): on/off, title, message, CTA, expiry, colour.
- A live count line: **"N confirmed subscribers are on default preferences."**
- Buttons: **Save**, **Send test to me**, and **Send reminder now to N default
  subscribers** (the trigger; confirm dialog).
- **Endpoints**
  - Persistent config → add the `user_notify_*` keys to `known_keys` in
    `/api/admin/settings` (`app.py:1306-1313`); no new save route needed.
  - Send now → new `POST /api/admin/notify/send` (`@require_role("admin")` +
    `@require_same_origin`); for the "all" case, run a throttled background sender
    (reusing the Feature 3 batch mechanics) and log to `notifications`.
- **Dashboard** → add the `Preferences` column + filter (Feature 2 refactor).

### 6.5 Helpers & rendering
- `pipeline.get_user_notification(subscriber)` — mirrors `get_whats_new()`
  (`pipeline.py:66-103`): returns a dict or `None` based on active/expiry and
  audience (`Default` for the reminder; all/single for an announcement). If the CTA
  is the preferences page it is **personalised** with the subscriber's token
  (reusing the `get_whats_new(prefs_url=...)` pattern, `pipeline.py:92-95`).
- `email_design.render_user_notification(...)` — a notice band rendered as the
  **first** content row in `render_newsletter` (`email_design.py:623-679`), i.e.
  directly under the masthead and **above** the What's New banner.
- Wire-through: `build_email(..., user_notification=None)` (`pipeline.py:531-560`) →
  `render_newsletter` structure. The per-subscriber loop already computes `prefs_url`
  (`pipeline.py:855`), so the reminder is computed next to the Whats New block
  (`pipeline.py:857-861`).

### 6.6 Decisions (locked)
- **In scope v1:** persistent reminder **+** one-off announcements **+** send-now trigger.
- **Placement:** directly under the masthead, above the What's New banner.
- **Dismissal:** none — no "stop reminding me" link. The reminder lasts until the
  subscriber saves preferences or the configured expiry passes.
- **Backfill:** legacy rows left as `Default` (§6.1).
- **Region targeting:** not in v1 (all / single / default only).

---

## 7. Data model summary (all migrations)

| Object | Type | Feature |
|--------|------|---------|
| `unsubscribed_subscribers` | new table (+ index) | 1 |
| `notifications` | new table | shared |
| `subscribers.preferences_updated_at` | new column (ALTER) | 4/5 |
| `site_settings` user_notify_* keys | new rows, seeded defaults | 4/5 |

No destructive migrations. No changes to the existing `confirmed = 1` semantics.

---

## 8. Cross-cutting concerns

- **Security:** every new admin route uses `@require_role(...)` +
  `@require_same_origin`. Consider adding the same-origin guard to the existing
  `/api/preferences` POST (currently missing). Never expose full subscriber emails
  to `viewer` role (keep the masking pattern, `app.py:426-433`).
- **Abuse/rate:** resend and announce routes are throttled and logged; "send all"
  always runs in a background process, never inline.
- **Scaling:** the dashboard currently renders every row; add a default LIMIT until
  pagination exists.
- **Docs:** per-feature `/docs/*.md` is **dropped** per Basil's decision. This single
  planning document is the reference; implementation notes go in commit/PR messages.
- **Uncommitted edit:** the user-authored change to `docs/feature-tracking.md` is
  **kept as-is** (Basil's decision) and is not committed by this planning work.
- **Staging:** all testing on EC2 port 8081 per `docs/staging-workflow.md`.

---

## 9. Suggested sequencing

1. **Phase 1 — foundation + Feature 1:** `send_confirmation_email`, `notifications`
   table, unsubscribe snapshot. Low risk, independent.
2. **Phase 2 — Feature 2:** dashboard filters + structured-row refactor (prerequisite
   for Feature 3's buttons).
3. **Phase 3 — Feature 3:** resend per-row + resend-all.
4. **Phase 4 — Features 4/5:** default-prefs detection + reminder + config card +
   one-off announcements.
5. **Phase 5 (future) — "we miss you":** re-engagement over the snapshot table.

Each phase = one branch/PR, staged on 8081, approved, then merged.

---

## 10. Decisions locked

All planning questions are resolved:

1. **Unsubscribe tracking:** snapshot table, hard-delete preserved (§3).
2. **Admin filters:** region, signup date range, frequency, monthly signups, plus a
   Preferences (Default/Custom) column + filter (§4).
3. **Resend confirmation:** per-row button **and** resend-all (§5).
4. **Prefs reminder:** banner-style, audience hard-limited to `Default` subscribers,
   plus a send-now trigger and announcements. Legacy rows left as `Default`; no
   opt-out (expiry-driven); placed above What's New (§6).
5. **Docs:** per-feature docs dropped; this document is the single reference.
6. **`feature-tracking.md` edit:** kept as-is.
7. **"We miss you":** deferred — snapshot table now (Phase 1), sending later (Phase 5).

**Next step:** on Basil's go-ahead, start **Phase 1** (shared foundation + Feature 1)
on a feature branch, tested on staging port 8081.
