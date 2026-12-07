#!/usr/bin/env python3
"""Freeze a human-reviewed corpus and evaluate Decision 1 strategies locally.

Input JSON: {"reviewer":"name", "articles":[{"title":..., "url":...,
"summary":..., "source":..., "label":"tech|non-tech|ambiguous"}],
"unavailable_sources":[{"source":...,"reason":...}]}.
No inferred labels or mock results can satisfy accuracy gates.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from article_filter import runtime_config
from tools.topic_classifier import PROMPT_VERSION, TopicClassifier, input_key, normalize_url


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def validate(data):
    if not data.get('reviewer'):
        raise ValueError('Human reviewer attribution is required')
    rows=data['articles']
    if len({input_key(a) for a in rows})!=len(rows):
        raise ValueError('Corpus contains duplicate inputs')
    if len({normalize_url(a.get('url','')) for a in rows})!=len(rows):
        raise ValueError('Corpus repeats the same article URL; deduplicate before freezing')
    if len({input_key(dict(a,url='')) for a in rows})!=len(rows):
        raise ValueError('Corpus repeats identical model input under different URLs; deduplicate before freezing')
    for label,minimum in [('tech',100),('non-tech',70),('ambiguous',30)]:
        if sum(a.get('label')==label for a in rows)<minimum:
            raise ValueError(f'Corpus requires at least {minimum} reviewed {label} examples')
    for a in rows:
        if not a.get('source') or not a.get('title') or not a.get('url') or a.get('label') not in ('tech','non-tech','ambiguous'):
            raise ValueError('Invalid corpus article')
    accounted={a['source'] for a in rows}|{source for a in rows for source in a.get('additional_sources', [])}|{s['source'] for s in data.get('unavailable_sources',[]) if s.get('reason')}
    if not data.get('source_snapshot'):
        raise ValueError('Active source_snapshot is required')
    if any(s['name'] not in accounted for s in data['source_snapshot']):
        raise ValueError('Every source must have examples or an unavailable-source fixture')


def freeze(data):
    validate(data)
    data=json.loads(json.dumps(data))
    for label in ('tech','non-tech','ambiguous'):
        group=sorted([a for a in data['articles'] if a['label']==label],key=input_key)
        for i,a in enumerate(group):
            a['split']='holdout' if i%2==0 else 'development'
    data['criteria_version']=PROMPT_VERSION
    return {'sha256':digest(data),'corpus':data}


def metrics(rows,decisions):
    output={}
    for split in ('all','development','holdout'):
        pairs=[(a,d) for a,d in zip(rows,decisions) if split=='all' or a['split']==split]
        tech=[d for a,d in pairs if a['label']=='tech']
        non=[d for a,d in pairs if a['label']=='non-tech']
        amb=[d for a,d in pairs if a['label']=='ambiguous']
        output[split]={'articles':len(pairs),'tech':len(tech),'non_tech':len(non),'ambiguous':len(amb),
            'tech_false_rejections':sum(d.would_reject for d in tech),
            'non_tech_rejection_rate':sum(d.would_reject for d in non)/len(non) if non else 0,
            'ambiguous_rejections':sum(d.would_reject for d in amb),
            'unavailable':sum(d.verdict=='fallback' for a,d in pairs),
            'uncertain':sum(d.verdict=='uncertain' for a,d in pairs)}
    output['by_source']={}
    for source in sorted({a['source'] for a in rows}):
        pairs=[(a,d) for a,d in zip(rows,decisions) if a['source']==source]
        output['by_source'][source]={'articles':len(pairs),'tech_false_rejections':sum(a['label']=='tech' and d.would_reject for a,d in pairs),
            'missed_non_tech':sum(a['label']=='non-tech' and not d.would_reject for a,d in pairs),
            'uncertain':sum(d.verdict=='uncertain' for a,d in pairs)}
    return output


def run(rows,size):
    cfg=runtime_config();cfg.group_size=size;cfg.use_cache=False
    c=TopicClassifier(cfg)
    start=time.perf_counter()
    try:
        decisions=c.classify_many(rows)
        elapsed=time.perf_counter()-start
        latencies=sorted(r['elapsed_seconds'] for r in c.requests)
        report={'group_size':size,'elapsed_seconds':elapsed,'seconds_per_article':elapsed/len(rows),
            'stats':c.stats.as_dict(),'tokens_per_article':c.stats.input_tokens/len(rows),
            'latency_p50':statistics.median(latencies) if latencies else None,
            'latency_p95':latencies[min(len(latencies)-1,int(.95*len(latencies)))] if latencies else None,
            'token_usage_complete':all(r['input_tokens'] is not None for r in c.requests),
            'metrics':metrics(rows,decisions),'requests':c.requests,
            'decisions':[dict(d.to_row(),id=input_key(a),label=a['label'],split=a['split']) for a,d in zip(rows,decisions)]}
        return report,decisions
    finally:
        c.close()


def assess(reports, selected):
    def accuracy_pass(holdout):
        return (holdout['tech'] >= 50 and holdout['non_tech'] >= 35 and holdout['ambiguous'] >= 15
                and holdout['tech_false_rejections'] == 0 and holdout['non_tech_rejection_rate'] >= .9
                and holdout['ambiguous_rejections'] == 0 and holdout['unavailable'] == 0)
    complete = all(report['metrics']['all']['unavailable'] == 0
                   and report['shuffled']['metrics']['all']['unavailable'] == 0
                   and report['token_usage_complete'] and report['shuffled']['token_usage_complete']
                   for report in reports.values())
    accuracy = accuracy_pass(reports[selected]['metrics']['holdout'])
    shuffled_accuracy = accuracy_pass(reports[selected]['shuffled']['metrics']['holdout'])
    return {'evaluation_complete': complete, 'filter_accuracy_pass': accuracy,
            'shuffled_accuracy_pass': shuffled_accuracy,
            'evaluation_passed': complete and accuracy and shuffled_accuracy}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('--freeze',type=Path,help='Write a new immutable split and SHA256; no model calls')
    parser.add_argument('--out',type=Path,default=ROOT/'tools/.classifier/evaluation')
    args=parser.parse_args()
    data=json.loads(args.input.read_text())
    if args.freeze:
        frozen=freeze(data)
        with args.freeze.open('x',encoding='utf-8') as file:
            json.dump(frozen,file,indent=2,ensure_ascii=False)
        print(f'Frozen {len(data["articles"])} reviewed examples: {frozen["sha256"]}')
        return 0
    if digest(data['corpus'])!=data['sha256']:
        raise ValueError('Frozen corpus checksum mismatch')
    corpus=data['corpus'];validate(corpus)
    if corpus.get('criteria_version') != PROMPT_VERSION:
        raise ValueError('Frozen criteria version differs from the classifier')
    cfg=runtime_config()
    if not cfg.api_key or not cfg.free_access_verified:
        raise ValueError('Fresh evaluation requires an existing key and verified Free project access')
    root = args.out
    root.mkdir(parents=True,exist_ok=True)
    run_id = f'evaluation-{time.time_ns()}-{uuid.uuid4().hex}'
    completed = root / run_id
    args.out = root / ('.' + run_id + '.tmp')
    args.out.mkdir()
    rows=sorted(corpus['articles'],key=input_key)  # Mixed source and topic order, fixed for all strategies.
    reports={}; decisions={}
    for size in (1,5,10):
        reports[size],decisions[size]=run(rows,size)
        shuffled=list(rows);random.Random(7342).shuffle(shuffled)
        extra,shuffled_decisions=run(shuffled,size)
        expected={input_key(a):d.would_reject for a,d in zip(rows,decisions[size])}
        extra['agreement_with_original_order']=sum(expected[input_key(a)]==d.would_reject for a,d in zip(shuffled,shuffled_decisions))/len(rows)
        reports[size]['shuffled']=extra
        (args.out/f'strategy-{size}.json').write_text(json.dumps(reports[size],indent=2),encoding='utf-8')
        print(f'Strategy {size}: {reports[size]["elapsed_seconds"]:.2f}s',flush=True)
    baseline=reports[1];qualifiers=[]
    for size in (5,10):
        report=reports[size]
        agreement=sum(a.would_reject==b.would_reject for a,b in zip(decisions[1],decisions[size]))/len(rows)
        report['baseline_agreement']=agreement
        report['qualifies']=(not any(a['label']=='tech' and grouped.would_reject and not individual.would_reject
                    for a,individual,grouped in zip(rows,decisions[1],decisions[size]))
            and agreement>=.98 and report['shuffled']['agreement_with_original_order']>=.98
            and report['elapsed_seconds']<=baseline['elapsed_seconds']*.8
            and report['tokens_per_article']<=baseline['tokens_per_article']*1.1
            and report['metrics']['all']['unavailable']==0 and report['shuffled']['metrics']['all']['unavailable']==0
            and report['token_usage_complete'] and baseline['token_usage_complete']
            and baseline['metrics']['all']['unavailable']==0
            and report['shuffled']['metrics']['all']['tech_false_rejections'] <= baseline['metrics']['all']['tech_false_rejections'])
        if report['qualifies']:
            qualifiers.append(report)
    selected=1
    if qualifiers:
        qualifiers.sort(key=lambda r:r['elapsed_seconds'])
        fastest=qualifiers[0]
        close=[r for r in qualifiers if r['elapsed_seconds']<=fastest['elapsed_seconds']*1.05]
        selected=min(close,key=lambda r:r['tokens_per_article'])['group_size']
    holdout=reports[selected]['metrics']['holdout']
    summary={'run_id':run_id,'created_at':time.time(),'model':'gemini-decision-1','corpus_sha256':data['sha256'],'selected_group_size':selected,
        **assess(reports, selected),
        'holdout':holdout,'strategies':reports,
        'limitations':'A finite reviewed corpus cannot establish universal accuracy. No settings were changed.'}
    (args.out/'evaluation.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    args.out.replace(completed)
    print(completed/'evaluation.json')
    return 0 if summary['evaluation_passed'] else 2


if __name__=='__main__':
    raise SystemExit(main())
