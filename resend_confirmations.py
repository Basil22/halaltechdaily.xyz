#!/usr/bin/env python3
"""Worker for a claimed confirmation job. Can also be started from the CLI."""
import sys
from db import init_db
from confirmation_service import create_job, run_job


def run(job_id=None):
    init_db()
    if job_id is None:
        job_id, created = create_job()
        if not created:
            return
    run_job(job_id)


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else None)
