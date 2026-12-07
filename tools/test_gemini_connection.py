"""No real networking: check boundary diagnosis and authentication reporting."""
import errno
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_gemini_connection import check_connection, decision_smoke
from topic_classifier import ClassifierConfig
from test_topic_classifier import FakeSession, ok
import tempfile


class TestConnectionCheck(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()

    def check_http(self, status):
        self.client.get.return_value.status_code = status
        with patch('check_gemini_connection.socket.socket'), patch('check_gemini_connection.socket.getaddrinfo'):
            return check_connection('private-test-key', self.client)

    def test_permission_failure_prevents_dns_and_request(self):
        with patch('check_gemini_connection.socket.socket', side_effect=PermissionError(errno.EPERM, 'blocked')), \
             patch('check_gemini_connection.socket.getaddrinfo') as resolve:
            result = check_connection('private-test-key', self.client)
        self.assertEqual(result['status'], 'network_permission_denied')
        resolve.assert_not_called()
        self.client.get.assert_not_called()

    def test_dns_failure_is_distinct_from_key_rejection(self):
        with patch('check_gemini_connection.socket.socket'), \
             patch('check_gemini_connection.socket.getaddrinfo', side_effect=socket.gaierror(-3, 'failed')):
            result = check_connection('private-test-key', self.client)
        self.assertEqual(result['status'], 'dns_failed')
        self.assertEqual(result['key_validity'], 'unverified')
        self.client.get.assert_not_called()

    def test_accepted_authentication_does_not_claim_free_tier(self):
        result = self.check_http(200)
        self.assertEqual(result['status'], 'authenticated')
        self.assertEqual(result['classification_calls'], 0)
        self.assertNotIn('private-test-key', json.dumps(result))
        self.assertEqual(self.client.get.call_args.kwargs['params'], {'pageSize': 1})
        self.assertFalse(self.client.get.call_args.kwargs['allow_redirects'])
        self.client.post.assert_not_called()

    def test_rejected_and_rate_limited_are_distinct(self):
        self.assertEqual(self.check_http(403)['status'], 'request_rejected')
        self.assertEqual(self.check_http(429)['status'], 'rate_limited')

    def test_exception_text_and_provider_body_are_not_exposed(self):
        for error, expected in [(requests.ConnectionError('private-test-key'), 'connection_failed'),
                                (requests.Timeout('private-test-key'), 'timed_out'),
                                (requests.exceptions.SSLError('private-test-key'), 'tls_failed')]:
            self.client.get.side_effect = error
            with patch('check_gemini_connection.socket.socket'), patch('check_gemini_connection.socket.getaddrinfo'):
                result = check_connection('private-test-key', self.client)
            self.assertEqual(result['status'], expected)
            self.assertNotIn('private-test-key', json.dumps(result))
        self.client.get.side_effect = None
        self.client.get.return_value.text = 'private-test-key'
        self.assertNotIn('private-test-key', json.dumps(self.check_http(403)))


class TestDecisionSmoke(unittest.TestCase):
    def test_verified_smoke_is_bounded_and_does_not_write_decision_cache(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'cache.db'
            cfg = ClassifierConfig(api_key='fake', free_access_verified=True, cache_path=path,
                                   session=FakeSession([ok(.9), ok(.05)]), min_interval=0)
            result = decision_smoke(cfg)
            self.assertEqual(result['status'], 'decision_smoke_passed')
            self.assertEqual(result['classification_calls'], 2)
            self.assertFalse(result['accuracy_validated'])
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM decisions_v2').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM reservations').fetchone()[0], 2)

    def test_unverified_access_never_initializes_remote_client(self):
        factory = MagicMock()
        result = decision_smoke(ClassifierConfig(api_key='fake'), factory)
        self.assertEqual(result['status'], 'free_access_unverified')
        factory.assert_not_called()


if __name__ == '__main__':
    unittest.main()
