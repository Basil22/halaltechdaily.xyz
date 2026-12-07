#!/usr/bin/env python3
"""Offline capacity/selection validation; --fetch-sources explicitly permits feed GETs.

Every write and delivery is isolated. No Gemini requests or real sends are made.
The source DB is opened read-only, and only public source configuration is copied.
"""
import argparse
import gc
import statistics
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import resource
import sqlite3
import sys
import tempfile
import time
import tracemalloc
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))


def snapshot(path):
    conn=sqlite3.connect(f'file:{path.resolve()}?mode=ro',uri=True)
    conn.row_factory=sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT name,url,source_type,fetch_limit FROM newsletter_sources WHERE status='active' ORDER BY name")]
    finally:
        conn.close()


class RecordingGemini:
    def __init__(self):
        self.calls=0
    def post(self,url,headers=None,json=None,timeout=None):
        self.calls+=1
        body={'answers':{key:{'noul':.9,'confidence':.95} for key in json['questions']},'usage':{'total_input_tokens':100}}
        return type('Response',(),{'status_code':200,'json':lambda _:body})()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-db',type=Path,default=ROOT/'subscribers.local.db')
    parser.add_argument('--out',type=Path,default=ROOT/'tools/.classifier/validation')
    parser.add_argument('--fetch-sources',action='store_true')
    parser.add_argument('--review-first',action='store_true',help='Reverse paired mode order to check timing drift')
    parser.add_argument('--trials',type=int,default=3,help='Paired trials per subscriber count, alternating mode order')
    parser.add_argument('--sizes',type=int,nargs='+',default=[100,1000,10000])
    args=parser.parse_args()
    if args.trials < 1 or any(n < 1 for n in args.sizes) or len(set(args.sizes)) != len(args.sizes):
        parser.error('trials and unique subscriber counts must be positive')
    sources=snapshot(args.source_db)
    args.out.mkdir(parents=True,exist_ok=True)
    result={'source_snapshot':sources,'network':'feed GET only' if args.fetch_sources else 'blocked',
            'real_gemini_calls':0,'real_sends':0,'capacity':[],'incomplete_gates':[
            'Verified Free project and fresh Gemini response',
            'Frozen human-reviewed 100 tech / 70 non-tech / 30 ambiguous dataset with half holdout',
            'Live accuracy and strategy measurements; individual remains default',
            'Human review before any push or deployment']}
    with tempfile.TemporaryDirectory(prefix='gemini-capacity-') as directory:
        os.environ.update(DB_PATH=directory+'/newsletter.db', CLASSIFIER_DIR=directory+'/classifier',
            PREVIEW_PATH=directory+'/preview.html',SEND_STATE_PATH=directory+'/sent.json',
            RESEND_API_KEY='recording-only', FROM_EMAIL='test@example.test',DOMAIN='localhost',
            ADMIN_USER='local',ADMIN_PASS='local',ADMIN_TELEGRAM_BOT_TOKEN='',ADMIN_TELEGRAM_CHAT_ID='')
        import requests
        import db
        import pipeline
        import article_filter as af
        from tools.topic_classifier import ClassifierConfig, TopicClassifier
        db.init_db();db.init_flagged_items_table();db.init_newsletter_sends_table()
        with patch('requests.sessions.Session.request',side_effect=AssertionError('network forbidden')):
            # Account for every configured source using distinct source-specific fixtures.
            def fixture(src):
                return ([{'title':'Python runtime release','url':'https://example.test/'+src['name'].replace(' ','_'),
                    'summary':'Compiler performance improvements','source':src['name']}],{'kind':'synthetic_fixture'})
            af.prepare_articles(sources,lambda _:'off',lambda:{'source':[],'topic':[]},fixture,run_kind='all-source-fixtures')
            result['source_fixture_report']=af.latest_report()
            synthetic_sources=[{'name':f'Fixture {i}','url':f'https://example.test/{i}/rss','source_type':'rss','fetch_limit':10} for i in range(3)]
            def feed(url,name,**kwargs):
                return ([{'title':('Python developer tools' if i%2 else 'AI security release')+f' {i}',
                          'url':f'https://example.test/{name.replace(" ","_")}/{i}',
                          'source':name,'summary':'Software and hardware engineering update'} for i in range(10)],{'kind':'synthetic_fixture'})
            remote=RecordingGemini()
            def factory():
                return TopicClassifier(ClassifierConfig(api_key='fake',free_access_verified=True,
                    cache_path=Path(directory)/'classifier/cache.db',min_interval=0,session=remote))
            real_prepare=af.prepare_articles
            phase={}
            def measured_prepare(*a,**kw):
                kw['classifier_factory']=factory
                tracemalloc.start()
                start=time.perf_counter()
                selected=real_prepare(*a,**kw)
                phase['seconds']=time.perf_counter()-start
                phase['peak_bytes']=tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                phase['bytes']=len(json.dumps(af.latest_report()))
                phase['stats']=af.latest_report().get('stats',{})
                return selected
            render_seconds=[0]
            real_build=pipeline.build_email
            def render(*a,**kw):
                token_url=kw.get('prefs_url') or ''
                if 'synthetic-token-' in token_url and int(token_url.rsplit('-',1)[1])%10==0:
                    assert a[2] is None, 'Hadith preference was ignored'
                start=time.perf_counter();html=real_build(*a,**kw)
                render_seconds[0]+=time.perf_counter()-start
                return html
            with ExitStack() as stack:
                stack.enter_context(patch.object(af,'prepare_articles',side_effect=measured_prepare))
                stack.enter_context(patch.object(pipeline,'_fetch_feed',side_effect=feed))
                stack.enter_context(patch.object(pipeline,'get_all_active_sources',return_value=synthetic_sources))
                stack.enter_context(patch.object(pipeline,'get_source_key_map',return_value={s['name']:db.source_name_to_key(s['name']) for s in synthetic_sources}))
                stack.enter_context(patch.object(pipeline,'get_regions_for_current_hour',return_value=['South Asia']))
                stack.enter_context(patch.object(pipeline,'build_email',new=render))
                stack.enter_context(patch('admin_notifier.send_telegram_message',side_effect=AssertionError('Telegram forbidden')))
                review_has_run=False
                for n in args.sizes:
                    conn=db.get_db()
                    conn.execute('DELETE FROM subscriber_preferences')
                    conn.execute('DELETE FROM subscribers')
                    conn.execute('DELETE FROM newsletter_sends')
                    conn.executemany('INSERT INTO subscribers(id,email,token,confirmed,region,frequency,created_at) VALUES (?,?,?,1,?,?,0)',
                        [(i,f'reader{i}@example.test',f'synthetic-token-{i}','South Asia','weekly' if i%5==0 else 'daily') for i in range(1,n+1)])
                    conn.executemany("INSERT INTO subscriber_preferences(subscriber_id,preference_type,preference_key,enabled) VALUES (?,'topic','hadith',0)",[(i,) for i in range(10,n+1,10)])
                    conn.commit();conn.close()
                    for trial in range(args.trials):
                        order=('review','off') if args.review_first ^ bool(trial % 2) else ('off','review')
                        for mode in order:
                            db.set_setting('gemini_mode',mode)
                            conn=db.get_db();conn.execute('DELETE FROM newsletter_sends');conn.commit();conn.close()
                            Path(directory,'sent.json').unlink(missing_ok=True)
                            calls_before=remote.calls;attempts=[0];pacing=[0.0];digester=hashlib.sha256()
                            render_seconds[0]=0
                            def sender(to,subject,html):
                                ident=to.split('@')[0].removeprefix('reader')
                                assert f'token=synthetic-token-{ident}' in html
                                attempts[0]+=1
                                digester.update(html.encode())
                                return True
                            def sleep(seconds):
                                assert seconds==.6,'production delivery pacing changed'
                                pacing[0]+=seconds
                            gc.collect()
                            start=time.perf_counter();cpu=time.process_time()
                            with patch.object(pipeline,'send_resend_email',new=sender),patch.object(pipeline.time,'sleep',new=sleep),redirect_stdout(io.StringIO()):
                                pipeline.run_pipeline()
                            elapsed=time.perf_counter()-start;cpu=time.process_time()-cpu
                            assert attempts[0]==n
                            assert remote.calls-calls_before==(10 if mode=='review' and not review_has_run else 0)
                            if mode=='review':
                                review_has_run=True
                            conn=db.get_db();sent=conn.execute("SELECT COUNT(*) FROM newsletter_sends WHERE status='sent'").fetchone()[0];conn.close()
                            assert sent==n
                            row={'subscribers':n,'trial':trial+1,'mode':mode,'elapsed_seconds':elapsed,'delivery_processing_seconds':elapsed-phase['seconds'],
                                 'classification_seconds':phase['seconds'],'render_seconds':render_seconds[0],
                                 'cpu_seconds':cpu,'process_peak_rss_kb':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                                 'attempts':attempts[0],'fake_gemini_calls':remote.calls-calls_before,
                                 'tokens':phase['stats'].get('input_tokens',0), 'cache_hits':phase['stats'].get('cache_hits',0),
                                 'classifier_peak_allocated_bytes':phase['peak_bytes'],'classifier_report_bytes':phase['bytes'],'pacing_seconds':pacing[0],
                                 'estimated_delivery_seconds':elapsed+pacing[0],'html_digest':digester.hexdigest()}
                            result['capacity'].append(row)
                            print(f'{n} trial {trial+1} {mode}: {elapsed:.2f}s, {attempts[0]} fake sends, {row["fake_gemini_calls"]} fake model requests',flush=True)
                        pair=result['capacity'][-2:]
                        off=next(row for row in pair if row['mode']=='off')
                        review=next(row for row in pair if row['mode']=='review')
                        assert off['html_digest']==review['html_digest'], 'Review changed personalized newsletter output'
                        review['delivery_overhead_percent']=100*(review['delivery_processing_seconds']/off['delivery_processing_seconds']-1)
                # Cold-cache growth independence: use a separate empty cache for each size.
                result['cold_cache_independence']=[]
                for n in args.sizes:
                    c=TopicClassifier(ClassifierConfig(api_key='fake',free_access_verified=True,cache_path=Path(directory)/f'cold-{n}.db',session=remote,min_interval=0))
                    pool=[a for src in synthetic_sources for a in feed(src['url'],src['name'])[0]]
                    c.classify_many(pool)
                    result['cold_cache_independence'].append({'subscribers':n,'requests':c.stats.api_calls,'tokens':c.stats.input_tokens,'articles':c.stats.articles})
                    assert c.stats.api_calls==10 and c.stats.input_tokens==1000
                    c.close()
        if args.fetch_sources:
            # No sender or Gemini can run in this phase. Only the explicitly snapshotted feeds.
            def fetch_source(src):
                if src['source_type']=='hn':
                    return pipeline.fetch_hn(src.get('fetch_limit') or 10,raw=True,with_meta=True)
                return pipeline._fetch_feed(src['url'],src['name'],limit=src.get('fetch_limit') or 10,timeout=5,raw=True,print_notes=False)
            with patch('requests.sessions.Session.post',side_effect=AssertionError('POST forbidden')):
                with ThreadPoolExecutor(max_workers=4) as pool:
                    fetched=list(pool.map(fetch_source,sources))
                data={src['name']:value for src,value in zip(sources,fetched)}
                af.prepare_articles(sources,lambda _:'review',lambda:{'source':[],'topic':[]},lambda src:data[src['name']],
                    run_kind='live-source-audit',classifier_factory=lambda:TopicClassifier(ClassifierConfig(api_key='',cache_path=Path(directory)/'audit.db')))
            result['live_source_report']=af.latest_report()
    summaries=[]
    for n in args.sizes:
        off=[r['delivery_processing_seconds'] for r in result['capacity'] if r['subscribers']==n and r['mode']=='off']
        review=[r['delivery_processing_seconds'] for r in result['capacity'] if r['subscribers']==n and r['mode']=='review']
        off_median,review_median=statistics.median(off),statistics.median(review)
        overhead=100*(review_median/off_median-1)
        summaries.append({'subscribers':n,'trials':args.trials,'off_median_seconds':off_median,
                          'review_median_seconds':review_median,'overhead_percent':overhead,'passed':overhead<=10})
    result['performance_summary']=summaries
    result['functional_checks_passed']=True
    result['delivery_overhead_gate_passed']=all(row['passed'] for row in summaries)
    result['local_status']='local_checks_passed' if result['delivery_overhead_gate_passed'] else 'performance_gate_failed'
    result['incomplete_gates'].append('Matching production-host runtime validation and controlled rollout')
    if not result['delivery_overhead_gate_passed']:
        result['incomplete_gates'].append('Delivery overhead exceeds 10% in paired-trial medians')
    result['limits']='Recording senders establish neither live Resend throughput nor a two-hour delivery window. Peak RSS is cumulative for this process.'
    path=args.out/'validation.json';path.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(path)
    print(json.dumps({'local_status':result['local_status'],'performance_summary':summaries}),flush=True)
    return 0 if result['delivery_overhead_gate_passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
