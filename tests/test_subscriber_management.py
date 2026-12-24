"""Run with: python3 -m unittest discover -s tests -v (no real emails)."""
import os
import sys
import tempfile
import unittest
import subprocess
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

# Set all required config before importing app; never touch a real subscriber DB.
TEST_DIR = tempfile.TemporaryDirectory()
os.environ.update(DB_PATH=str(Path(TEST_DIR.name) / 'subscribers.db'),
                  RESEND_API_KEY='test-key', FROM_EMAIL='test@example.test',
                  DOMAIN='example.test', ADMIN_USER='tester', ADMIN_PASS='test-password')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
import emails
import confirmation_service as service
import app as web


def response(status=200, body=None, headers=None):
    result = Mock(status_code=status, ok=status < 300, headers=headers or {})
    result.json.return_value = body if body is not None else {'id': 'message-test'}
    return result


class SubscriberManagementTests(unittest.TestCase):
    def setUp(self):
        conn = db.get_db()
        for table in ('confirmation_jobs', 'confirmation_job_items', 'confirmation_leases',
                      'notifications', 'subscribers', 'admin_users', 'feedback'):
            conn.execute('DELETE FROM ' + table)
        conn.execute("INSERT INTO admin_users (username,password_hash,role,created_at) VALUES ('tester','unused','admin',1)")
        conn.commit()
        conn.close()
        self.auth = patch('admin_auth.verify_password', return_value=True)
        self.auth.start()
        self.addCleanup(self.auth.stop)
        self.client = web.app.test_client()
        self.headers = {'Authorization': 'Basic dGVzdGVyOnRlc3QtcGFzc3dvcmQ=', 'Origin': 'http://localhost'}
        self.client.get('/admin', headers=self.headers)
        self.headers['X-CSRF-Token'] = self.client.get_cookie('csrf_token').value

    def seed(self, count=1, confirmed=0):
        conn = db.get_db()
        ids = []
        for i in range(count):
            cur = conn.execute("INSERT INTO subscribers (email,token,confirmed,created_at,region,frequency) VALUES (?,?,?,?,?,?)",
                               (f'{confirmed}-{i}@example.test', f'token-{confirmed}-{i}', confirmed, 1000+i, 'South Asia', 'daily'))
            ids.append(cur.lastrowid)
        conn.commit()
        conn.close()
        return ids

    def get(self, path):
        return self.client.get(path, headers=self.headers)

    def post(self, path, body=None):
        return self.client.post(path, json=body or {}, headers=self.headers)

    def test_feedback_review_actions_persist_and_update_queue(self):
        for status, label in (('read', 'Mark Read'), ('resolved', 'Resolve'), ('rejected', 'Reject')):
            with self.subTest(status=status):
                feedback_id = db.save_feedback(None, 'bug', 'Feedback action regression')
                page = self.get('/admin/feedback').get_data(as_text=True)
                self.assertIn(f'action="/admin/feedback/{feedback_id}/review"', page)
                self.assertIn(f'>{label}</button>', page)

                result = self.client.post(f'/admin/feedback/{feedback_id}/review',
                                          data={'status': status}, headers=self.headers)
                self.assertEqual(result.status_code, 302)
                self.assertEqual(result.location, '/admin/feedback')
                rows = db.get_all_feedback(status=status)
                row = next((row for row in rows if row['id'] == feedback_id), None)
                self.assertIsNotNone(row)
                self.assertIsNotNone(row['reviewed_at'])
                self.assertEqual(db.get_feedback_counts()[status], 1)
                self.assertNotIn(f'/admin/feedback/{feedback_id}/review',
                                 self.get(result.location).get_data(as_text=True))
                self.assertIn(f'/admin/feedback/{feedback_id}/review',
                              self.get(f'/admin/feedback?status={status}').get_data(as_text=True))

    def test_pagination_status_filters_and_boundaries(self):
        self.seed(501)
        self.seed(29, 1)
        page = self.get('/admin?status=pending&page=2').get_data(as_text=True)
        self.assertIn('Showing 26–50 of 501', page)
        self.assertEqual(page.count('data-feedback='), 25)
        self.assertNotIn('token-0-', page)
        self.assertIn('Showing 501–501 of 501', self.get('/admin?status=pending&page=999').get_data(as_text=True))
        self.assertIn('Showing 1–25 of 29', self.get('/admin?status=invalid&per_page=500&page=oops').get_data(as_text=True))
        self.assertIn('Showing 0–0 of 0', self.get('/admin?status=pending&q=nomatch').get_data(as_text=True))
        filtered = self.get('/admin?status=pending&q=0-1%40&per_page=50').get_data(as_text=True)
        self.assertIn('Showing 1–1 of 1', filtered)
        self.assertIn('status=pending', filtered)
        self.assertIn('per_page=50', filtered)
        self.assertEqual(self.get('/admin/subscriber-table?status=pending').json['pending'], 501)

    def test_empty_and_migration_repeat(self):
        db.init_db()
        self.assertIn('Showing 0–0 of 0', self.get('/admin').get_data(as_text=True))
        self.assertEqual(self.get('/api/admin/resend-status').json['status'], 'idle')

    def test_empty_dashboard_shows_help_instead_of_empty_subscriber_controls(self):
        html = self.get('/admin').get_data(as_text=True)
        panel = html.split('<section id="subscriber-panel"', 1)[1].split('</section>', 1)[0]
        self.assertIn('No confirmed subscribers yet.', panel)
        self.assertNotIn('<table>', panel)
        self.assertNotIn('name="per_page"', panel)
        self.assertNotIn('aria-label="Subscriber pages"', panel)
        self.assertIn('<option value="">Loading resend history…</option>', html)
        self.assertGreater(html.index('<h2>Quick Links'), html.index('id="resend-report"'))

    def test_filtered_empty_state_and_accessible_page_controls(self):
        self.seed(29)
        panel = self.get('/admin/subscriber-table?status=pending&q=nomatch').json['html']
        self.assertIn('No pending subscribers match these filters.', panel)
        self.assertIn('Clear filters', panel)
        self.assertIn('status=pending&amp;per_page=25', panel)
        self.assertNotIn('<table>', panel)
        populated = self.get('/admin/subscriber-table?status=pending').json['html']
        self.assertIn('aria-label="Subscriber pages"', populated)
        self.assertIn('aria-current="page" aria-label="Page 1"', populated)
        self.assertIn('disabled>Previous</button>', populated)
        single_page = self.get('/admin/subscriber-table?status=pending&per_page=50').json['html']
        self.assertNotIn('aria-label="Subscriber pages"', single_page)

    def test_admin_subscriber_html_does_not_contain_full_email_addresses(self):
        self.seed(1)
        html = self.get('/admin/subscriber-table?status=pending').json['html']
        self.assertIn('0***@example.test', html)
        self.assertNotIn('data-email=', html)
        self.assertNotIn('0-0@example.test', html)
        self.assertNotIn('Show emails', html)

    def test_admin_resend_status_masks_email_addresses(self):
        sub_id = self.seed(1)[0]
        job_id, _ = service.create_job()
        with patch('emails.requests.post', return_value=response()):
            service.run_job(job_id)
        result = self.get('/api/admin/resend-status').json
        item = next(item for item in result['items'] if item['subscriber_id'] == sub_id)
        self.assertEqual(item['email'], '0***@example.test')

    @patch('emails.requests.post')
    def test_already_confirmed_and_cooldowns(self, post):
        sub_id = self.seed()[0]
        db.confirm_subscriber('token-0-0')
        result = self.post('/api/admin/resend-confirmation', {'subscriber_id': sub_id})
        self.assertEqual(result.json['code'], 'already_confirmed')
        post.assert_not_called()
        self.assertEqual(self.get('/admin/subscriber-table?status=pending').json['pending'], 0)
        conn = db.get_db(); conn.execute('UPDATE subscribers SET confirmed=0'); conn.commit(); conn.close()
        post.return_value = response()
        self.assertEqual(service.send_confirmation(sub_id)['outcome'], 'accepted')
        result = service.send_confirmation(sub_id)
        self.assertEqual(result['code'], 'cooldown')
        self.assertIn('next_eligible_at', result)
        self.assertEqual(post.call_count, 1)

    def test_provider_retry_and_idempotency(self):
        with patch('emails.requests.post', side_effect=[response(429, {'name': 'rate_limit_exceeded', 'message': 'Slow down'}, {'retry-after': '1'}), response()]) as post, patch('time.sleep'):
            result = emails.send_email_detailed('a@example.test', 'Subject', '<p>test</p>')
        self.assertEqual(result['outcome'], 'accepted')
        self.assertEqual(post.call_count, 2)
        calls = post.call_args_list
        self.assertEqual(calls[0].kwargs['headers']['Idempotency-Key'], calls[1].kwargs['headers']['Idempotency-Key'])
        self.assertEqual(calls[0].kwargs['timeout'], (2, 4))

    def test_quota_pause_resume_and_report_pagination(self):
        self.seed(30)
        job_id, created = service.create_job()
        self.assertTrue(created)
        with patch('emails.requests.post', return_value=response(429, {'name':'daily_quota_exceeded','message':'Daily quota exceeded'})) as post:
            service.run_job(job_id)
        self.assertEqual(post.call_count, 1)
        report = service.job_report(job_id)
        self.assertEqual((report['status'], report['failed'], report['unattempted']), ('paused', 1, 29))
        self.assertEqual(len(report['items']), 25)
        self.assertEqual(len(service.job_report(job_id, 2)['items']), 5)
        next_id, _ = service.create_job('remaining', job_id)
        with patch('emails.requests.post', return_value=response()), patch('time.sleep'):
            service.run_job(next_id)
        self.assertEqual(service.job_report(next_id)['accepted'], 29)
        retry_id, _ = service.create_job('failed', job_id)
        with patch('emails.requests.post', return_value=response()), patch('time.sleep'):
            service.run_job(retry_id)
        self.assertEqual(service.job_report(retry_id)['accepted'], 1)
        self.assertEqual(service.job_report(job_id)['failed'], 1)  # retained history

    def test_pending_rechecked_when_job_runs(self):
        ids = self.seed(2)
        job_id, _ = service.create_job()
        db.confirm_subscriber('token-0-0')
        conn = db.get_db(); conn.execute('DELETE FROM subscribers WHERE id=?', (ids[1],)); conn.commit(); conn.close()
        with patch('emails.requests.post') as post, patch('time.sleep'):
            service.run_job(job_id)
        post.assert_not_called()
        self.assertEqual(service.job_report(job_id)['skipped'], 2)

    def test_concurrent_start_and_stale_worker(self):
        self.seed(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: service.create_job(), range(2)))
        self.assertEqual(sum(created for _, created in results), 1)
        job_id = results[0][0]
        conn = db.get_db(); conn.execute('UPDATE confirmation_jobs SET heartbeat_at=0'); conn.commit(); conn.close()
        self.assertEqual(service.job_report(job_id)['status'], 'interrupted')
        next_id, created = service.create_job('remaining', job_id)
        self.assertTrue(created)
        self.assertEqual(service.job_report(next_id)['unattempted'], 2)

    def test_lease_prevents_overlapping_manual_send(self):
        sub_id = self.seed()[0]
        conn = db.get_db(); conn.execute('INSERT INTO confirmation_leases VALUES (?, ?, ?)', (sub_id, 'owner', 9999999999)); conn.commit(); conn.close()
        with patch('emails.requests.post') as post:
            self.assertEqual(service.send_confirmation(sub_id)['code'], 'in_progress')
        post.assert_not_called()

    def test_worker_launch_failure_and_permissions(self):
        self.seed()
        with patch('app.subprocess.Popen', side_effect=OSError):
            self.assertEqual(self.post('/api/admin/resend-all-pending').status_code, 503)
        self.assertEqual(service.job_report()['status'], 'interrupted')
        conn = db.get_db(); conn.execute("UPDATE admin_users SET role='viewer'"); conn.commit(); conn.close()
        self.assertEqual(self.post('/api/admin/resend-all-pending').status_code, 403)
        self.assertEqual(self.get('/api/admin/resend-status').status_code, 200)
        self.assertNotIn('resend-all-btn', self.get('/admin?status=pending').get_data(as_text=True))

    def test_failure_reason_logged_redacted_and_no_permanent_retries(self):
        sub_id = self.seed()[0]
        with patch('emails.requests.post', return_value=response(422, {'name':'validation_error', 'message':'Bad email 0-0@example.test test-key'})) as post:
            self.assertEqual(service.send_confirmation(sub_id)['outcome'], 'failed')
        self.assertEqual(post.call_count, 1)
        conn = db.get_db(); row = conn.execute('SELECT * FROM notifications').fetchone(); conn.close()
        self.assertEqual(row['provider_code'], 'validation_error')
        self.assertNotIn('example.test', row['error_message'])
        self.assertNotIn('test-key', row['error_message'])

    def test_timeout_retry_exhaustion(self):
        with patch('emails.requests.post', side_effect=emails.requests.Timeout), patch('time.sleep'):
            result = emails.send_email_detailed('a@example.test', 'Subject', 'Body')
        self.assertEqual(result['code'], 'network_error')
        self.assertTrue(result['retryable'])

    def test_real_worker_process_rechecks_confirmation(self):
        self.seed()
        job_id, _ = service.create_job()
        db.confirm_subscriber('token-0-0')
        result = subprocess.run([sys.executable, str(Path(web.__file__).with_name('resend_confirmations.py')), job_id],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = service.job_report(job_id)
        self.assertEqual((report['status'], report['skipped']), ('done', 1))

    def test_resume_uses_original_idempotency_window(self):
        self.seed()
        job_id, _ = service.create_job()
        original = {'request_key': 'original-request', 'attempted_at': int(service.time.time()) - 100}
        conn = db.get_db()
        conn.execute('UPDATE confirmation_job_items SET result=? WHERE job_id=?', (json.dumps(original), job_id))
        conn.commit(); conn.close()
        service.finish_job(job_id, 'interrupted', 'Test interruption')
        next_id, _ = service.create_job('remaining', job_id)
        conn = db.get_db()
        saved = json.loads(conn.execute('SELECT result FROM confirmation_job_items WHERE job_id=?', (next_id,)).fetchone()[0])
        conn.close()
        self.assertEqual(saved, original)

    def test_retry_rechecks_consent_before_second_http_attempt(self):
        sub_id = self.seed()[0]
        def provider(*args, **kwargs):
            db.confirm_subscriber('token-0-0')
            return response(500, {'name':'api_error', 'message':'Temporary provider failure'})
        with patch('emails.requests.post', side_effect=provider) as post, patch('time.sleep'):
            result = service.send_confirmation(sub_id)
        self.assertEqual(result['code'], 'already_confirmed')
        self.assertEqual(post.call_count, 1)

    def test_pending_outcome_survives_reload_and_report_redacts_for_moderator(self):
        self.seed()
        job_id, _ = service.create_job()
        with patch('emails.requests.post', return_value=response(422, {'name':'validation_error','message':'Invalid recipient address'})), patch('time.sleep'):
            service.run_job(job_id)
        self.assertIn('Invalid recipient address', self.get('/admin?status=pending').get_data(as_text=True))
        conn = db.get_db(); conn.execute("UPDATE admin_users SET role='moderator'"); conn.commit(); conn.close()
        report = self.get('/api/admin/resend-status').json
        self.assertNotEqual(report['items'][0]['email'], '0-0@example.test')
        self.assertNotIn('data-email=', self.get('/admin?status=pending').get_data(as_text=True))
        self.assertEqual(report['jobs'][0]['id'], job_id)

    def test_public_signup_uses_detailed_notification_log(self):
        with patch('emails.requests.post', return_value=response(429, {'name':'daily_quota_exceeded','message':'Daily quota exceeded'})):
            result = self.post('/api/subscribe', {'email':'signup@example.test'})
        self.assertEqual(result.status_code, 200)
        self.assertNotIn('quota', result.get_data(as_text=True))
        conn = db.get_db(); row = conn.execute('SELECT provider_code FROM notifications').fetchone(); conn.close()
        self.assertEqual(row[0], 'daily_quota_exceeded')

    def test_admin_invalid_payloads_and_origin_check(self):
        self.assertEqual(self.post('/api/admin/resend-all-pending', {'mode':'remaining'}).status_code, 400)
        self.assertEqual(self.client.post('/api/admin/resend-confirmation', json=['invalid'], headers=self.headers).status_code, 400)
        headers = dict(self.headers, Origin='https://other.example.test')
        self.assertEqual(self.client.post('/api/admin/resend-all-pending', json={}, headers=headers).status_code, 403)

    def test_admin_state_changes_require_csrf_token(self):
        self.client.get('/admin', headers=self.headers)
        token = self.client.get_cookie('csrf_token')
        self.assertIsNotNone(token)
        no_csrf = {key: value for key, value in self.headers.items() if key != 'X-CSRF-Token'}
        self.assertEqual(self.client.post('/api/admin/resend-all-pending', json={}, headers=no_csrf).status_code, 403)
        invalid = dict(self.headers, **{'X-CSRF-Token': 'invalid-token'})
        self.assertEqual(self.client.post('/api/admin/resend-all-pending', json={}, headers=invalid).status_code, 403)
        valid = dict(self.headers, **{'X-CSRF-Token': token.value})
        self.assertEqual(self.client.post('/api/admin/resend-all-pending', json={'mode': 'remaining'}, headers=valid).status_code, 400)

    def test_safe_bounded_retry_after(self):
        with patch('emails.requests.post', return_value=response(429, {'name':'rate_limit_exceeded','message':'Slow down'}, {'retry-after':'30'})) as post, patch('time.sleep') as sleep:
            result = emails.send_email_detailed('a@example.test', 'Subject', 'Body')
        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()
        self.assertIn('next_eligible_at', result)

    def test_support_markup_is_shared(self):
        html = self.get('/').get_data(as_text=True)
        self.assertIn('Keep it free</a>', html)
        self.assertIn('class="support-float"', html)
        self.assertNotIn('>Support us</a>', html)


if __name__ == '__main__':
    unittest.main()
