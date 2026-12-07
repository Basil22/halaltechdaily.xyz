"""Durable confirmation jobs and a shared, consent-aware confirmation sender."""
import json
import time
import uuid
from db import (get_db, get_subscriber_by_id, was_recently_sent)
from emails import build_confirmation_email, send_email_detailed

LEASE_SECONDS = 180


def skip(code, message, **extra):
    return dict(outcome="skipped", code=code, message=message, retryable=False, **extra)


def send_confirmation(subscriber_id, cooldown=60, job_id=None, request_key=None):
    """One send with a cross-worker lease; consent is checked before each retry."""
    owner = str(uuid.uuid4())
    now = int(time.time())
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM confirmation_leases WHERE expires_at <= ?", (now,))
        if conn.execute("SELECT 1 FROM confirmation_leases WHERE subscriber_id=?", (subscriber_id,)).fetchone():
            return skip("in_progress", "A confirmation send is already in progress.")
        conn.execute("INSERT INTO confirmation_leases VALUES (?, ?, ?)",
                     (subscriber_id, owner, now + LEASE_SECONDS))
        conn.commit()
    finally:
        conn.close()

    def heartbeat():
        conn = get_db()
        try:
            conn.execute("UPDATE confirmation_leases SET expires_at=? WHERE subscriber_id=? AND owner=?",
                         (int(time.time()) + LEASE_SECONDS, subscriber_id, owner))
            if job_id:
                conn.execute("UPDATE confirmation_jobs SET heartbeat_at=? WHERE id=? AND status='running'",
                             (int(time.time()), job_id))
            conn.commit()
        finally:
            conn.close()

    def eligible():
        heartbeat()
        if job_id:
            conn = get_db()
            try:
                running = conn.execute("SELECT status FROM confirmation_jobs WHERE id=?", (job_id,)).fetchone()
                if not running or running[0] != "running":
                    return skip("job_interrupted", "The resend job is no longer running.")
            finally:
                conn.close()
        current = get_subscriber_by_id(subscriber_id)
        if not current:
            return skip("removed", "Subscriber was removed; no confirmation sent.")
        if current["confirmed"]:
            return skip("already_confirmed", "Already confirmed; subscriber list refreshed.")
        if cooldown and was_recently_sent(current["email"], "confirmation", cooldown):
            conn = get_db()
            try:
                last = conn.execute("SELECT MAX(created_at) FROM notifications WHERE email=? AND kind='confirmation' AND status='sent'",
                                    (current["email"],)).fetchone()[0]
            finally:
                conn.close()
            return skip("cooldown", "Recently contacted; wait until the next eligible time.",
                        next_eligible_at=(last or int(time.time())) + cooldown)
        return None

    try:
        result = eligible()
        if result:
            return result
        row = get_subscriber_by_id(subscriber_id)
        if not row:
            return skip("removed", "Subscriber was removed.")
        subject, html = build_confirmation_email(row["token"])
        result = send_email_detailed(row["email"], subject, html,
                                    idempotency_key=request_key or owner,
                                    before_attempt=eligible, heartbeat=heartbeat,
                                    retry_budget=120 if job_id else 20)
        conn = get_db()
        try:
            now = int(time.time())
            conn.execute("""INSERT INTO notifications
                (subscriber_id, email, kind, subject, status, error_message, created_at,
                 sent_at, job_id, provider_code, provider_status, provider_message_id, retryable)
                VALUES (?, ?, 'confirmation', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (subscriber_id, row["email"], subject,
                 "sent" if result["outcome"] == "accepted" else result["outcome"],
                 None if result["outcome"] == "accepted" else result["message"], now,
                 now if result["outcome"] == "accepted" else None, job_id,
                 result["code"], result.get("provider_status"),
                 result.get("provider_message_id"), int(result["retryable"])))
            conn.commit()
        except Exception:
            # Public signup must still succeed if ancillary logging is unavailable.
            import logging
            logging.getLogger(__name__).warning("Could not persist confirmation notification")
        finally:
            conn.close()
        if result["outcome"] == "accepted":
            result["next_eligible_at"] = int(time.time()) + cooldown
        return result
    finally:
        conn = get_db()
        try:
            conn.execute("DELETE FROM confirmation_leases WHERE subscriber_id=? AND owner=?", (subscriber_id, owner))
            conn.commit()
        finally:
            conn.close()


def _expire_jobs(conn):
    conn.execute("""UPDATE confirmation_jobs SET status='interrupted', finished_at=?,
        message='Worker stopped responding. Resume remaining recipients to continue.'
        WHERE status='running' AND heartbeat_at < ?""",
        (int(time.time()), int(time.time()) - LEASE_SECONDS))


def create_job(mode="all", source_id=None):
    """Atomically snapshot IDs and claim the sole running job. No emails here."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        _expire_jobs(conn)
        current = conn.execute("SELECT id FROM confirmation_jobs WHERE status='running'").fetchone()
        if current:
            conn.commit()
            return current[0], False
        if mode == "all":
            ids = conn.execute("SELECT id FROM subscribers WHERE confirmed=0 ORDER BY id DESC").fetchall()
        else:
            if not conn.execute("SELECT 1 FROM confirmation_jobs WHERE id=?", (source_id,)).fetchone():
                raise ValueError("The original resend job was not found.")
            states = ("failed",) if mode == "failed" else ("unattempted",)
            ids = conn.execute("SELECT subscriber_id FROM confirmation_job_items WHERE job_id=? AND state=?",
                               (source_id, states[0])).fetchall()
        job_id = str(uuid.uuid4())
        now = int(time.time())
        conn.execute("INSERT INTO confirmation_jobs VALUES (?, 'running', 'Starting…', ?, ?, NULL)",
                     (job_id, now, now))
        for row in ids:
            # Reuse keys for unfinished/failed attempts only within provider's
            # 24h idempotency window. New jobs retain their own result history.
            key = f"confirmation/{job_id}/{row[0]}"
            if mode != "all":
                original = conn.execute("SELECT result FROM confirmation_job_items WHERE job_id=? AND subscriber_id=?",
                                        (source_id, row[0])).fetchone()
                prior = json.loads(original[0] or "{}")
                if prior.get("request_key") and now - (prior.get("attempted_at") or 0) < 86400:
                    key = prior["request_key"]
                    attempted_at = prior["attempted_at"]
                else:
                    attempted_at = None
            else:
                attempted_at = None
            conn.execute("INSERT INTO confirmation_job_items VALUES (?, ?, 'unattempted', ?)",
                         (job_id, row[0], json.dumps({"request_key": key, "attempted_at": attempted_at})))
        conn.commit()
        return job_id, True
    finally:
        conn.close()


def finish_job(job_id, status, message):
    conn = get_db()
    try:
        conn.execute("UPDATE confirmation_jobs SET status=?, message=?, finished_at=?, heartbeat_at=? WHERE id=? AND status='running'",
                     (status, message, int(time.time()), int(time.time()), job_id))
        conn.commit()
    finally:
        conn.close()


def run_job(job_id):
    conn = get_db()
    try:
        items = conn.execute("SELECT subscriber_id, result FROM confirmation_job_items WHERE job_id=? AND state='unattempted' ORDER BY subscriber_id DESC", (job_id,)).fetchall()
    finally:
        conn.close()
    try:
        for item in items:
            prior = json.loads(item["result"] or "{}")
            prior["attempted_at"] = prior.get("attempted_at") or int(time.time())
            # Persist the request key before HTTP, so interrupted sends can be
            # resumed safely even if the provider's response was never recorded.
            conn = get_db()
            try:
                conn.execute("UPDATE confirmation_job_items SET result=? WHERE job_id=? AND subscriber_id=?",
                             (json.dumps(prior), job_id, item["subscriber_id"]))
                conn.commit()
            finally:
                conn.close()
            result = send_confirmation(item["subscriber_id"], 86400, job_id, prior["request_key"])
            if result["code"] == "job_interrupted":
                return
            result.update(request_key=prior["request_key"], attempted_at=prior["attempted_at"])
            conn = get_db()
            try:
                conn.execute("UPDATE confirmation_job_items SET state=?, result=? WHERE job_id=? AND subscriber_id=?",
                             (result["outcome"], json.dumps(result), job_id, item["subscriber_id"]))
                conn.execute("UPDATE confirmation_jobs SET heartbeat_at=?, message='Processing recipients…' WHERE id=? AND status='running'",
                             (int(time.time()), job_id))
                conn.commit()
            finally:
                conn.close()
            if result.get("pause_job"):
                finish_job(job_id, "paused", result["message"])
                return
            time.sleep(0.5)
        finish_job(job_id, "done", "Resend finished. Review recipient results below.")
    except Exception:
        # Do not put raw exception text (which may contain secrets) in admin UI.
        finish_job(job_id, "interrupted", "The worker could not continue. Review server logs and resume remaining recipients.")
        raise


def job_report(job_id=None, page=1):
    conn = get_db()
    try:
        _expire_jobs(conn)
        conn.commit()
        jobs = [dict(job) for job in conn.execute(
            "SELECT id, status, started_at FROM confirmation_jobs ORDER BY started_at DESC, rowid DESC LIMIT 30")]
        row = conn.execute("SELECT * FROM confirmation_jobs WHERE id=?", (job_id,)).fetchone() if job_id else conn.execute("SELECT * FROM confirmation_jobs ORDER BY started_at DESC, rowid DESC LIMIT 1").fetchone()
        if not row:
            return {"status": "idle", "message": "No resend job yet.", "items": [], "jobs": jobs, "pages": 1, "page": 1}
        report = dict(row)
        if not any(job["id"] == row["id"] for job in jobs):
            jobs.append({key: row[key] for key in ("id", "status", "started_at")})
        report["jobs"] = jobs
        counts = {r[0]: r[1] for r in conn.execute("SELECT state, COUNT(*) FROM confirmation_job_items WHERE job_id=? GROUP BY state", (row["id"],))}
        report.update(total=sum(counts.values()), accepted=counts.get("accepted", 0),
                      failed=counts.get("failed", 0), skipped=counts.get("skipped", 0),
                      unattempted=counts.get("unattempted", 0))
        pages = max(1, (report["total"] + 24) // 25)
        page = max(1, min(page, pages))
        items = conn.execute("""SELECT i.subscriber_id, i.state, i.result, s.email
            FROM confirmation_job_items i LEFT JOIN subscribers s ON s.id=i.subscriber_id
            WHERE i.job_id=? ORDER BY i.subscriber_id DESC LIMIT 25 OFFSET ?""",
            (row["id"], (page - 1) * 25)).fetchall()
        report.update(page=page, pages=pages, items=[])
        for item in items:
            detail = json.loads(item["result"] or "{}")
            report["items"].append(dict(subscriber_id=item["subscriber_id"], email=item["email"],
                state=item["state"], code=detail.get("code"), message=detail.get("message", "Not attempted yet."),
                next_eligible_at=detail.get("next_eligible_at")))
        return report
    finally:
        conn.close()
