#!/usr/bin/env python3
"""Offline cold/warm/change/outage/concurrency measurements; no accuracy claims."""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import tracemalloc
import requests

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from tools.topic_classifier import ClassifierConfig, TopicClassifier


class RecordingSession:
    def __init__(self, outage=False):
        self.calls=0
        self.outage=outage
    def post(self,url,headers=None,json=None,timeout=None):
        self.calls+=1
        if self.outage:
            raise requests.ConnectionError('synthetic outage')
        data={'answers':{ident:{'noul':.9,'confidence':.95} for ident in json['questions']},
              'usage':{'total_input_tokens':100*len(json['questions'])}}
        return type('Response',(),{'status_code':200,'json':lambda _:data})()


def reserve_process(cache_path):
    c=TopicClassifier(ClassifierConfig(api_key='fake',free_access_verified=True,cache_path=Path(cache_path),daily_cap=3))
    start=time.perf_counter()
    try:
        reason,_=c._reserve(100)
        return {'reason':reason,'seconds':time.perf_counter()-start}
    finally:
        c.close()


def main():
    pool=[{'title':f'Python compiler release {i}','url':f'https://example.test/{i}',
           'summary':'Developer tools and software engineering','source':'Synthetic fixture'} for i in range(30)]
    measurements=[]
    with tempfile.TemporaryDirectory(prefix='classifier-bench-') as directory:
        path=Path(directory)/'cache.db'
        for scenario in ('cold','warm','changed','outage'):
            session=RecordingSession(outage=scenario=='outage')
            current=[dict(a) for a in pool]
            if scenario=='changed':
                for a in current[:3]:
                    a['title']+=' updated'
            if scenario=='outage':
                for a in current:
                    a['url']+='-outage'
            c=TopicClassifier(ClassifierConfig(api_key='fake',free_access_verified=True,cache_path=path,
                session=session,min_interval=0,sleep_fn=lambda _:None))
            cpu=time.process_time();start=time.perf_counter();tracemalloc.start()
            decisions=c.classify_many(current)
            elapsed=time.perf_counter()-start
            peak=tracemalloc.get_traced_memory()[1];tracemalloc.stop()
            stats=c.stats.as_dict();c.close()
            measurements.append({'scenario':scenario,'elapsed_seconds':elapsed,'seconds_per_article':elapsed/len(current),
                'cpu_seconds':time.process_time()-cpu,'peak_allocated_bytes':peak,'cache_bytes':path.stat().st_size,
                'stats':stats,'coverage':sum(d.noul is not None for d in decisions)/len(decisions),
                'waits':'simulated; measured time excludes retry waits'})
            if scenario=='warm':
                assert stats['api_calls']==0 and stats['cache_hits']==30
            if scenario=='changed':
                assert stats['api_calls']==3
            if scenario=='outage':
                assert all(not d.would_reject for d in decisions)
        # Use a fresh quota/cache file: outage circuit state above is deliberately shared.
        concurrent=Path(directory)/'concurrent.db'
        initial=TopicClassifier(ClassifierConfig(cache_path=concurrent));initial.close()
        start=time.perf_counter()
        with ProcessPoolExecutor(max_workers=8, mp_context=multiprocessing.get_context('fork')) as executor:
            reservations=list(executor.map(reserve_process,[str(concurrent)]*30))
        assert sum(r['reason'] is None for r in reservations)==3
        measurements.append({'scenario':'concurrent_atomic_quota','processes':'8 OS processes with independent SQLite connections',
                             'elapsed_seconds':time.perf_counter()-start,'reservations':reservations})
    out=ROOT/'tools/.classifier/validation/scenarios.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({'mock_only':True,'scenarios':measurements},indent=2))
    print(out)


if __name__=='__main__':
    main()
