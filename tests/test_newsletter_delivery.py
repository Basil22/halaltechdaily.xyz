"""No live AWS or Resend calls; reuse the suite's isolated application database."""
import contextlib
import io
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_subscriber_management as fixtures
from botocore.exceptions import ClientError, NoCredentialsError, ReadTimeoutError
from botocore.stub import Stubber
import boto3
import newsletter_delivery as delivery
import pipeline
from tools import ses_preflight

SES_CLIENT_FACTORY = delivery.ses_client


def aws_error(code, message='Provider diagnostic', status=400):
    return ClientError({'Error': {'Code': code, 'Message': message},
                        'ResponseMetadata': {'HTTPStatusCode': status}}, 'SendEmail')


class NewsletterDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.send_email.return_value = {'MessageId': 'ses-message-1'}
        self.resend = Mock(return_value=True)
        for target, value in (('NEWSLETTER_EMAIL_PROVIDER', 'ses'),
                              ('SES_CONFIGURATION_SET', 'test-newsletters'),
                              ('FROM_EMAIL', 'newsletter@example.test')):
            patcher = patch.object(delivery, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(delivery, 'ses_client', return_value=self.client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self):
        return delivery.send_newsletter('reader@example.test', 'Daily edition', '<p>Hello</p>',
                                        headers={'List-Unsubscribe': '<https://example.test/unsubscribe?token=secret>'},
                                        resend_sender=self.resend)

    def test_ses_message_and_provider_id(self):
        result = self.send()
        self.assertEqual(result['outcome'], 'accepted')
        self.assertEqual(result['provider_message_id'], 'ses-message-1')
        args = self.client.send_email.call_args.kwargs
        self.assertEqual(args['FromEmailAddress'], 'Halal Tech Daily <newsletter@example.test>')
        self.assertEqual(args['Destination'], {'ToAddresses': ['reader@example.test']})
        self.assertEqual(args['ConfigurationSetName'], 'test-newsletters')
        self.assertEqual(args['Content']['Simple']['Body']['Html']['Data'], '<p>Hello</p>')
        self.assertEqual(args['Content']['Simple']['Body']['Text']['Data'], 'Hello')
        self.assertEqual(args['Content']['Simple']['Headers'][0]['Name'], 'List-Unsubscribe')
        self.resend.assert_not_called()

    def test_request_validates_against_real_ses_sdk_model(self):
        client = boto3.client('sesv2', region_name='us-east-1',
                              aws_access_key_id='testing', aws_secret_access_key='testing')
        with Stubber(client) as stub, patch.object(delivery, 'ses_client', return_value=client):
            stub.add_response('send_email', {'MessageId': 'stubbed-message'})
            self.assertEqual(self.send()['provider_message_id'], 'stubbed-message')
            stub.assert_no_pending_responses()

    def test_resend_selection_does_not_call_ses(self):
        with patch.object(delivery, 'NEWSLETTER_EMAIL_PROVIDER', 'resend'):
            self.assertEqual(self.send()['provider'], 'resend')
        self.resend.assert_called_once()
        self.client.send_email.assert_not_called()

    def test_no_provider_fallback_on_throttling(self):
        self.client.send_email.side_effect = aws_error('TooManyRequestsException', 'Rate exceeded', 429)
        with patch.object(delivery.time, 'sleep') as sleep:
            result = self.send()
        self.assertEqual(self.client.send_email.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2])
        self.assertTrue(result['stop'])
        self.resend.assert_not_called()

    def test_throttling_can_recover(self):
        self.client.send_email.side_effect = [aws_error('TooManyRequestsException'), {'MessageId': 'recovered'}]
        with patch.object(delivery.time, 'sleep'):
            self.assertEqual(self.send()['provider_message_id'], 'recovered')

    def test_daily_quota_and_permissions_stop_without_exposing_provider_text(self):
        for code, message in (('TooManyRequestsException', 'Daily message quota exceeded reader@example.test'),
                              ('AccessDeniedException', 'secret AWS credential'),
                              ('AccountSuspendedException', 'Account disabled')):
            with self.subTest(code=code):
                self.client.send_email.reset_mock()
                self.client.send_email.side_effect = aws_error(code, message)
                result = self.send()
                self.assertTrue(result['stop'])
                self.assertNotIn(message, result['message'])
                self.assertEqual(self.client.send_email.call_count, 1)
                self.resend.assert_not_called()

    def test_timeout_and_server_error_are_not_retried(self):
        for error in (ReadTimeoutError(endpoint_url='https://email.us-east-1.amazonaws.com'),
                      aws_error('InternalServiceError', status=500)):
            with self.subTest(error=type(error).__name__):
                self.client.send_email.reset_mock()
                self.client.send_email.side_effect = error
                result = self.send()
                self.assertEqual(result['code'], 'delivery_unknown')
                self.assertTrue(result['stop'])
                self.assertEqual(self.client.send_email.call_count, 1)

    def test_missing_credentials_configuration_and_rejected_recipient(self):
        with patch.object(delivery, 'SES_CONFIGURATION_SET', ''):
            self.assertTrue(self.send()['stop'])
            self.client.send_email.assert_not_called()
        with patch.object(delivery, 'ses_client', side_effect=NoCredentialsError()):
            self.assertEqual(self.send()['code'], 'credentials_error')
        self.client.send_email.side_effect = aws_error('MessageRejected')
        self.assertFalse(self.send()['stop'])
        self.client.send_email.side_effect = aws_error('MessageRejected', 'Email address is not verified in this region')
        self.assertTrue(self.send()['stop'])

    def test_unknown_provider_and_missing_message_id_do_not_fallback(self):
        with patch.object(delivery, 'NEWSLETTER_EMAIL_PROVIDER', 'typo'):
            self.assertEqual(self.send()['code'], 'configuration_error')
        self.client.send_email.return_value = {}
        self.assertEqual(self.send()['code'], 'delivery_unknown')
        self.resend.assert_not_called()

    def test_transactional_sender_still_uses_resend_when_newsletters_use_ses(self):
        with patch('emails.requests.post', return_value=fixtures.response()) as post:
            self.assertEqual(fixtures.emails.send_email_detailed('reader@example.test', 'Confirm', 'Body')['outcome'], 'accepted')
            self.assertEqual(post.call_args.args[0], 'https://api.resend.com/emails')
        self.client.send_email.assert_not_called()


class NewsletterTrackingTests(unittest.TestCase):
    def setUp(self):
        fixtures.db.init_newsletter_sends_table()
        conn = fixtures.db.get_db()
        conn.execute('DELETE FROM newsletter_sends')
        conn.commit()
        conn.close()

    def claim(self):
        return fixtures.db.claim_newsletter_send(123, 'South Asia', '2026-12-11', 'ses')

    def test_repeat_migration_and_interrupted_submission_hold(self):
        fixtures.db.init_newsletter_sends_table()
        self.assertIsNotNone(self.claim())
        self.assertIsNone(self.claim())

    def test_migration_preserves_legacy_send_records(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(fixtures.db, 'DB_PATH', tmp + '/legacy.db'):
            conn = sqlite3.connect(tmp + '/legacy.db')
            conn.execute('CREATE TABLE newsletter_sends (id INTEGER PRIMARY KEY, subscriber_id INTEGER, '
                         'region TEXT, date TEXT, sent_at INTEGER, status TEXT, error_message TEXT)')
            conn.execute("INSERT INTO newsletter_sends VALUES (1,123,'South Asia','2026-12-11',1,'sent',NULL)")
            conn.commit()
            conn.close()
            fixtures.db.init_newsletter_sends_table()
            fixtures.db.init_newsletter_sends_table()
            self.assertIsNone(self.claim())
            conn = fixtures.db.get_db()
            row = conn.execute('SELECT * FROM newsletter_sends').fetchone()
            conn.close()
            self.assertEqual(row['id'], 1)
            self.assertEqual(row['status'], 'sent')
            self.assertIsNone(row['provider_message_id'])

    def test_accepted_and_uncertain_attempts_are_not_replayed(self):
        for code, outcome in (('accepted', 'accepted'), ('delivery_unknown', 'failed')):
            with self.subTest(code=code):
                self.setUp()
                attempt = self.claim()
                fixtures.db.finish_newsletter_send(attempt, dict(outcome=outcome, code=code,
                    message='Sanitized reason', provider_message_id='message-123'))
                self.assertIsNone(self.claim())
                conn = fixtures.db.get_db()
                row = conn.execute('SELECT * FROM newsletter_sends WHERE id=?', (attempt,)).fetchone()
                conn.close()
                self.assertEqual(row['provider'], 'ses')
                self.assertEqual(row['provider_message_id'], 'message-123')
                self.assertEqual(row['status'], 'sent' if outcome == 'accepted' else 'failed')

    def test_explicit_quota_rejection_can_be_retried_later(self):
        attempt = self.claim()
        fixtures.db.finish_newsletter_send(attempt, dict(outcome='failed', code='daily_quota_exceeded', message='Quota exhausted'))
        self.assertIsNotNone(self.claim())

    def test_pipeline_persists_failure_before_stopping_and_holds_unknown(self):
        failure = dict(outcome='failed', code='delivery_unknown', message='Review delivery.', stop=True)
        with patch.object(pipeline, 'send_newsletter', return_value=failure) as send:
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, 'Review delivery'):
                    pipeline.deliver_newsletter(123, 'South Asia', '2026-12-11', 'reader@example.test', 'Edition', '<p>Body</p>', 'https://example.test/unsubscribe?token=123')
                self.assertFalse(pipeline.deliver_newsletter(123, 'South Asia', '2026-12-11', 'reader@example.test', 'Edition', '<p>Body</p>', 'https://example.test/unsubscribe?token=123'))
            send.assert_called_once()
            self.assertEqual(send.call_args.kwargs['headers']['List-Unsubscribe'], '<https://example.test/unsubscribe?token=123>')

    def test_legacy_sent_record_also_blocks_replay(self):
        fixtures.db.log_newsletter_send(123, 'South Asia', '2026-12-11')
        self.assertIsNone(self.claim())

    def test_concurrent_workers_reserve_only_one_submission(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = list(workers.map(lambda _: self.claim(), range(2)))
        self.assertEqual(sum(attempt is not None for attempt in attempts), 1)


class SESClientConfigurationTests(unittest.TestCase):
    def test_sdk_uses_region_bounded_timeouts_and_no_implicit_send_retries(self):
        SES_CLIENT_FACTORY.cache_clear()
        self.addCleanup(SES_CLIENT_FACTORY.cache_clear)
        with patch('boto3.client') as factory:
            SES_CLIENT_FACTORY()
        options = factory.call_args.kwargs
        self.assertEqual(options['region_name'], delivery.SES_REGION)
        self.assertEqual(options['config'].retries['total_max_attempts'], 1)
        self.assertEqual(options['config'].connect_timeout, 3)
        self.assertEqual(options['config'].read_timeout, 10)


class SESPreflightTests(unittest.TestCase):
    def client(self):
        client = Mock()
        client.get_account.return_value = dict(ProductionAccessEnabled=True, SendingEnabled=True,
            SuppressionAttributes={'SuppressedReasons': ['BOUNCE', 'COMPLAINT']},
            SendQuota=dict(Max24HourSend=10000, SentLast24Hours=10, MaxSendRate=5))
        client.get_email_identity.return_value = dict(VerifiedForSendingStatus=True, DkimAttributes={'Status': 'SUCCESS'})
        client.get_configuration_set_event_destinations.return_value = {'EventDestinations': [
            dict(Enabled=True, SnsDestination={'TopicArn': 'arn:aws:sns:us-east-1:123:feedback'}, MatchingEventTypes=['BOUNCE','COMPLAINT'])]}
        return client

    def test_preflight_checks_production_quota_suppression_and_feedback(self):
        client = self.client()
        checks, _ = ses_preflight.inspect(client, 'example.test', 'test-newsletters')
        self.assertTrue(all(checks.values()))
        client.get_account.return_value.update(ProductionAccessEnabled=False,
            SendQuota=dict(Max24HourSend=200, SentLast24Hours=200, MaxSendRate=1))
        client.get_configuration_set_event_destinations.return_value = {'EventDestinations': []}
        checks, _ = ses_preflight.inspect(client, 'example.test', 'test-newsletters')
        self.assertFalse(checks['Production access'])
        self.assertFalse(checks['Daily quota available'])
        self.assertFalse(checks['Enabled SNS bounce and complaint destination'])

    def test_default_cli_is_read_only_and_explicit_test_is_gated(self):
        with patch.object(ses_preflight, 'SES_CONFIGURATION_SET', 'test-newsletters'), \
             patch.object(ses_preflight, 'ses_client', return_value=self.client()), \
             patch.object(ses_preflight, 'send_newsletter') as send, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ses_preflight.main([]), 0)
            send.assert_not_called()
            with patch.object(ses_preflight, 'NEWSLETTER_EMAIL_PROVIDER', 'ses'):
                send.return_value = {'outcome': 'accepted', 'message': 'Accepted', 'provider_message_id': 'test-id'}
                self.assertEqual(ses_preflight.main(['--send-test', 'test@example.test']), 0)
                send.assert_called_once()

    def test_explicit_test_does_not_send_when_preflight_fails(self):
        client = self.client()
        client.get_account.return_value['ProductionAccessEnabled'] = False
        with patch.object(ses_preflight, 'SES_CONFIGURATION_SET', 'test-newsletters'), \
             patch.object(ses_preflight, 'ses_client', return_value=client), \
             patch.object(ses_preflight, 'send_newsletter') as send, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ses_preflight.main(['--send-test', 'test@example.test']), 1)
            send.assert_not_called()
