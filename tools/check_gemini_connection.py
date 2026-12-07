#!/usr/bin/env python3
"""Check Gemini authentication without generation, delivery, or settings changes.

Reads GEMINI_API_KEY through the existing loader. Prints only redacted JSON.
Run from a normal terminal when an agent environment forbids network sockets.
"""
from __future__ import annotations

import argparse
import errno
import json
from pathlib import Path
import socket
import sys

import requests

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
from topic_classifier import load_api_key

HOST = 'generativelanguage.googleapis.com'
MODELS_URL = f'https://{HOST}/v1beta/models'


def check_connection(api_key, session=None):
    result = {'endpoint': MODELS_URL, 'classification_calls': 0,
              'key_configured': bool(api_key), 'key_validity': 'unverified'}
    # Diagnose the execution boundary before treating resolver failure as bad DNS.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
            pass
    except OSError as exc:
        result.update(status='network_permission_denied' if exc.errno in (errno.EPERM, errno.EACCES)
                      else 'socket_unavailable', errno=exc.errno,
                      next_step='Run this command in a normal terminal with network access.')
        return result
    if not api_key:
        result.update(status='missing_key', next_step='Configure GEMINI_API_KEY in the local .env file.')
        return result
    try:
        socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        result.update(status='dns_failed', errno=exc.errno,
                      next_step='Check DNS and network access in the terminal running this command.')
        return result
    client = session or requests.Session()
    owns_session = session is None
    try:
        response = client.get(MODELS_URL, headers={'x-goog-api-key': api_key},
                              params={'pageSize': 1}, timeout=10, allow_redirects=False)
        result['http_status'] = response.status_code
        if response.status_code == 200:
            result.update(status='authenticated', key_validity='accepted_by_models_endpoint',
                          next_step='Verify Free project access before a separate Decision API test.')
        elif response.status_code in (400, 401, 403):
            result.update(status='request_rejected',
                          next_step='Check the key, API restrictions, and project API access in AI Studio.')
        elif response.status_code == 429:
            result.update(status='rate_limited', next_step='Wait for the project quota to recover.')
        else:
            result.update(status='unexpected_http_status', next_step='Check the Google API service status and project configuration.')
    except requests.exceptions.SSLError:
        result.update(status='tls_failed', next_step='Check certificate trust and HTTPS interception.')
    except requests.Timeout:
        result.update(status='timed_out', next_step='Check routing, firewall, and proxy connectivity.')
    except requests.RequestException:
        # Exception text and provider response bodies can contain secrets.
        result.update(status='connection_failed', next_step='Check routing, firewall, and proxy connectivity.')
    finally:
        if owns_session:
            client.close()
    return result


def decision_smoke(config=None, classifier_factory=None):
    from article_filter import runtime_config
    from topic_classifier import MODEL, TopicClassifier
    cfg = config or runtime_config()
    if not cfg.free_access_verified:
        return {'status': 'free_access_unverified', 'classification_calls': 0}
    if not cfg.api_key:
        return {'status': 'missing_key', 'classification_calls': 0}
    # Share reservations with web/cron; do not read or write classification cache.
    cfg.use_cache = False
    cfg.run_cap = 2
    cfg.max_attempts = 1
    cfg.timeout = 10
    cfg.budget_seconds = 30
    samples = [
        {'title': 'Python compiler adds a new debugger', 'summary': 'New developer tooling improves software debugging.',
         'url': 'https://example.test/gemini-smoke/tech', 'source': 'Local smoke fixture'},
        {'title': 'Local football team wins league final', 'summary': 'A match report covers the final score and player interviews.',
         'url': 'https://example.test/gemini-smoke/sport', 'source': 'Local smoke fixture'},
    ]
    classifier = (classifier_factory or TopicClassifier)(cfg)
    try:
        decisions = classifier.classify_many(samples)
        valid = all(d.noul is not None for d in decisions)
        actions_match = valid and decisions[0].verdict == 'keep' and decisions[1].would_reject
        return {'status': 'decision_smoke_passed' if actions_match else 'decision_smoke_incomplete',
                'model': MODEL, 'classification_calls': classifier.stats.api_calls,
                'input_tokens': classifier.stats.input_tokens, 'expected_actions_match': actions_match,
                'decisions': [d.to_row() for d in decisions],
                'accuracy_validated': False, 'note': 'Two fixtures verify smoke behavior, not held-out accuracy.'}
    finally:
        classifier.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--decision-smoke', action='store_true',
                        help='After authentication, make at most two model attempts using verified Free access')
    parser.add_argument('--output', type=Path, help='Save redacted JSON for local review')
    args = parser.parse_args()
    result = check_connection(load_api_key())
    if args.decision_smoke and result['status'] == 'authenticated':
        result['decision_test'] = decision_smoke()
        result['classification_calls'] = result['decision_test']['classification_calls']
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))
    passed = result['status'] == 'authenticated'
    if args.decision_smoke:
        passed = passed and result.get('decision_test', {}).get('status') == 'decision_smoke_passed'
    return 0 if passed else 2


if __name__ == '__main__':
    raise SystemExit(main())
