# Phase 15 — Telegram Admin Notifications

## Overview

A Telegram bot-based notification system that alerts the admin (Basil) when there are pending community sources or flagged items requiring review. Admins can approve or reject items directly from Telegram via inline keyboard buttons — no need to log into the admin web page.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  Flask App (port 8080, Nginx proxy → halaltechdaily.xyz)   │
│                                                             │
│  ┌─────────────────┐    ┌──────────────────────────────┐   │
│  │   SQLite DB     │    │  Telegram API (webhook)      │   │
│  │                 │    │                              │   │
│  │  custom_sources │◄──►│  /api/telegram/callback     │   │
│  │  flagged_items  │    │    → Approve/Reject handler  │   │
│  └────────▲────────┘    └──────────────────────────────┘   │
│           │                              │                  │
│           │                              ▼                  │
│  ┌────────┴──────────────────────────────────────────┐     │
│  │  Cron Job (daily 9:00 AM IST)                      │     │
│  │    → admin_notifier.py                             │     │
│  │    → checks DB for pending items                   │     │
│  │    → sends separate Telegram messages per item     │     │
│  │    → each message has inline Approve/Reject btns   │     │
│  └───────────────────────────────────────────────────┘     │
└─────────────────────────────────────────────────────────────┘
```

## Files

### 1. `admin_notifier.py` — Notification Script

**Location:** `/home/ec2-user/newsletter/admin_notifier.py`

**What it does:**
- Queries `custom_sources` (status='pending') and `flagged_items` (status='pending') from SQLite
- Sends a header message: "🔔 Halal Tech Daily — Admin Review — N item(s) pending"
- Sends **separate messages** for each pending item (one per community source, one per flagged item)
- Each message includes inline Approve/Reject buttons

**Callback data format:** `<type>:<action>:<id>` (e.g., `source:approve:9`, `flag:reject:7`)
- `type`: `source` (community source) or `flag` (flagged item)
- `action`: `approve` or `reject`
- `id`: the row ID in the database

**Commands:**
```bash
python3 admin_notifier.py            # Send if pending items exist
python3 admin_notifier.py --force    # Send even if no pending items
python3 admin_notifier.py --check    # Just print counts, don't send
```

### 2. `app.py` — Flask Webhook Endpoints

**New routes added:**

| Route | Method | Purpose |
|-------|--------|---------|
| `/api/telegram/callback` | POST | Handles Telegram inline button callbacks. Parses `callback_data`, updates DB status, answers callback query, edits original message |
| `/api/telegram/test` | GET | Sends a test "connected" message to verify bot token and chat ID are configured |

**Callback flow:**
1. Telegram POSTs to `/api/telegram/callback` with the button press
2. Route parses `callback_query.data` → `(type, action, id)`
3. Calls `review_community_source(id, status)` or `review_flagged_item(id, status)`
4. Answers the callback query (removes loading spinner on the button)
5. Edits the original message to show "✓ Reviewed: Approved/Rejected"

### 3. `config.py` — Environment Variables

**New variables:**
```python
ADMIN_TELEGRAM_BOT_TOKEN = os.environ.get("ADMIN_TELEGRAM_BOT_TOKEN", "")
ADMIN_TELEGRAM_CHAT_ID = os.environ.get("ADMIN_TELEGRAM_CHAT_ID", "")
```

**Stored in `.env` on EC2** (gitignored):
```
ADMIN_TELEGRAM_BOT_TOKEN=8957999306:...
ADMIN_TELEGRAM_CHAT_ID=859896199
```

### 4. Cron Job — Daily Scheduler

```bash
# cron: 30 3 * * * (03:30 UTC = 09:00 IST / Asia/Kolkata)
# Runs: python3 /home/ec2-user/newsletter/admin_notifier.py
# Trigger: Only sends when pending items exist (unless --force)
```

## Setup Steps (for reference / future changes)

### Creating the Bot
1. Open Telegram → search **@BotFather**
2. Send `/newbot`
3. Name: "Halal Tech Daily Admin"
4. Username: `halal_tech_admin_bot` (or similar)
5. Save the token

### Getting the Chat ID
1. Open a chat with the new bot
2. Send any message
3. Call `https://api.telegram.org/bot<TOKEN>/getUpdates` → get `chat.id` from the first message
4. Store in `.env` as `ADMIN_TELEGRAM_CHAT_ID`

> **Required:** the callback fails closed if `ADMIN_TELEGRAM_CHAT_ID` is missing — no
> updates are processed until it is set.

### Setting the Webhook
```bash
curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
     -H "Content-Type: application/json" \
     -d '{"url": "https://halaltechdaily.xyz/api/telegram/callback"}'
```

Optional (recommended) — add a `secret_token` so Telegram sends an
`X-Telegram-Bot-Api-Secret-Token` header that the callback verifies:
```bash
TELEGRAM_WEBHOOK_SECRET=$(openssl rand -hex 32)
curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
     -H "Content-Type: application/json" \
     -d '{"url": "https://halaltechdaily.xyz/api/telegram/callback",
          "secret_token": "'"$TELEGRAM_WEBHOOK_SECRET"'"}'
```
Then store the same value in `.env` as `TELEGRAM_WEBHOOK_SECRET`.

### Verifying
```bash
# Check webhook status
curl "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"

# Test from EC2
curl http://127.0.0.1:8080/api/telegram/test
```

### Restarting the App
After code changes to `app.py`:
```bash
sudo systemctl restart newsletter.service
```

## Telegram Message Format

### Header Message
```
🔔 Halal Tech Daily — Admin Review

3 item(s) pending your review:
```

### Community Source Notification
```
📡 New Community Source

Test Muslim Tech Blog (📡 RSS)
https://testmuslimtechblog.example.com/rss
by admin@example.com

[✅ Approve] [❌ Reject]
```

### Flagged Item Notification
```
⚠️ Flagged 🏷️ Topic

crypto
Reason: not halal relevant
by admin@example.com

[✅ Approve] [❌ Reject]
```

## Troubleshooting

### Buttons don't respond
1. Check webhook is set: `https://api.telegram.org/bot<TOKEN>/getWebhookInfo`
   - Should show `url: "https://halaltechdaily.xyz/api/telegram/callback"`
   - `last_error_message` should be null or cleared
2. Check Gunicorn is running: `systemctl status newsletter.service`
3. Check route exists: `curl http://127.0.0.1:8080/api/telegram/callback -X POST -d '{}'`
   - Should return 400 (not 404)
4. If old code is cached: `sudo systemctl restart newsletter.service`
5. Clear stale Telegram updates: call `getUpdates` with `offset=<last_update_id+1>` then re-set webhook

### Notification not sending
1. Run manually: `cd /home/ec2-user/newsletter && python3 admin_notifier.py --force`
2. Check `.env` has `ADMIN_TELEGRAM_BOT_TOKEN` and `ADMIN_TELEGRAM_CHAT_ID`
3. Check bot is enabled in Telegram (BotFather → /mybots → Bot Settings)

### Cron job issues
1. Check job exists: `hermes cron list`
2. Force run: `hermes cron run <job_id>`
3. Check output: `hermes cron output <job_id>`

## Security
- Bot token stored in `.env` (gitignored), never committed
- The webhook only processes updates whose `chat.id` matches `ADMIN_TELEGRAM_CHAT_ID` (fails closed if unset). A forged request to `/api/telegram/callback` from any other chat cannot trigger `/report`, source approvals, or flag reviews — subscriber data is only ever delivered to the admin's own chat.
- Optional extra layer: `TELEGRAM_WEBHOOK_SECRET` (see "Setting the Webhook"). When set, the callback also verifies Telegram's `X-Telegram-Bot-Api-Secret-Token` header before processing anything.
