# Staging Workflow
# Last updated: June 6, 2026

## Overview
Every feature is tested on a staging server (port 8081) before going to production (port 8080).

## How It Works

### 1. Create Feature Branch
```bash
cd /home/ec2-user/newsletter
git checkout -b feat/your-feature-name
```

### 2. Make Changes & Test Locally
Edit code, then start staging:
```bash
./staging.sh start
```

### 3. Test on Staging
Staging runs on **port 8081**:
```bash
# Check staging is running
./staging.sh status

# Test endpoints
curl http://localhost:8081/
curl http://localhost:8081/api/subscribers/count

# View staging logs
tail -f /tmp/newsletter-staging.log
```

### 4. Stop Staging When Done
```bash
./staging.sh stop
```

### 5. Push to GitHub & Create PR
```bash
git add -A
git commit -m "feat: your feature description"
git push -u origin feat/your-feature-name
# Then create PR on GitHub
```

### 6. After Basil Approves → Merge & Deploy
```bash
git checkout main
git pull origin main
sudo systemctl restart newsletter
```

## Staging Script Commands
| Command | Description |
|---|---|
| `./staging.sh start` | Start staging on port 8081 |
| `./staging.sh stop` | Stop staging |
| `./staging.sh status` | Check if staging is running |

## Important Notes
- Production always runs on port 8080 (systemd service)
- Staging runs on port 8081 (manual script)
- Both share the same database — be careful with DB changes on staging
- Staging uses the same .env as production
- Never run staging and production simultaneously for features that modify shared state
- Telegram webhook points to production only — test Telegram features carefully

## Nginx Config
Production (port 8080) is proxied by Nginx on port 80/443.
Staging (port 8081) is NOT proxied — access via localhost only.
To test staging externally, use: `http://<EC2-IP>:8081/`
