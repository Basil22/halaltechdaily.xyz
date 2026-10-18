# Telegram Log Viewer — `/logs`, `/search`, `/live`, `/stop`, `/status`

View, search, and stream the newsletter app's logs from the admin Telegram bot —
no SSH/AWS login needed. Implemented as commands inside the **existing** admin
bot webhook (`app.py`, same chat-id lock + webhook secret as `/report`).
No extra process, no sidecar service, no extra disk.

## Commands

| Command | What it does |
|---------|--------------|
| `/logs` | Last 40 journal lines of the newsletter service |
| `/logs 100` | Last N lines (max 500) |
| `/logs errors` | Last 2000 lines filtered to ERROR / WARNING / Traceback / CRITICAL / OOM / failed |
| `/search <text>` | Grep the last 2000 journal lines for text (case-insensitive) |
| `/live [minutes]` | Stream new journal lines live. Default 5 min, max 30 |
| `/stop` | End a `/live` stream early |
| `/status` | Service state, sub-state, restarts since boot, memory, running-since, plus the last few error lines |

Output is HTML-escaped and sent in Telegram-safe chunks (max 10 messages;
very large outputs themselves suggest using `/search` or a smaller `/logs N`).

## Source health check — `/sources check`

Probes every **active** source right now (6 parallel fetches, 10s timeout each,
~1–2 min for a full sweep) and replies with a classified report:

```
🩺 Source health — 12/35 OK (47s)

🔴 Blocked (bot protection) (3)
  • Ars Technica — HTTP 403 (bot-blocked)
  → these may need a browser-UA retry or removal
🌐 Not a feed (HTML page) (5)
  • Home \ Anthropic — URL serves HTML, not a feed
  → replace with the site's real RSS/Atom URL
⏳ No fresh articles in 24h (4)
  • Stratechery — 0 fresh · 5 older than 24h
  → candidates for a longer per-source window
...
✅ OK: Hacker News, TechCrunch, ...
```

- Categories: blocked (403), throttled (429), not-a-feed (HTML), no fresh
  articles in 24h, all-items-filtered, other HTTP errors, feed parse errors,
  empty feeds, fetch failures, unsafe URLs — each with an actionable hint.
- Only one sweep runs at a time (cross-worker lock, same mechanism as `/live`).
- Probes are silent re-runs of the real fetch path (`pipeline.probe_source`,
  the same engine the daily pipeline uses) — nothing sent, nothing stored in
  the DB, one request per site.
- The daily pipeline's own logging is unchanged; its 0-result reasons appear
  in the journal for `/logs`/`/search` (see "Source diagnostics" above).

## Live stream behaviour

`/live` shows lines the app prints **during the window only**. A quiet server
produces an empty stream by design — open the site (or trigger a sample send)
while a stream is running to see lines arrive. Tiny trickles are flushed after
a ~2-second pause so streams feel live; bursts stream in 15-line batches.

**Multi-worker safe:** the service runs 2 gunicorn workers, so `/stop` and the
"already running" check use a small state file (`/tmp/htd-live-log-*.json`)
recording the `journalctl` child's pid. `/stop` works no matter which worker
Telegram happens to deliver it to, and never signals anything that isn't a
`journalctl` process.

## Source diagnostics via /logs

When a source returns "0 articles" in the pipeline, `fetch_rss` now logs WHY
to the journal — find them with `/search "RSS fetch"` or `/logs errors`:

- `HTTP 403 … bot-blocked` — the site's anti-scrape protection blocked us
- `HTTP 429 … rate-limiting` — we're fetching too often / hammering
- `got an HTML page … homepage, not a feed` — the source URL saved a homepage,
  not a real RSS feed
- `older than the 24h fetch window` — legit for low-volume blogs (publishing
  less than daily); windows may need relaxing per source
- `removed by the haram content filter` — titles matched haram keywords

## Crash behaviour (known tradeoff)

The commands are served by the app itself, so while the service is fully down
Telegram retries the webhook delivery and nothing answers immediately. Because
the journal (journald) persists everything and systemd auto-restarts the
service, the queued `/logs` update is delivered on restart **including the
crash traceback**. Logs are never lost — just delayed by the outage.

## One-time Setup (on the EC2 box)

Journal files are readable only by members of `systemd-journal` by default.
Grant it to whatever user the newsletter service runs as:

```bash
# Who runs the service?
systemctl show newsletter.service -p User -p Group

# Grant journal read access (use the user shown above, e.g. ec2-user)
sudo groupadd -f systemd-journal
sudo usermod -aG systemd-journal ec2-user

# Membership applies to new processes — restart the service
sudo systemctl restart newsletter.service
```

Verify from inside the service's environment (no sudo):

```bash
sudo -u ec2-user journalctl -u newsletter.service -n 5 --no-pager
```

If that works, `/logs` works. Without the grant the bot replies with a
"journal read access is restricted" message instead of giving up silently.

The unit name defaults to `newsletter`; override with `NEWSLETTER_SERVICE_UNIT`
in the environment if yours differs.

## Registering the commands (autocomplete)

Same flow as the other bot commands (see `docs/telegram-admin-notifications.md`):
add to the `setMyCommands` block per "Registering commands" in the README, or:

```bash
curl -X POST "https://api.telegram.org/bot<TOKEN>/setMyCommands" \
  -H "Content-Type: application/json" \
  -d '{"commands": [
        {"command":"logs","description":"Show recent app logs (usage: /logs [lines | errors])"},
        {"command":"search","description":"Search recent app logs (usage: /search text)"},
        {"command":"live","description":"Stream live app logs (usage: /live [minutes])"},
        {"command":"stop","description":"Stop a /live log stream"},
        {"command":"status","description":"Show newsletter service status"}
      ]}'
```

## Security

- Same protection as every bot command: updates are processed only from
  `ADMIN_TELEGRAM_CHAT_ID` (fails closed) and optionally verified with
  `TELEGRAM_WEBHOOK_SECRET`. No one else can pull logs.
- Log content is sent only as HTML-escaped plain text — no injection into
  Telegram's parse mode, even if log lines contain `<script>` or entities.
- `/live` sessions are capped (30 min max), one per chat, and always terminate
  their `journalctl -f` child; nothing is installed or persists after a stream.
