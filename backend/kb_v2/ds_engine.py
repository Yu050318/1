"""Binary D-S fusion for F59 (memory module fault), with explicit ignorance.

Each source is one independent diagnostic procedure, not one rule. Parameters
below are teaching assumptions, NOT fitted sensor statistics. A negative test
uses its own elicited mass, never the contrapositive of a sufficient rule.
The binary frame {F59, not F59} allows other component faults to coexist.

Reference: Yager, Information Sciences 41(2), 93-137 (1987),
https://doi.org/10.1016/0020-0255(87)90007-7
"""
from __future__ import annotations

import math

KEYS = ('yes', 'no', 'unknown')
SENSORS = (
    {'source': 'memory_test', 'code': 'E129', 'label': '默认参数内存诊断',
     'positive': .90, 'negative': .75, 'reliability': .95},
    {'source': 'cross_slot', 'code': 'E131', 'label': '同条内存跨兼容插槽复测',
     'positive': .85, 'negative': .55, 'reliability': .85},
    {'source': 'substitution', 'code': 'E132', 'label': '同插槽正常内存替换对照',
     'positive': .80, 'negative': .60, 'reliability': .90},
)
DISCLAIMER = ('教学模型，质量分配与可靠度均为显式假设，尚未经实机数据标定。'
              'Bel/Pl 是信任区间，BetP 是决策用概率转换，不是实测故障率。'
              '三项测试假设条件独立；同一次检测的重复记录不可当作独立证据。')


def _mass(mass):
    if set(mass) != set(KEYS):
        raise ValueError('质量分配必须包含 yes / no / unknown')
    values = [mass[k] for k in KEYS]
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or v > 1
           for v in values) or not math.isclose(sum(values), 1, abs_tol=1e-9):
        raise ValueError('质量必须有限、位于 [0,1]，且总和为 1')
    return tuple(float(v) for v in values)


def discount(mass, reliability):
    """Shafer reliability discount: m'(A)=r*m(A), m'(Theta)=1-r+r*m(Theta)."""
    yes, no, unknown = _mass(mass)
    if not isinstance(reliability, (int, float)) or not math.isfinite(reliability) or not 0 <= reliability <= 1:
        raise ValueError('可靠度必须是 [0,1] 内的有限数')
    return dict(zip(KEYS, (yes * reliability, no * reliability,
                           1 - reliability + reliability * unknown)))


def combine(masses, method='dempster'):
    """O(n) binary conjunctive product, followed by one normalization/transfer.

    Yager transfer happens ONCE after the n-ary conjunctive product. Repeated
    binary Yager transfer would be non-associative and depend on input order.
    Near-total Dempster conflict returns an explicit undefined result.
    """
    if method not in ('dempster', 'yager'):
        raise ValueError('合成方法必须为 dempster 或 yager')
    yes, no, unknown, conflict = 0., 0., 1., 0.
    for mass in masses:
        sy, sn, su = _mass(mass)
        conflict += yes * sn + no * sy
        yes, no, unknown = (yes * (sy + su) + unknown * sy,
                            no * (sn + su) + unknown * sn, unknown * su)
    # Use the surviving mass, not 1-K, to avoid subtractive cancellation.
    surviving = yes + no + unknown
    conflict = max(0., min(1., conflict))
    if method == 'dempster' and surviving <= 1e-12:
        return {'status': 'total_conflict', 'method': method, 'mass': None,
                'conflict': conflict, 'belief': None, 'plausibility': None,
                'pignistic': None, 'decision': '完全冲突，需复测'}
    if method == 'dempster':
        yes, no, unknown = yes / surviving, no / surviving, unknown / surviving
    else:
        unknown += conflict
        total = yes + no + unknown
        yes, no, unknown = yes / total, no / total, unknown / total
    decision = ('支持内存条异常' if yes >= .6 and unknown <= .35 else
                '支持内存条正常' if no >= .6 and unknown <= .35 else '待补采')
    return {'status': 'ok', 'method': method,
            'mass': dict(zip(KEYS, (yes, no, unknown))), 'conflict': conflict,
            'belief': yes, 'plausibility': yes + unknown,
            'pignistic': yes + unknown / 2, 'decision': decision}


def infer_memory(evidences, reliabilities=None, kb=None):
    """Compare raw Dempster, discounted Dempster and discounted n-ary Yager.

    Missing observations produce NO source. Each supported code maps to exactly
    one source. All three algorithms consume the same supplied observations.
    Rules and Bayes are returned alongside D-S; their outputs are never averaged
    as if these different mathematical quantities shared the same semantics.
    """
    from .kb_importer import load
    from .engine_v2 import infer
    from .bayes_v2 import infer_probabilities

    reliabilities = reliabilities or {}
    source_ids = {sensor['source'] for sensor in SENSORS}
    if set(reliabilities) - source_ids:
        raise ValueError('未知证据来源：' + ', '.join(sorted(set(reliabilities) - source_ids)))
    for value in reliabilities.values():
        discount({'yes': 0., 'no': 0., 'unknown': 1.}, value)
    sources, raw, discounted = [], [], []
    for sensor in SENSORS:
        code = sensor['code']
        if code not in evidences:
            continue
        if not isinstance(evidences[code], bool):
            raise ValueError('观测必须为布尔值，未观测请省略该字段')
        value = evidences[code]
        strength = sensor['positive'] if value else sensor['negative']
        mass = {'yes': strength if value else 0.,
                'no': 0. if value else strength, 'unknown': 1 - strength}
        reliability = reliabilities.get(sensor['source'], sensor['reliability'])
        reduced = discount(mass, reliability)
        raw.append(mass)
        discounted.append(reduced)
        sources.append({**sensor, 'value': value, 'reliability': reliability,
                        'mass': mass, 'discounted_mass': reduced})
    kb = kb or load()
    rules = infer(evidences, kb)
    bayes = infer_probabilities(evidences, kb, top=266, min_prob=0)
    target = next((p for p in bayes.get('answers', []) if p.get('fault_code') == 'F59'), None)
    conclusions = [item['conclusion'] for item in rules['reason_path']]
    robust = combine(discounted, method='yager')
    recommendation = ('证据存在冲突或不足，优先复测后再定位' if robust['decision'] == '待补采' else
                      '规则与检测结果不一致，需复核' if 'F59' in conclusions and robust['mass']['no'] >= .6 else
                      '规则与证据共同支持内存条异常' if 'F59' in conclusions else
                      '结合当前证据继续核对完整规则前提')
    return {'status': 'ok', 'model': 'binary-memory-ds-v1', 'target': 'F59',
            'target_label': kb.label('F59'), 'frame': ['F59', 'not_F59'],
            'source_count': len(sources), 'sources': sources,
            'ignored_evidences': sorted(set(evidences) - {s['code'] for s in SENSORS}),
            'standard': combine(raw), 'discounted': combine(discounted),
            'robust': robust,
            'hybrid': {'rule_conclusions': conclusions,
                       'target_rule_fired': 'F59' in conclusions,
                       'bayes_confidence': target.get('probability') if target else None,
                       'recommendation': recommendation},
            'calibrated': False, 'disclaimer': DISCLAIMER}
