#!/usr/bin/env python3
"""Local shadow-mode test runner for the tech-relevance classifier.

What it does:
  1. Reads active sources from a local SQLite database (read-only).
  2. Fetches raw entries within each configured source limit.
  3. Preserves all source occurrences, including invalid/old/content exclusions.
  4. Classifies valid candidates with verified free access or records fallback.
  5. Writes a review CSV and summary JSON under tools/.classifier/.

It never sends email, never writes to the database, and never drops articles:
this is shadow mode, so every decision is recorded as "would reject/keep".

Usage:
    python3 tools/run_classifier_test.py --limit 10
    python3 tools/run_classifier_test.py --limit 150
    python3 tools/run_classifier_test.py --source "The Verge" --limit 20
    python3 tools/run_classifier_test.py --input articles.json
    python3 tools/run_classifier_test.py --mock --limit 20
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import uuid
import shutil
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(TOOLS_DIR))

from topic_classifier import (  # noqa: E402
    ClassifierConfig,
    Decision,
    RunStats,
    TopicClassifier,
    load_api_key,
    url_hash,
)
from article_filter import runtime_config


# ── Input ─────────────────────────────────────────────────────────────


def load_sources(db_path: Path, include_active_test: bool = True,
                 only: list[str] | None = None) -> list[dict]:
    """Read active sources from the local DB without modifying it."""
    uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT name, url, source_type, fetch_limit
            FROM newsletter_sources
            WHERE status = 'active'
            ORDER BY name
            """
        ).fetchall()
    finally:
        conn.close()

    wanted = {s.lower() for s in only} if only else None
    sources = []
    for row in rows:
        name = row["name"]
        if name == "ActiveTest" and not include_active_test:
            continue
        if wanted and name.lower() not in wanted:
            continue
        sources.append(dict(row))
    return sources


def load_articles_file(path: Path) -> list[dict]:
    """Load candidates from a JSON or CSV file instead of fetching feeds."""
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("articles") or []
        rows = data
    else:
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))

    articles = []
    for row in rows:
        articles.append({
            "title": (row.get("title") or "").strip(),
            "url": (row.get("url") or "").strip(),
            "source": (row.get("source") or "input").strip(),
            "summary": (row.get("summary") or "").strip(),
        })
    return articles


def fetch_all(sources: list[dict], max_age_hours: float = 24) -> tuple[OrderedDict, dict]:
    """Fetch each source using the pipeline's own fetch functions."""
    try:
        import pipeline  # imported lazily so --input/--mock need no env setup
    except Exception as exc:  # pragma: no cover - environment problem
        raise SystemExit(
            f"Could not import pipeline.py ({type(exc).__name__}). Run this from the repo root "
            "with the project .env present."
        )

    per_source: OrderedDict[str, list[dict]] = OrderedDict()
    source_meta: dict[str, dict] = {}

    for src in sources:
        name = src["name"]
        limit = int(src.get("fetch_limit") or 10)
        print(f"\n── {name} (limit {limit}) ──")
        try:
            if src.get("source_type") == "hn":
                articles, meta = pipeline.fetch_hn(limit=limit, raw=True, with_meta=True)
            else:
                articles, meta = pipeline._fetch_feed(
                    src["url"], name, limit=limit,
                    max_age_hours=max_age_hours, print_notes=True, raw=True,
                )
                meta = dict(meta)
        except Exception as exc:
            articles, meta = [], {"kind": "exception", "error": type(exc).__name__}
        meta.update(count=len(articles), url=src.get("url", ""), source_type=src.get("source_type"), fetch_limit=limit)
        per_source[name] = articles
        source_meta[name] = meta

    return per_source, source_meta


def interleave(per_source: OrderedDict, limit: int) -> list[dict]:
    """Round-robin across sources, mirroring the pipeline's fairness."""
    queues = {name: list(items) for name, items in per_source.items()}
    picked: list[dict] = []
    while len(picked) < limit and any(queues.values()):
        for name in list(queues):
            if not queues[name]:
                continue
            picked.append(queues[name].pop(0))
            if len(picked) >= limit:
                break
    return picked


def dedupe(articles: list[dict]) -> list[dict]:
    """Drop duplicate URLs, keeping the first occurrence."""
    seen = set()
    unique = []
    for article in articles:
        url = (article.get("url") or "").strip()
        if not url:
            continue
        key = url_hash(url)
        if key in seen:
            continue
        seen.add(key)
        unique.append(article)
    return unique


# ── Mock classifier (plumbing test only) ──────────────────────────────


class MockClassifier:
    """Deterministic stand-in so the runner can be tested without a key."""

    NON_TECH_HINTS = (
        "election", "football", "cricket", "movie", "celebrity", "weather",
        "stock market", "real estate", "music festival", "box office",
    )

    def __init__(self) -> None:
        self.stats = RunStats()

    def classify(self, article: dict) -> Decision:
        self.stats.articles += 1
        title = (article.get("title") or "").strip()
        url = (article.get("url") or "").strip()
        source = (article.get("source") or "").strip()
        lowered = title.lower()
        if any(hint in lowered for hint in self.NON_TECH_HINTS):
            self.stats.rejected += 1
            return Decision(
                url=url, title=title, source=source,
                noul=0.05, confidence=0.95, verdict="reject",
            )
        self.stats.kept += 1
        return Decision(
            url=url, title=title, source=source,
            noul=0.92, confidence=0.92, verdict="keep",
        )

    def close(self) -> None:
        return None


# ── Reporting ─────────────────────────────────────────────────────────


def write_reports(out_dir: Path, decisions: list[Decision], stats: RunStats,
                  config: ClassifierConfig, source_meta: dict,
                  fetched_counts: dict, started: float, articles=None) -> tuple[Path, Path, Path]:
    root = out_dir
    root.mkdir(parents=True, exist_ok=True)
    run_id = f"shadow-{time.time_ns()}-{uuid.uuid4().hex}"
    final_dir = root / run_id
    out_dir = root / ("." + run_id + ".tmp")
    out_dir.mkdir()

    csv_path = out_dir / "report.csv"
    fieldnames = [
        "source", "title", "url", "noul", "confidence", "verdict",
        "cached", "error", "model", "prompt_version",
        "attempts", "input_tokens", "elapsed_seconds",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for decision in decisions:
            writer.writerow({key: ("'" + value if isinstance(value, str) and value.startswith(('=', '+', '-', '@', '\t', '\r')) else value)
                             for key, value in decision.to_row().items()})

    # Review order: rejects first, then uncertain, then fallbacks, then the
    # lowest-confidence keeps. This makes false positives/negatives easy to spot.
    priority = {"reject": 0, "uncertain": 1, "fallback": 2, "keep": 3}
    review_rows = sorted(
        decisions,
        key=lambda d: (priority.get(d.verdict, 9), d.noul if d.noul is not None else 1.0),
    )
    review_path = out_dir / "review.csv"
    with review_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for decision in review_rows:
            writer.writerow({key: ("'" + value if isinstance(value, str) and value.startswith(('=', '+', '-', '@', '\t', '\r')) else value)
                             for key, value in decision.to_row().items()})

    per_source = {}
    for name, meta in source_meta.items():
        rows = [d for d in decisions if d.source == name]
        per_source[name] = {
            "kind": meta.get("kind"),
            "http_status": meta.get("http_status"),
            "fetched": fetched_counts.get(name, 0),
            "kept": sum(1 for d in rows if d.verdict == "keep"),
            "rejected": sum(1 for d in rows if d.verdict == "reject"),
            "uncertain": sum(1 for d in rows if d.verdict == "uncertain"),
            "fallback": sum(1 for d in rows if d.verdict == "fallback"),
            "error": meta.get("error"),
        }

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": round(time.time() - started, 2),
        "shadow_mode": True,
        "notes": (
            "Shadow mode: no articles were dropped. No emails were sent. "
            "No production database was written."
        ),
        "config": config.public_dict(),
        "stats": stats.as_dict(),
        "sources": per_source,
        "rejected": [
            {"source": d.source, "title": d.title, "url": d.url,
             "noul": d.noul, "confidence": d.confidence}
            for d in decisions if d.verdict == "reject"
        ],
        "uncertain": [
            {"source": d.source, "title": d.title, "url": d.url,
             "noul": d.noul, "confidence": d.confidence}
            for d in decisions if d.verdict == "uncertain"
        ],
    }
    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if articles is not None:
        (out_dir / 'candidates.json').write_text(json.dumps(articles, indent=2, ensure_ascii=False), encoding='utf-8')
        packet = {'reviewer': '', 'source_snapshot': [dict(name=name, url=meta.get('url',''),
                  source_type=meta.get('source_type'), fetch_limit=meta.get('fetch_limit')) for name,meta in source_meta.items()],
                  'unavailable_sources': [{'source':name,'reason':meta.get('kind','unknown')}
                       for name,meta in source_meta.items() if not fetched_counts.get(name)],
                  'articles': [dict(title=a.get('title',''), url=a.get('url',''), summary=a.get('summary',''),
                                   source=a.get('source',''), label=None)
                               for a in articles if a.get('title') and a.get('url')]}
        (out_dir / 'review-packet.json').write_text(json.dumps(packet, indent=2, ensure_ascii=False), encoding='utf-8')
    out_dir.replace(final_dir)
    for old in root.glob('shadow-*'):
        if old.is_dir() and old.stat().st_mtime < time.time()-30*86400:
            shutil.rmtree(old)
    return final_dir / csv_path.name, final_dir / review_path.name, final_dir / summary_path.name


def print_summary(decisions: list[Decision], stats: RunStats,
                  csv_path: Path, review_path: Path, summary_path: Path) -> None:
    print(f"\n{'=' * 70}")
    print("SHADOW-MODE RESULT (nothing was dropped, no email sent)")
    print(f"{'=' * 70}")
    print(f"Articles classified : {stats.articles}")
    print(f"  would keep        : {stats.kept}")
    print(f"  would reject      : {stats.rejected}")
    print(f"  uncertain (keep)  : {stats.uncertain}")
    print(f"  fallback (keep)   : {stats.fallbacks}")
    print(f"API calls           : {stats.api_calls}")
    print(f"Cache hits          : {stats.cache_hits}")
    print(f"Retries             : {stats.retries}")
    print(f"Failures            : {stats.failures}")
    print(f"Circuit trips       : {stats.circuit_trips}")

    rejected = [d for d in decisions if d.verdict == "reject"]
    if rejected:
        print(f"\nWould reject ({len(rejected)}):")
        for d in rejected[:40]:
            print(f"  {d.noul:.3f}  [{d.source}] {d.title[:90]}")
        if len(rejected) > 40:
            print(f"  ... {len(rejected) - 40} more in the CSV")

    uncertain = [d for d in decisions if d.verdict == "uncertain"]
    if uncertain:
        print(f"\nUncertain, kept for review ({len(uncertain)}):")
        for d in uncertain[:20]:
            print(f"  {d.noul:.3f}  [{d.source}] {d.title[:90]}")

    fallbacks = [d for d in decisions if d.verdict == "fallback"]
    if fallbacks:
        reasons = {}
        for d in fallbacks:
            reasons[d.error or "unknown"] = reasons.get(d.error or "unknown", 0) + 1
        print(f"\nFallback reasons: {reasons}")

    print(f"\nCSV    : {csv_path}")
    print(f"Review : {review_path}")
    print(f"Summary: {summary_path}")


# ── Main ──────────────────────────────────────────────────────────────


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    defaults = runtime_config()
    parser = argparse.ArgumentParser(
        description="Local shadow-mode test for the Gemini tech-relevance classifier."
    )
    parser.add_argument(
        "--db", default=str(BASE_DIR / "subscribers.local.db"),
        help="Local SQLite database (read-only). Default: subscribers.local.db",
    )
    parser.add_argument(
        "--limit", type=int, default=150,
        help="Compatibility option; every configured fetched occurrence is now reported",
    )
    parser.add_argument(
        "--source", action="append", default=None,
        help="Only use this source (repeatable).",
    )
    parser.add_argument(
        "--input", type=Path, default=None,
        help="Read candidates from a JSON/CSV file instead of fetching feeds.",
    )
    parser.add_argument(
        "--mock", action="store_true",
        help="Use a deterministic mock classifier (no API calls).",
    )
    parser.add_argument(
        "--out", type=Path, default=TOOLS_DIR / ".classifier",
        help="Report directory. Default: tools/.classifier",
    )
    parser.add_argument(
        "--include-active-test", action="store_true",
        help="Include the dummy ActiveTest source.",
    )
    parser.add_argument(
        "--no-cache", action="store_true",
        help="Disable the decision cache (fresh API call for every article).",
    )
    parser.add_argument("--timeout", type=float, default=defaults.timeout)
    parser.add_argument("--min-interval", type=float, default=defaults.min_interval)
    parser.add_argument("--reject-threshold", type=float, default=defaults.reject_threshold)
    parser.add_argument("--keep-threshold", type=float, default=defaults.keep_threshold)
    parser.add_argument("--run-cap", type=int, default=defaults.run_cap)
    parser.add_argument("--daily-cap", type=int, default=defaults.daily_cap)
    parser.add_argument("--max-attempts", type=int, default=defaults.max_attempts)
    parser.add_argument("--group-size",type=int,choices=(1,5,10),default=defaults.group_size)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    started = time.time()

    if args.input:
        articles = load_articles_file(args.input)
        per_source = OrderedDict()
        for article in articles:
            per_source.setdefault(article["source"], []).append(article)
        source_meta = {
            name: {"kind": "input", "count": len(items)}
            for name, items in per_source.items()
        }
        print(f"Loaded {len(articles)} candidate(s) from {args.input}")
    else:
        sources = load_sources(
            Path(args.db), include_active_test=True,
            only=args.source,
        )
        if not sources:
            print("No active sources matched. Check --db / --source.", file=sys.stderr)
            return 2
        print(f"Active sources: {len(sources)}")
        per_source, source_meta = fetch_all(sources)

    fetched_counts = {name: len(items) for name, items in per_source.items()}
    candidates = interleave(per_source, sum(len(items) for items in per_source.values()))
    print(f"\nRaw candidate occurrences: {len(candidates)}")

    if not candidates:
        print("No candidates to classify.", file=sys.stderr)
        return 1

    shared = runtime_config()
    config = ClassifierConfig(
        api_key="" if args.mock else load_api_key(),
        free_access_verified=shared.free_access_verified,
        rpm=shared.rpm, tpm=shared.tpm,
        cache_path=shared.cache_path,
        group_size=args.group_size,
        daily_cap=args.daily_cap,
        run_cap=args.run_cap,
        reject_threshold=args.reject_threshold,
        keep_threshold=args.keep_threshold,
        max_attempts=args.max_attempts,
        timeout=args.timeout,
        min_interval=args.min_interval,
        use_cache=not args.no_cache,
    )

    if args.mock:
        classifier = MockClassifier()
        print("Using MOCK classifier (no API calls).")
    else:
        if not config.api_key:
            print(
                "WARNING: GEMINI_API_KEY not found. Every article will fall back "
                "to keep; this only tests fail-open behavior.",
                file=sys.stderr,
            )
        classifier = TopicClassifier(config)
        print(
            f"Classifier: {config.public_dict()['model']} "
            f"(reject <= {args.reject_threshold}, keep >= {args.keep_threshold})"
        )

    decisions: list[Decision] = []
    try:
        decisions = ([classifier.classify(a) for a in candidates] if args.mock else classifier.classify_many(candidates))
        for index, (article, decision) in enumerate(zip(candidates, decisions), 1):
            label = decision.verdict
            if decision.cached:
                label += " (cache)"
            print(
                f"[{index:>3}/{len(candidates)}] {label:<16} "
                f"noul={decision.noul if decision.noul is not None else '-':<6} "
                f"{article.get('source', '')[:18]:<18} {article.get('title', '')[:70]}"
            )
    finally:
        classifier.close()

    csv_path, review_path, summary_path = write_reports(
        args.out, decisions, classifier.stats, config,
        source_meta, fetched_counts, started, articles=candidates,
    )
    print_summary(decisions, classifier.stats, csv_path, review_path, summary_path)
    print(f"Review candidates: {summary_path.parent / 'review-packet.json'}")
    unavailable = any(d.verdict == 'fallback' and d.error not in ('missing_title', 'missing_url') for d in decisions)
    return 0 if args.mock or not unavailable else 2


if __name__ == "__main__":
    raise SystemExit(main())
