"""Classify the source snapshot once, then select independently of subscribers."""
import csv
import io
import json
import os
import sqlite3
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path

from tools.topic_classifier import ClassifierConfig, TopicClassifier, input_key, load_api_key, load_classifier_setting

MODES = ('off', 'review', 'filter')


def storage_root():
    return Path(load_classifier_setting('CLASSIFIER_DIR', str(Path(__file__).parent / 'tools' / '.classifier')))


def runtime_config():
    def number(name, default):
        try:
            return max(1, int(load_classifier_setting(name, default)))
        except ValueError:
            return default
    return ClassifierConfig(api_key=load_api_key(), cache_path=storage_root() / 'cache.db',
        free_access_verified=load_classifier_setting('GEMINI_FREE_ACCESS_VERIFIED') == '1',
        daily_cap=number('GEMINI_DAILY_CAP', 9000), rpm=number('GEMINI_RPM', 180),
        tpm=number('GEMINI_TPM', 45000), group_size=number('GEMINI_GROUP_SIZE', 1))


def write_report(report):
    """Only completed, uniquely named JSON files are visible to readers."""
    root = storage_root() / 'reports'
    temporary = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        temporary = root / (report['run_id'] + '.tmp')
        temporary.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        temporary.replace(root / (report['run_id'] + '.json'))
        for path in root.glob('*.json'):
            if path.stat().st_mtime < time.time()-30*86400:
                path.unlink(missing_ok=True)
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if temporary:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def latest_report():
    try:
        paths = sorted((storage_root() / 'reports').glob('*.json'), reverse=True)
        for path in paths:
            if path.stat().st_mtime < time.time()-30*86400:
                continue
            try:
                report = json.loads(path.read_text(encoding='utf-8'))
                if (isinstance(report, dict) and isinstance(report.get('run_id'), str)
                    and isinstance(report.get('sources'), list) and isinstance(report.get('articles'), list)
                    and isinstance(report.get('coverage'), (int, float))
                    and all(isinstance(row, dict) for row in report['sources'] + report['articles'])):
                    return report
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return None


def status(mode='off'):
    report = latest_report()
    last_success = None
    try:
        conn = sqlite3.connect(f'file:{storage_root() / "cache.db"}?mode=ro', uri=True, timeout=.1)
        try:
            row = conn.execute("SELECT value FROM shared_state WHERE key='last_success'").fetchone()
            last_success = row[0] if row else None
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return {'mode': mode, 'key_configured': bool(load_api_key()),
            'free_access_verified': load_classifier_setting('GEMINI_FREE_ACCESS_VERIFIED') == '1',
            'last_success': last_success, 'latest_run': report}


def report_csv(report):
    stream = io.StringIO(newline='')
    fields = ['record_type', 'source', 'fetch_status', 'article_count', 'classified_count',
              'unavailable_count', 'gemini_rejections', 'selected_count', 'id', 'title', 'url',
              'noul', 'confidence', 'result', 'action', 'cached', 'error', 'exclusions',
              'selection_action', 'attempts', 'input_tokens', 'elapsed_seconds']
    writer = csv.DictWriter(stream, fields, extrasaction='ignore')
    writer.writeheader()
    def safe(row):
        # Prevent spreadsheet formula interpretation of untrusted feed text.
        return {k: ("'"+str(v) if str(v).startswith(('=', '+', '-', '@', '\t', '\r')) else v)
                for k,v in row.items()}
    for src in report['sources']:
        writer.writerow(safe(dict(src, record_type='source')))
    for article in report['articles']:
        writer.writerow(safe(dict(article, record_type='article', exclusions=';'.join(article['exclusions']))))
    return stream.getvalue()


def prepare_articles(sources, get_setting, get_flags, fetch, run_kind='newsletter', classifier_factory=None):
    started = time.monotonic()
    mode = get_setting('gemini_mode') or 'off'
    if mode not in MODES:
        mode = 'off'
    snapshot = [dict(s) for s in sources]
    report = {'run_id': f'{time.time_ns():020d}-{uuid.uuid4().hex}', 'kind': run_kind,
              'mode': mode, 'created_at': time.time(), 'sources': [], 'articles': [], 'requests': []}
    all_articles = []
    for src in snapshot:
        try:
            articles, meta = fetch(src)
            articles = articles[:src.get('fetch_limit') or 10]
        except Exception as exc:
            articles, meta = [], {'kind': 'exception', 'error': type(exc).__name__}
        report['sources'].append({'source': src['name'], 'url': src.get('url',''),
            'fetch_limit': src.get('fetch_limit'), 'source_type': src.get('source_type'),
            'fetch_status': meta.get('kind', 'unknown'), 'article_count': len(articles),
            'feed_items': meta.get('total_items'), 'error': meta.get('error')})
        for article in articles:
            a = dict(article, source=src['name'])
            a['_exclusions'] = list(article.get('_exclusions', []))
            all_articles.append(a)
    decisions, classifier = None, None
    if mode != 'off':
        try:
            classifier = (classifier_factory or (lambda: TopicClassifier(runtime_config())))()
            decisions = classifier.classify_many(all_articles)
            report['stats'] = classifier.stats.as_dict()
            report['requests'] = classifier.requests
        except Exception:
            # Operational storage/config errors must not prevent preparation.
            report['classifier_error'] = 'classifier_unavailable'
        finally:
            if classifier:
                classifier.close()
    from data.haram_keywords import is_halal_friendly
    flags = get_flags()
    blocked_sources = [s.lower() for s in flags['source']]
    blocked_topics = flags['topic']
    filtering = mode == "filter" and decisions and any(d.would_reject for d in decisions)
    candidates = []
    seen = set()
    for i, a in enumerate(all_articles):
        exclusions = a['_exclusions']
        title, url = a.get('title',''), a.get('url','')
        if not title or not url:
            exclusions.append('invalid_input')
        # HN has no age rule in the existing pipeline; RSS carries its raw exclusions.
        if not is_halal_friendly(title, a.get('summary','')) and 'content' not in exclusions:
            exclusions.append('content')
        d = decisions[i] if decisions else None
        row = dict(d.to_row()) if d else {'source': a['source'], 'title': title, 'url': url,
            'noul': '', 'confidence': '', 'cached': 'no', 'error': 'off' if mode=='off' else 'classifier_unavailable'}
        row.update(id=input_key(a), result=({'keep':'tech','reject':'non-tech','uncertain':'uncertain','fallback':'unavailable'}[d.verdict] if d else 'off' if mode=='off' else 'unavailable'),
                   action='reject' if mode=='filter' and d and d.would_reject else 'keep', exclusions=exclusions)
        report['articles'].append(row)
        restriction_flags = []
        source_text = a['source'].lower()
        if any(b in source_text or source_text in b for b in blocked_sources):
            restriction_flags.append('source_flag')
        if any(k in (title+' '+a.get('summary','')).lower() for k in blocked_topics):
            restriction_flags.append('topic_flag')
        row['restriction_flags'] = restriction_flags
        if filtering:
            exclusions.extend(restriction_flags)
        if exclusions:
            continue
        if row['action'] == 'reject':
            exclusions.append('gemini')
            continue
        key = url.rstrip('/')  # Preserve existing deduplication and source precedence.
        if key in seen:
            exclusions.append('duplicate')
            continue
        seen.add(key)
        candidates.append((a,row))
    queues = defaultdict(deque)
    for pair in candidates:
        queues[pair[0]['source']].append(pair)
    ordered, counts = [], defaultdict(int)
    while len(ordered) < 40:
        added = False
        for src in snapshot:
            name = src['name']
            if counts[name] < 6 and queues[name] and len(ordered) < 40:
                ordered.append(queues[name].popleft())
                counts[name] += 1
                added = True
        if not added:
            break
    for queue in queues.values():
        for a,row in queue:
            row['exclusions'].append('selection_limit')
    selected = []
    # Keep the existing post-selection flag semantics for Off/Review/outage parity.
    for a,row in ordered:
        source = a['source'].lower()
        text = (a['title']+' '+a.get('summary','')).lower()
        if any(b in source or source in b for b in blocked_sources):
            row['exclusions'].append('source_flag')
        if any(k in text for k in blocked_topics):
            row['exclusions'].append('topic_flag')
        if not row['exclusions']:
            selected.append(a)
    for row in report['articles']:
        for flag in row['restriction_flags']:
            if flag not in row['exclusions']:
                row['exclusions'].append(flag)
    selected_objects = {id(a) for a in selected}
    for a, row in zip(all_articles, report['articles']):
        row['selection_action'] = 'selected' if id(a) in selected_objects else 'excluded'
    for src in report['sources']:
        rows = [r for r in report['articles'] if r['source'] == src['source']]
        src['classified_count'] = sum(r['result'] in ('tech', 'non-tech', 'uncertain') for r in rows)
        src['unavailable_count'] = sum(r['result'] == 'unavailable' for r in rows)
        src['gemini_rejections'] = sum(r['action'] == 'reject' for r in rows)
        src['selected_count'] = sum(r['selection_action'] == 'selected' for r in rows)
    report['selected_count'] = len(selected)
    report['elapsed_seconds'] = time.monotonic()-started
    valid = sum(r['result'] in ('tech','non-tech','uncertain') for r in report['articles'])
    report['coverage'] = valid / len(all_articles) if all_articles else 0
    report['health'] = ('off' if mode=='off' else 'healthy' if valid==len(all_articles) and all(s['fetch_status']=='ok' for s in report['sources']) else 'degraded')
    # No HTML, API key, provider exception text, or subscriber identifiers are stored.
    write_report(report)
    return selected
