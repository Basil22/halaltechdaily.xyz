#!/bin/bash
# Admin notifier runner for Halal Tech Daily
# Sends Telegram notification to admin if pending community sources/flags exist
set -e
cd /home/ec2-user/newsletter
set -a
source .env
set +a
# Ensure a Python interpreter with the project dependencies is used (cron runs with a minimal PATH)
export PATH="/usr/local/lib/hermes-agent/venv/bin:$PATH"
python3 /home/ec2-user/newsletter/admin_notifier.py "$@"
