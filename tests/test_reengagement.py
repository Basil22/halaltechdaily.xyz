"""Re-engagement regressions; isolated database and no real email delivery."""
import json
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import test_subscriber_management as fixtures
import db
import app as web
import send_we_miss_you as sender


class ReengagementTests(unittest.TestCase):
    def setUp(self):
        conn = db.get_db()
        for table in ('unsubscribed_subscribers', 'subscribers', 'notifications', 'admin_users'):
            conn.execute('DELETE FROM ' + table)
        conn.execute("DELETE FROM site_settings WHERE key = 'we_miss_you_send'")
        conn.execute("INSERT INTO admin_users (username,password_hash,role,created_at) VALUES ('tester','unused','admin',1)")
        conn.commit()
        conn.close()
        auth = patch('admin_auth.verify_password', return_value=True)
        auth.start()
        self.addCleanup(auth.stop)
        self.client = web.app.test_client()
        self.headers = {'Authorization': 'Basic dGVzdGVyOnRlc3QtcGFzc3dvcmQ=', 'Origin': 'http://localhost'}
        self.client.get('/admin', headers=self.headers)
        self.headers['X-CSRF-Token'] = self.client.get_cookie('csrf_token').value
        mail = patch.object(sender, 'send_email', return_value=True)
        self.mail = mail.start()
        self.addCleanup(mail.stop)
        sleep = patch.object(sender.time, 'sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def archive(self, email='reader@example.test', opted_out=0):
        conn = db.get_db()
        cur = conn.execute("INSERT INTO unsubscribed_subscribers (email,unsubscribed_at,reason,do_not_contact) VALUES (?,1,'Test reason',?)", (email, opted_out))
        record_id = cur.lastrowid
        conn.commit()
        conn.close()
        return record_id

    def live(self, email='reader@example.test', opted_out=0):
        conn = db.get_db()
        conn.execute("INSERT INTO subscribers (email,token,confirmed,created_at,do_not_contact) VALUES (?,'live-token',1,1,?)", (email, opted_out))
        conn.commit()
        conn.close()

    def post(self, data):
        return self.client.post('/api/admin/we-miss-you/send', json=data, headers=self.headers)

    def test_email_link_is_idempotent_preserves_history_and_updates_all_matches(self):
        self.archive(' Reader+news@Example.test ')
        self.archive('reader+news@example.test')
        self.live('reader+news@example.test')
        before = db.get_unsubscribed_subscribers()
        url = '/opt-out/reengage?' + urlencode({'email': 'reader+news@example.test'})
        for _ in range(2):
            result = self.client.get(url)
            self.assertEqual(result.status_code, 200)
            self.assertIn('Re-engagement emails stopped', result.text)
            self.assertNotIn("You're in!", result.text)
            self.assertTrue(result.cache_control.no_store)
        after = db.get_unsubscribed_subscribers()
        self.assertEqual([{k: v for k, v in r.items() if k != 'do_not_contact'} for r in before],
                         [{k: v for k, v in r.items() if k != 'do_not_contact'} for r in after])
        self.assertTrue(all(r['do_not_contact'] for r in after))
        self.assertIsNotNone(db.get_subscriber_by_email('reader+news@example.test'))
        self.assertEqual(db.get_reengage_status(' READER+NEWS@example.test '), 'opted_out')

    def test_legacy_unencoded_plus_address_link(self):
        self.archive('reader+news@example.test')
        result = self.client.get('/opt-out/reengage?email=reader+news@example.test')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(db.get_reengage_status('reader+news@example.test'), 'opted_out')

    def test_invalid_links_do_not_report_success(self):
        for query in ('', '?email=unknown@example.test', '?token=bad'):
            result = self.client.get('/opt-out/reengage' + query)
            self.assertEqual(result.status_code, 400)
            self.assertIn('Invalid opt-out link', result.text)
        with patch.object(db, 'set_reengage_opt_out', side_effect=RuntimeError('DB failed')):
            self.archive()
            result = self.client.get('/opt-out/reengage?email=reader@example.test')
            self.assertEqual(result.status_code, 503)
            self.assertIn('Unable to save your preference', result.text)
        self.assertEqual(db.get_reengage_status('reader@example.test'), 'eligible')

    def test_token_opt_out_survives_later_unsubscribe(self):
        self.live()
        result = self.client.get('/opt-out/reengage?token=live-token')
        self.assertEqual(result.status_code, 200)
        db.unsubscribe_subscriber('live-token')
        self.assertEqual(db.get_reengage_status('reader@example.test'), 'opted_out')
        self.assertEqual(db.get_unsubscribed_subscribers()[0]['do_not_contact'], 1)

    def test_any_historical_opt_out_blocks_newer_history(self):
        self.archive(opted_out=1)
        record_id = self.archive(' READER@example.test ')
        self.assertEqual(db.get_reengage_status('reader@example.test'), 'opted_out')
        sender.run(record_id)
        self.mail.assert_not_called()

    def test_bulk_deduplicates_skips_ineligible_and_encodes_links(self):
        self.archive(' Reader+news@example.test ')
        self.archive('reader+news@example.test')
        self.archive('blocked@example.test', 1)
        self.archive('returned@example.test')
        self.live('RETURNED@example.test')
        sender.run()
        self.mail.assert_called_once()
        email, subject, html = self.mail.call_args.args
        self.assertEqual(email, 'reader+news@example.test')
        self.assertIn('email=reader%2Bnews%40example.test', html)
        status = json.loads(db.get_setting('we_miss_you_send'))
        self.assertEqual((status['total'], status['sent'], status['failed']), (1, 1, 0))

    def test_worker_rechecks_opt_out_before_delivery(self):
        self.archive()
        original = sender.build_we_miss_you_email
        def build(*args, **kwargs):
            db.set_reengage_opt_out('reader@example.test')
            return original(*args, **kwargs)
        with patch.object(sender, 'build_we_miss_you_email', side_effect=build):
            sender.run()
        self.mail.assert_not_called()
        status = json.loads(db.get_setting('we_miss_you_send'))
        self.assertEqual((status['total'], status['skipped'], status['sent']), (1, 1, 0))

    def test_individual_worker_only_sends_selected_address(self):
        record_id = self.archive('chosen@example.test')
        self.archive('other@example.test')
        sender.run(record_id)
        self.mail.assert_called_once()
        self.assertEqual(self.mail.call_args.args[0], 'chosen@example.test')

    def test_target_api_and_validation(self):
        record_id = self.archive()
        with patch('subprocess.Popen') as process:
            self.assertEqual(self.post({'record_id': record_id}).status_code, 202)
            self.assertEqual(process.call_args.args[0][-2:], ['--record-id', str(record_id)])
            self.assertEqual(self.post({'record_id': record_id}).status_code, 202)
            self.assertEqual(process.call_count, 1)
            db.set_setting('we_miss_you_send', '{}')
            for value in (None, True, -1, '1'):
                self.assertEqual(self.post({'record_id': value}).status_code, 400)
            self.assertEqual(self.post({'record_id': 999999}).status_code, 404)
            db.set_reengage_opt_out('reader@example.test')
            self.assertEqual(self.post({'record_id': record_id}).status_code, 409)
            self.assertEqual(process.call_count, 1)
            self.assertEqual(self.client.post('/api/admin/we-miss-you/send', data='{bad', content_type='application/json', headers=self.headers).status_code, 400)

    def test_bulk_api_and_start_failure(self):
        with patch('subprocess.Popen', side_effect=OSError('Cannot launch')):
            result = self.post({})
            self.assertEqual(result.status_code, 500)
            self.assertEqual(json.loads(db.get_setting('we_miss_you_send'))['status'], 'error')
        with patch('subprocess.Popen') as process:
            self.assertEqual(self.post({}).status_code, 202)
            self.assertNotIn('--record-id', process.call_args.args[0])

    def test_permissions_and_origin(self):
        record_id = self.archive()
        with patch('subprocess.Popen') as process:
            self.assertEqual(self.client.post('/api/admin/we-miss-you/send', json={}).status_code, 401)
            headers = dict(self.headers, Origin='https://external.example')
            self.assertEqual(self.client.post('/api/admin/we-miss-you/send', json={}, headers=headers).status_code, 403)
            conn = db.get_db()
            conn.execute("UPDATE admin_users SET role='moderator'")
            conn.commit()
            conn.close()
            self.assertEqual(self.post({'record_id': record_id}).status_code, 403)
            self.assertNotIn('Send We Miss You</button>', self.client.get('/admin/unsubscribed', headers=self.headers).text)
            process.assert_not_called()

    def test_admin_statuses_and_unique_eligible_count(self):
        record_id = self.archive()
        self.archive('READER@example.test')
        self.archive('blocked@example.test', 1)
        self.archive('returned@example.test')
        self.live('returned@example.test')
        page = self.client.get('/admin/unsubscribed', headers=self.headers)
        self.assertEqual(page.status_code, 200)
        self.assertIn('<div class="number">1</div>', page.text)
        self.assertIn('Opted out</span>', page.text)
        self.assertIn('Re-subscribed</span>', page.text)
        self.assertIn(f'onclick="sendWeMissYou({record_id})" >', page.text)
        self.assertIn('disabled>Send We Miss You</button>', page.text)
        self.assertIn('/static/theme.js', page.text)

    def test_bulk_cap_totals_and_failures(self):
        rows = [{'id': i, 'email': f'{i}@example.test'} for i in range(205)]
        with patch.object(sender, 'get_unsubscribed_subscribers', return_value=rows), patch.object(sender, 'get_reengage_status', return_value='eligible'):
            self.mail.return_value = False
            sender.run()
        self.assertEqual(self.mail.call_count, 200)
        status = json.loads(db.get_setting('we_miss_you_send'))
        self.assertEqual((status['total'], status['failed'], status['sent']), (200, 200, 0))


if __name__ == '__main__':
    unittest.main()
