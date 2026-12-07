#!/usr/bin/env python3
"""Unit tests for the local Gemini Decision 1 topic classifier.

Run with:
    python3 tools/test_topic_classifier.py -v

All tests use a fake HTTP session; no API key or network access is required.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from topic_classifier import (  # noqa: E402
    MODEL,
    PROMPT_VERSION,
    ClassifierConfig,
    TopicClassifier,
    normalize_url,
    url_hash,
)


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    """Minimal requests.Session stand-in that replays canned responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.headers = {}

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({
            "url": url,
            "headers": headers or {},
            "json": json,
            "timeout": timeout,
        })
        if not self.responses:
            raise AssertionError("unexpected API call: no canned response left")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok(noul: float, confidence: float | None = None) -> FakeResponse:
    if confidence is None:
        confidence = max(noul, 1.0 - noul)
    return FakeResponse(200, {
        "answers": {
            "is_tech": {
                "type": "noul",
                "noul": noul,
                "confidence": confidence,
            }
        },
        "usage": {"total_input_tokens": 100, "total_output_tokens": 0},
    })


def article(url: str = "https://example.com/story",
            title: str = "Nvidia unveils new AI chip for data centers",
            source: str = "TechCrunch",
            summary: str = "The chip improves training performance.") -> dict:
    return {"url": url, "title": title, "source": source, "summary": summary}


class ClassifierTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sleeps: list[float] = []
        self.wall, self.mono = 1800000000.0, 100.0
        for target, getter in [('topic_classifier.time.time', lambda: self.wall),
                               ('topic_classifier.time.monotonic', lambda: self.mono)]:
            patcher = patch(target, side_effect=getter)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.wall += seconds
        self.mono += seconds

    def make(self, responses, **overrides):
        kwargs = dict(
            api_key="test-key",
            free_access_verified=True,
            cache_path=Path(self.tmp.name) / "cache.db",
            min_interval=0,
            sleep_fn=self.sleep,
            session=FakeSession(responses),
        )
        kwargs.update(overrides)
        config = ClassifierConfig(**kwargs)
        classifier = TopicClassifier(config)
        self.addCleanup(classifier.close)
        return classifier, classifier.session


class TestThresholds(ClassifierTestCase):
    def test_keep_reject_uncertain(self):
        classifier, _ = self.make([ok(0.90), ok(0.05), ok(0.30)])
        keep = classifier.classify(article("https://example.com/keep"))
        reject = classifier.classify(article("https://example.com/reject"))
        uncertain = classifier.classify(article("https://example.com/uncertain"))

        self.assertEqual(keep.verdict, "keep")
        self.assertEqual(reject.verdict, "reject")
        self.assertEqual(uncertain.verdict, "uncertain")
        self.assertTrue(reject.would_reject)
        self.assertFalse(keep.would_reject)

        self.assertEqual(classifier.stats.kept, 1)
        self.assertEqual(classifier.stats.rejected, 1)
        self.assertEqual(classifier.stats.uncertain, 1)

    def test_threshold_boundaries_are_inclusive(self):
        classifier, _ = self.make([ok(0.15), ok(0.50)])
        at_reject = classifier.classify(article("https://example.com/a"))
        at_keep = classifier.classify(article("https://example.com/b"))
        self.assertEqual(at_reject.verdict, "reject")
        self.assertEqual(at_keep.verdict, "keep")


class TestCaching(ClassifierTestCase):
    def test_second_call_is_served_from_cache(self):
        classifier, session = self.make([ok(0.90)])
        first = classifier.classify(article())
        second = classifier.classify(article())

        self.assertFalse(first.cached)
        self.assertTrue(second.cached)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(classifier.stats.cache_hits, 1)
        self.assertEqual(classifier.stats.api_calls, 1)

    def test_tracking_parameters_share_a_cache_entry(self):
        classifier, session = self.make([ok(0.90)])
        classifier.classify(article("https://example.com/story?utm_source=x"))
        cached = classifier.classify(article("https://example.com/story?fbclid=y#top"))

        self.assertTrue(cached.cached)
        self.assertEqual(len(session.calls), 1)

    def test_cache_disabled_makes_two_calls(self):
        classifier, session = self.make([ok(0.90), ok(0.90)], use_cache=False)
        classifier.classify(article())
        classifier.classify(article())
        self.assertEqual(len(session.calls), 2)


class TestUrlNormalization(unittest.TestCase):
    def test_equivalent_urls_normalize_identically(self):
        variants = [
            "https://Example.com/story/?utm_source=x&b=2&a=1#frag",
            "https://example.com/story?a=1&b=2",
            "https://example.com/story/?a=1&b=2&fbclid=abc",
            "https://example.com:443/story?a=1&b=2",
        ]
        hashes = {url_hash(url) for url in variants}
        self.assertEqual(len(hashes), 1, normalize_url(variants[0]))

    def test_different_urls_stay_different(self):
        self.assertNotEqual(
            url_hash("https://example.com/story?a=1"),
            url_hash("https://example.com/story?a=2"),
        )
        self.assertNotEqual(
            url_hash("https://example.com/a"),
            url_hash("https://example.com/b"),
        )


class TestRetries(ClassifierTestCase):
    def test_429_honors_retry_after(self):
        classifier, session = self.make([
            FakeResponse(429, {"error": {"code": "rate_limited"}}, {"Retry-After": "2"}),
            ok(0.90),
        ])
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "keep")
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(classifier.stats.retries, 1)
        self.assertTrue(any(delay >= 2 for delay in self.sleeps))

    def test_500_retries_then_succeeds(self):
        classifier, session = self.make([FakeResponse(500), FakeResponse(503), ok(0.90)])
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "keep")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(classifier.stats.retries, 2)

    def test_500_exhausts_attempts_and_fails_open(self):
        classifier, session = self.make([FakeResponse(500)] * 3, max_attempts=3)
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "fallback")
        self.assertEqual(decision.error, "http_500")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(classifier.stats.failures, 1)
        self.assertEqual(classifier.stats.fallbacks, 1)

    def test_timeout_fails_open(self):
        classifier, session = self.make(
            [requests.Timeout("slow"), requests.Timeout("slow")], max_attempts=2
        )
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "fallback")
        self.assertTrue(decision.error.startswith("network:"))
        self.assertEqual(len(session.calls), 2)

    def test_malformed_response_fails_open(self):
        classifier, _ = self.make([FakeResponse(200, {"answers": {}})], max_attempts=1)
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "fallback")
        self.assertEqual(decision.error, "malformed_response")

    def test_safety_block_is_not_retried(self):
        classifier, session = self.make([
            FakeResponse(400, {"error": {"code": "safety", "message": "blocked"}}),
        ])
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "fallback")
        self.assertEqual(decision.error, "bad_request:safety")
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(classifier.stats.retries, 0)


class TestCircuitBreaker(ClassifierTestCase):
    def test_invalid_key_disables_classifier_for_the_run(self):
        classifier, session = self.make([FakeResponse(401)], max_attempts=3)
        first = classifier.classify(article("https://example.com/1"))
        second = classifier.classify(article("https://example.com/2"))

        self.assertEqual(first.error, "auth_401")
        self.assertEqual(second.error, "auth_401")
        self.assertEqual(len(session.calls), 1)

    def test_breaker_opens_after_repeated_failures(self):
        classifier, session = self.make(
            [FakeResponse(500), FakeResponse(500)],
            max_attempts=1,
            circuit_failures=2,
            circuit_cooldown=60,
        )
        first = classifier.classify(article("https://example.com/1"))
        second = classifier.classify(article("https://example.com/2"))
        third = classifier.classify(article("https://example.com/3"))

        self.assertEqual(first.verdict, "fallback")
        self.assertEqual(second.verdict, "fallback")
        self.assertEqual(third.error, "circuit_open")
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(classifier.stats.circuit_trips, 1)


class TestCaps(ClassifierTestCase):
    def test_run_cap_fails_open_without_calling(self):
        classifier, session = self.make([ok(0.90)], run_cap=1)
        first = classifier.classify(article("https://example.com/1"))
        second = classifier.classify(article("https://example.com/2"))

        self.assertEqual(first.verdict, "keep")
        self.assertEqual(second.verdict, "fallback")
        self.assertEqual(second.error, "run_cap")
        self.assertEqual(len(session.calls), 1)

    def test_daily_cap_fails_open(self):
        classifier, session = self.make([ok(0.90)], daily_cap=1, run_cap=10)
        first = classifier.classify(article("https://example.com/1"))
        second = classifier.classify(article("https://example.com/2"))

        self.assertEqual(first.verdict, "keep")
        self.assertEqual(second.verdict, "fallback")
        self.assertEqual(second.error, "call_cap")
        self.assertEqual(len(session.calls), 1)


class TestFailOpen(ClassifierTestCase):
    def test_missing_api_key_keeps_everything(self):
        classifier, session = self.make([], api_key="")
        decision = classifier.classify(article())

        self.assertEqual(decision.verdict, "fallback")
        self.assertEqual(decision.error, "no_api_key")
        self.assertEqual(len(session.calls), 0)
        self.assertEqual(classifier.stats.fallbacks, 1)

    def test_missing_url_is_skipped(self):
        classifier, session = self.make([ok(0.90)])
        decision = classifier.classify(article(url=""))

        self.assertEqual(decision.verdict, "fallback")
        self.assertEqual(decision.error, "missing_url")
        self.assertEqual(len(session.calls), 0)


class TestPayload(ClassifierTestCase):
    def test_payload_contains_only_public_article_fields(self):
        classifier, session = self.make([ok(0.90)])
        classifier.classify(article(
            title="Nvidia unveils new AI chip",
            source="TechCrunch",
            summary="The chip improves training performance.",
        ))

        call = session.calls[0]
        payload = call["json"]
        self.assertEqual(payload["model"], MODEL)
        self.assertEqual(payload["questions"]["is_tech"]["type"], "noul")
        self.assertIn("Nvidia unveils new AI chip", payload["input"])
        self.assertNotIn("TechCrunch", payload["input"])
        self.assertIn("training performance", payload["input"])
        self.assertNotIn("@", payload["input"])
        self.assertEqual(call["headers"]["x-goog-api-key"], "test-key")
        self.assertEqual(call["url"], "https://generativelanguage.googleapis.com/v1beta/decisions")

    def test_decision_records_model_and_prompt_version(self):
        classifier, _ = self.make([ok(0.90)])
        decision = classifier.classify(article())
        self.assertEqual(decision.model, MODEL)
        self.assertEqual(decision.prompt_version, PROMPT_VERSION)


if __name__ == "__main__":
    unittest.main(verbosity=2)
