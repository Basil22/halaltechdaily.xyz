#!/bin/bash
# Newsletter pipeline runner for a specific region
# Usage: ./run_newsletter.sh "Region Name"
# Example: ./run_newsletter.sh "East Asia"

set -e

REGION="${1:?'Usage: run_newsletter.sh \"Region Name\"'}"
cd /home/ec2-user/newsletter

# Use the Hermes venv interpreter (cron puts it first in PATH); fall back to
# system python3 so manual runs behave exactly like scheduled runs.
PY="${NEWSLETTER_PYTHON:-/usr/local/lib/hermes-agent/venv/bin/python3}"
[ -x "$PY" ] || PY=python3

exec "$PY" pipeline.py --region "$REGION" --force 2>&1