# -*- coding: utf-8 -*-
"""
test_samples.py —— 开发自测脚本（v1.1）

直接运行，无需 pytest：
    python test_samples.py
全部通过输出 ALL PASSED，末尾会打印各样例的真实数值，方便回填文档。
"""

import sys

import bayes_engine
import rule_engine


def approx(a, b, tol=5e-4):
    return abs(a - b) <= tol


def p_of(posterior, code):
    for item in posterior:
        if item["fault_code"] == code:
            return item["prob"]
    return 0.0


BAYES_CASES = [
    (
        "样例A｜规则分支 R2（键盘灯不亮）",
        {"E2": True, "E3": True, "E4": True},
        {"F2": 0.8289, "F3": 0.1409, "NONE": 0.0265, "F1": 0.0037},
        "F2",
        "high",
    ),
    (
        "样例B｜规则分支 R3（键盘灯亮）",
        {"E2": True, "E3": True, "E4": False},
        {"F3": 0.5867, "F2": 0.2876, "NONE": 0.1104, "F1": 0.0153},
        "F3",
        "high",
    ),
    (
        "样例C｜只有整机无反应",
        {"E1": True},
        {"F1": 0.8182, "NONE": 0.0909, "F2": 0.0568, "F3": 0.0341},
        "F1",
        "high",
    ),
    (
        "样例D｜只有反复重启",
        {"E5": True},
        {"F2": 0.7000, "NONE": 0.1600, "F1": 0.0800, "F3": 0.0600},
        "F2",
        "high",
    ),
]

RULE_CASES = [
    (
        "规则样例1｜R2 命中",
        {"E2": True, "E3": True, "E4": True},
        ["F2"],
        [],
    ),
    (
        "规则样例2｜R3 命中",
        {"E2": True, "E3": True, "E4": False},
        ["F3"],
        [],
    ),
    (
        "规则样例3｜R1 命中",
        {"E1": True},
        ["F1"],
        [],
    ),
    (
        "规则样例4｜互斥输入",
        {"E1": True, "E2": True},
        [],
        ["E1", "E2"],
    ),
    (
        "规则样例5｜E4 未观察（v1.0 会误判 F3）",
        {"E2": True, "E3": True},
        [],
        [],
    ),
]

failed = 0

print("=" * 70)
print("贝叶斯推理自测")
print("=" * 70)
for name, ev, expect, top, conf in BAYES_CASES:
    res = bayes_engine.infer(ev)
    ok = all(approx(p_of(res["posterior"], k), v) for k, v in expect.items())
    ok = ok and res["posterior"][0]["fault_code"] == top and res["confidence"] == conf
    ok = ok and approx(sum(i["prob"] for i in res["posterior"]), 1.0, 1e-3)
    failed += 0 if ok else 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    print(f"       证据 {ev}")
    print(
        "       后验 "
        + " / ".join(f"{i['fault']} {i['prob']:.4f}" for i in res["posterior"])
        + f"   置信度={res['confidence']}"
    )
    if not ok:
        print(f"       期望 {expect} top={top} conf={conf}")

print()
print("=" * 70)
print("产生式规则推理自测")
print("=" * 70)
for name, facts, expect_c, expect_conf in RULE_CASES:
    res = rule_engine.run(facts)
    got = [c["fault_code"] for c in res["conclusions"]]
    ok = got == expect_c
    if expect_conf:
        got_conf = sorted(f for pair in res["conflicts"] for f in pair["facts"])
        ok = ok and got_conf == sorted(expect_conf)
    failed += 0 if ok else 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    print(f"       事实 {facts}")
    print(
        f"       status={res['status']} 结论={got or '无'} "
        f"未使用事实={res['unused_facts'] or '无'}"
    )
    if res["conflicts"]:
        for c in res["conflicts"]:
            print(f"       冲突：{c['message']}")
    if not ok:
        print(f"       期望结论 {expect_c} 冲突 {expect_conf}")

print()
print("=" * 70)
if failed:
    print(f"{failed} 个用例未通过")
    sys.exit(1)
print("ALL PASSED")
print("=" * 70)
