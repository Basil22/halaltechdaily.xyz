#!/bin/bash
# Newsletter pipeline runner for a specific region
# Usage: ./run_newsletter.sh "Region Name"
# Example: ./run_newsletter.sh "East Asia"

set -e

REGION="${1:?'Usage: run_newsletter.sh \"Region Name\"'}"
cd /home/ec2-user/newsletter
python3 pipeline.py --region "$REGION" --force 2>&1