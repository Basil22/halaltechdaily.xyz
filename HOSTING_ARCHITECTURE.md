# Halal Tech Daily — EC2 Architecture (Current)

## Overview
Python/Flask newsletter app running on Amazon Linux 2023 EC2. Deployed via git on the box — no external deployment system.

## Services

### newsletter.service
- **Binary:** `/usr/local/lib/hermes-agent/venv/bin/gunicorn`
- **Command:** `gunicorn --bind 127.0.0.1:8080 --workers 2 app:app`
- **User:** ec2-user
- **WorkDir:** `/home/ec2-user/newsletter`
- **Restart:** always (5s delay, 5 restarts per 5m → then stops)

### hermes-gateway.service
- **Purpose:** Messaging platform integration (Telegram bridge)
- **Binary:** `/usr/local/lib/hermes-agent/venv/bin/python -m hermes_cli.main gateway run --replace`
- **WorkDir:** `/usr/local/lib/hermes-agent`

### nginx.service
- Routes HTTPS → 127.0.0.1:8080 (production only)
- **Config file:** `/etc/nginx/conf.d/halaltechdaily.conf`
- **SSL managed by:** Certbot (Let's Encrypt)

## Networking
| Port | Service | Access | Purpose |
|------|---------|--------|---------|
| 80 | nginx | Public | HTTP → redirects to HTTPS |
| 443 | nginx | Public | HTTPS, proxies to 8080 |
| 8080 | gunicorn | Local-only | Production backend |
| 8081 | — | Not configured | Reserved for staging (unused) |

### Current Routing (nginx)
```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
}
```
**No staging route exists.** Port 8081 has no listener.

## Git Workflow
- **Local repo:** `/home/ec2-user/newsletter/.git`
- **Remote:** GitHub `Basil22/halaltechdaily.xyz`
- **Feature branch** → PR → approved → merged to `main`
- **Release:** checkout `release-X.Y.Z` locally, deploy from there
- **Current prod branch:** `release-2.0.1`
- **Latest merge on box:** PR #21 (mail style changes)

## File Structure
```
/home/ec2-user/newsletter/
├── app.py              # Main Flask app (~48KB)
├── email_design.py     # Email templates/styling
├── pipeline.py         # RSS fetch → article processing
├── db.py               # Database operations
├── admin_notifier.py   # Telegram admin alerts
├── gen_preview.py      # Preview generation
├── seed_sources.py     # Source DB management
├── send_sample.py      # Test email sender
├── staging.sh          # Staging environment helper
├── subscribers.db      # SQLite subscriber DB (live)
├── subscribers.db.backup
├── .env                # Environment config
├── data/               # Articles cache
├── email_templates/    # HTML email templates
├── templates/          # Flask templates
└── static/             # Static assets
```

## Deployment Commands
```bash
# Restart app after git pull
sudo systemctl restart newsletter.service

# Check status
sudo systemctl status newsletter.service
sudo systemctl status nginx.service

# View logs
journalctl -u newsletter.service -f
journalctl -u nginx.service -f

# Manual gunicorn test
cd /home/ec2-user/newsletter
/usr/local/lib/hermes-agent/venv/bin/gunicorn --bind 127.0.0.1:8080 --workers 2 app:app
```

## Environment
- **OS:** Amazon Linux 2023
- **Python:** `/usr/local/lib/hermes-agent/venv/` (virtualenv)
- **Node.js:** /usr/bin/node (system-wide)
- **No PM2 installed**
- **No nvm** — using system Python/Node

## Known Gaps / Notes
- No staging environment exposed via DNS
- No automated health checks
- Cron jobs for scheduled sends (see crontab)
- Mail style changes validated only in production
- GUNICORN_TIMEOUT default — long-running tasks may timeout silently

## Change History
- Sep 15: Documented current architecture
- PR #21: Mail style changes (dark box + green text link) — deployed to prod
