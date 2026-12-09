"""Reproducible SYNTHETIC benchmark; never claim field diagnostic accuracy.

Run: python -m kb_v2.bench_fusion
Writes per-case records, aggregate metrics, sensitivity and pruning timings.
"""
from __future__ import annotations
import csv
import json
from pathlib import Path
import random
import statistics
import time

from .ds_engine import SENSORS, combine, discount, infer_memory
from .kb_importer import load
from .engine_v2 import infer, infer_naive
from .bayes_v2 import infer_probabilities
from .bench_prune import BigKB

OUT = Path(__file__).resolve().parents[2] / 'docs' / 'experiments-v3'


def predictions(evidences):
    raw, reduced = [], []
    for sensor in SENSORS:
        if sensor['code'] not in evidences:
            continue
        yes = evidences[sensor['code']]
        strength = sensor['positive'] if yes else sensor['negative']
        mass = {'yes': strength if yes else 0., 'no': 0. if yes else strength,
                'unknown': 1 - strength}
        raw.append(mass)
        reduced.append(discount(mass, sensor['reliability']))
    outputs = {}
    for name, masses, method in [('标准D-S', raw, 'dempster'),
                                  ('仅折扣D-S', reduced, 'dempster'),
                                  ('折扣+Yager', reduced, 'yager')]:
        start = time.perf_counter()
        outputs[name] = combine(masses, method)
        outputs[name]['elapsed_ms'] = (time.perf_counter()-start)*1000
    return outputs


def summarize(rows):
    accepted = [r for r in rows if r['accepted']]
    wrong = sum(r['predicted'] != r['truth'] for r in accepted)
    return {'n': len(rows), 'coverage': len(accepted) / len(rows),
            'selective_accuracy': 1 - wrong / len(accepted) if accepted else None,
            'accepted_error_rate': wrong / len(rows),
            'forced_accuracy': sum(r['predicted'] == r['truth'] for r in rows) / len(rows),
            'overconfident_error_rate': sum(r['predicted'] != r['truth'] and r['confidence'] >= .9 for r in rows) / len(rows),
            'brier': statistics.mean((r['score'] - r['truth']) ** 2 for r in rows),
            'mean_unknown': statistics.mean(r['unknown'] for r in rows),
            'median_ms': statistics.median(r['ms'] for r in rows)}


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    kb = load()
    rng = random.Random(20261027)
    records, summary = [], []
    for noise in (0., .1, .2, .3):
        buckets = {name: [] for name in ('标准D-S', '仅折扣D-S', '折扣+Yager', 'Noisy-OR', '严格规则')}
        for case in range(500):
            truth = bool(case % 2)
            evidences = {'E133': True, 'E130': True}
            for sensor in SENSORS:
                if rng.random() >= .1:
                    evidences[sensor['code']] = truth if rng.random() >= noise else not truth
            outputs = predictions(evidences)
            for name, result in outputs.items():
                score = result['pignistic']
                row = {'noise': noise, 'case': case, 'method': name, 'truth': int(truth),
                       'predicted': int(score > .5), 'score': score,
                       'confidence': max(score, 1 - score), 'unknown': result['mass']['unknown'],
                       'accepted': result['decision'] != '待补采', 'ms': result['elapsed_ms'],
                       'evidences': json.dumps(evidences, ensure_ascii=False)}
                buckets[name].append(row)
            start = time.perf_counter()
            bayes = infer_probabilities(evidences, kb, top=266, min_prob=0)
            score = next(p['probability'] for p in bayes['answers'] if p['fault_code'] == 'F59')
            buckets['Noisy-OR'].append({'noise': noise, 'case': case, 'method': 'Noisy-OR',
                'truth': int(truth), 'predicted': int(score > .5), 'score': score,
                'confidence': max(score, 1-score), 'unknown': 0., 'accepted': True,
                'ms': (time.perf_counter()-start)*1000, 'evidences': json.dumps(evidences)})
            start = time.perf_counter()
            fired = 'F59' in [p['conclusion'] for p in infer(evidences, kb)['reason_path']]
            buckets['严格规则'].append({'noise': noise, 'case': case, 'method': '严格规则',
                'truth': int(truth), 'predicted': int(fired), 'score': float(fired),
                'confidence': 1., 'unknown': 0., 'accepted': fired,
                'ms': (time.perf_counter()-start)*1000, 'evidences': json.dumps(evidences)})
        for name, rows in buckets.items():
            summary.append({'noise': noise, 'method': name, **summarize(rows)})
            records.extend(rows)
    # Independent repeated benchmark of kernel-only latency (not API/network).
    timing = []
    for method in ('dempster', 'yager'):
        masses = [discount({'yes': .9, 'no': 0., 'unknown': .1}, .9)] * 3
        samples = []
        for _ in range(7):
            start = time.perf_counter()
            for _ in range(3000):
                combine(masses, method)
            samples.append((time.perf_counter()-start)*1000/3000)
        timing.append({'method': method, 'sources': 3, 'median_ms': statistics.median(samples)})
    pruning = []
    for copies in (1, 3, 5, 10):
        big = BigKB(kb, copies)
        ev = {'E11': True, 'E12': True, 'E13': True}
        for near_miss in (False, True):
            times = {}
            for name, fn in [('naive', infer_naive), ('pruned', infer)]:
                fn(ev, big, near_miss=near_miss)
                samples = []
                for _ in range(101):
                    start = time.perf_counter()
                    fn(ev, big, near_miss=near_miss)
                    samples.append((time.perf_counter()-start)*1000)
                times[name + '_ms'] = statistics.median(samples)
            stats = infer(ev, big, near_miss=near_miss, with_stats=True)['stats']
            pruning.append({'rules': len(big.rules), 'near_miss': near_miss, **times,
                            'speedup': times['naive_ms'] / times['pruned_ms'], 'stats': stats})
    sensitivity = []
    for reliability in (.4, .6, .8, 1.):
        ev = {'E129': True, 'E131': False, 'E132': False}
        result = infer_memory(ev, {s['source']: reliability for s in SENSORS}, kb)['robust']
        sensitivity.append({'reliability': reliability, **result})
    conflict_example = infer_memory({'E129': True, 'E131': False, 'E132': False}, kb=kb)
    data = {'seed': 20261027, 'cases_per_noise': 500, 'total_cases': 2000,
            'data_type': 'synthetic', 'missing_rate': .1,
            'assumptions': 'Balanced F59 binary truth; three conditionally independent test reports; iid flips and missingness; E130/E133 held true. No real-device accuracy claim. Strict-rule forced score is a closed-world scoring baseline only; application retains unknown.',
            'metrics': summary, 'kernel_timing': timing, 'pruning': pruning,
            'sensitivity': sensitivity, 'conflict_example': conflict_example}
    (OUT / 'results.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    with (OUT / 'cases.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    print(json.dumps({'metrics': summary, 'pruning': pruning, 'kernel_timing': timing}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
