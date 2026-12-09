# -*- coding: utf-8 -*-
"""bayes_v2 自检：把 Noisy-OR 贝叶斯网络的每条性质钉死。

运行：
    python backend/kb_v2/test_bayes.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kb_v2 import load                                        # noqa: E402
from kb_v2.bayes_v2 import (                                  # noqa: E402
    DEFAULT_PI, DEFAULT_W, infer_probabilities, rule_activation, rule_confidence,
)
from kb_v2.kb_importer import _parse_probability              # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name}   {extra}")


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


KB = load()
RULES = KB.rules_by_id


def find_rule(*preds):
    for r in KB.rules:
        if all(r["cond"].get(s) == w for s, w in preds):
            return r
    return None


print("=" * 66)
print("① probability 列的解析（不填也能算 / 填了就生效）")
print("=" * 66)
check('"" → None（未标定）', _parse_probability("") is None)
check("None → None", _parse_probability(None) is None)
check('"0.7" → 0.7', _parse_probability("0.7") == 0.7)
check('"70%" → 0.7', _parse_probability("70%") == 0.7)
check('"70" → 0.7（>1 视作百分数）', _parse_probability("70") == 0.7)
check('"1" → 1.0', _parse_probability("1") == 1.0)
check('"0" → None（无意义）', _parse_probability("0") is None)
check('"abc" → None', _parse_probability("abc") is None)
check('"120%" → None（越界）', _parse_probability("120%") is None)

print()
print("=" * 66)
print("② 当前知识库的标定状态（已知：probability 列全空）")
print("=" * 66)
calibrated = [r for r in KB.rules if r.get("confidence") is not None]
check("probability 列当前全空", len(calibrated) == 0, f"实测 {len(calibrated)} 条有值")
check("未标定时 w 走默认值", rule_confidence(
    find_rule(("E12", True))) [0] == DEFAULT_W["candidate"])

print()
print("=" * 66)
print("③ 单规则激活概率 P_r = w · π^未观测数")
print("=" * 66)
r5 = RULES.get("R5")
check("R5 存在（F5 自检/显示链路）", r5 is not None)
if r5 is None:
    print("  ！R5 缺失，跳过后续 R5 断言")
    sys.exit(1)

# R5: E1 ∧ E12 ∧ E11 ∧ E13 ⇒ F5，共 4 前提（E1 是上下文，恒满足）
cond_n = len(r5["cond"])
check("R5 有 4 个前提", cond_n == 4, f"实测 {cond_n}")

act0, d0 = rule_activation(r5, {"E1": True})
# 3 个非上下文前提全部未观测 → 0.7 · 0.5^3
check("全未观测 → w·π^3", approx(act0, 0.7 * 0.5 ** 3),
      f"实测 {act0:.6f} 期望 {0.7 * 0.5 ** 3:.6f}")
check("明细标注 required=4", d0["required"] == 4, f"实测 {d0['required']}")
check("明细列出 3 项缺失", len(d0["missing"]) == 3, f"实测 {d0['missing']}")

act1, d1 = rule_activation(r5, {"E1": True, "E12": True, "E11": True})
check("满足 2 项、缺 1 项 → w·π^1", approx(act1, 0.7 * 0.5),
      f"实测 {act1:.6f} 期望 {0.7 * 0.5:.6f}")

act2, d2 = rule_activation(r5, {"E1": True, "E12": True, "E11": True, "E13": True})
check("前提全满足 → P_r = w", approx(act2, 0.7), f"实测 {act2:.6f}")

act3, d3 = rule_activation(r5, {"E1": True, "E12": True, "E11": True, "E13": False})
check("前提被否决 → P_r = 0", approx(act3, 0.0), f"实测 {act3:.6f}")
check("被否决的符号进 blocked", d3["blocked"] == ["E13"], f"实测 {d3['blocked']}")

print()
print("=" * 66)
print("④ 否定前提的方向（¬E 只在 E 确知为 False 时满足）")
print("=" * 66)
r1 = RULES.get("R1")
if r1 is None:
    check("R1 存在", False)
else:
    neg = {s: w for s, w in r1["cond"].items() if w is False}
    check("R1 含否定前提", len(neg) >= 1, f"实测 {neg}")
    # E2 成立、E3/E4/E5 确知为 False → 前提应全部满足
    full = {s: w for s, w in r1["cond"].items()}
    act, det = rule_activation(r1, full)
    check("否定前提按期望值满足 → P_r = w", approx(act, DEFAULT_W["stage"]),
          f"实测 {act:.6f}")
    # 把某个否定前提翻成 True → 规则被否决
    bad = dict(full)
    k = next(iter(neg))
    bad[k] = True
    act_b, det_b = rule_activation(r1, bad)
    check(f"否定前提被违反（{k}=True）→ P_r = 0", approx(act_b, 0.0), f"实测 {act_b:.6f}")

print()
print("=" * 66)
print("⑤ Noisy-OR 合并：同结论多规则")
print("=" * 66)
a1, a2 = 0.6, 0.5
merged = 1 - (1 - a1) * (1 - a2)
check("合并后 > 任一单条", merged > max(a1, a2), f"实测 {merged:.4f}")
check("合并后 < 1（不会因叠加而必然）", merged < 1.0)
check("两条独立证据合并 = 1-(1-a1)(1-a2)", approx(merged, 0.8), f"实测 {merged:.4f}")

print()
print("=" * 66)
print("⑥ 端到端：结论互不排斥、不归一化为 1")
print("=" * 66)
res = infer_probabilities({}, KB)
check("返回 status=ok", res["status"] == "ok")
check("模型名正确", res["model"] == "noisy-or-bayes-v1")
check("标注 calibrated_rules=0", res["calibrated_rules"] == 0)
check("标注 fully_calibrated=False", res["fully_calibrated"] is False)
check("带 disclaimer 说明", "置信度" in res["note"])
answers = res["answers"]
check("无证据时仍有先验排序（非空）", len(answers) > 0, f"实测 {len(answers)}")

probs = [a["probability"] for a in answers]
check("按概率降序排列", probs == sorted(probs, reverse=True), f"{probs[:5]}")
check("概率均 < 1（无证据不得出必然）", all(p < 1.0 for p in probs))
check("概率互不排斥（和不强等于 1）",
      not approx(sum(p for p in probs if p > 0.03), 1.0, tol=1e-3))

print()
print("=" * 66)
print("⑦ 证据越多，目标结论概率越高（单调性）")
print("=" * 66)


def p_of_f5(ev):
    """取 F5 的概率（top 放开到全量，避免被截断）。"""
    for a in infer_probabilities(ev, KB, top=999)["answers"]:
        if a["fault_code"] == "F5":
            return a
    return None


a_none = p_of_f5({})
a_half = p_of_f5({"E12": True, "E11": True})
a_full = p_of_f5({"E12": True, "E11": True, "E13": True})
check("F5 三档均被返回", None not in (a_none, a_half, a_full),
      f"none={a_none and a_none['probability']} "
      f"half={a_half and a_half['probability']} "
      f"full={a_full and a_full['probability']}")
if None not in (a_none, a_half, a_full):
    check("无证据 < 半满足", a_none["probability"] < a_half["probability"],
          f"{a_none['probability']} < {a_half['probability']}")
    check("半满足 < 全满足", a_half["probability"] < a_full["probability"],
          f"{a_half['probability']} < {a_full['probability']}")
    check("全满足 → P = w(candidate) = 0.7", approx(a_full["probability"], 0.7, 1e-3),
          f"实测 {a_full['probability']}")
    check("无证据时 matched_evidence 为空（纯先验）",
          a_none["matched_evidence"] == [], f"实测 {a_none['matched_evidence']}")
    check("半满足时 matched_evidence = [E11,E12]",
          a_half["matched_evidence"] == ["E11", "E12"],
          f"实测 {a_half['matched_evidence']}")
    check("全满足时 matched_evidence = [E11,E12,E13]",
          a_full["matched_evidence"] == ["E11", "E12", "E13"],
          f"实测 {a_full['matched_evidence']}")

res0 = infer_probabilities({}, KB)
check("无证据时 observable_evidence_count = 0",
      res0["observable_evidence_count"] == 0,
      f"实测 {res0['observable_evidence_count']}")
res3 = infer_probabilities({"E12": True, "E11": True, "E91": True}, KB)
check("三证据时 observable_evidence_count = 3",
      res3["observable_evidence_count"] == 3,
      f"实测 {res3['observable_evidence_count']}")

print()
print("=" * 66)
print("⑧ 排除类结论不参与「原因」概率（边界/排除/处置不混入）")
print("=" * 66)
kinds = {a["strength"] for a in answers}
check("只含 candidate / locating / stage", kinds <= {"candidate", "locating", "stage"},
      f"实测 {kinds}")
check("不含 boundary", "boundary" not in kinds)

print()
print("=" * 66)
print(f"结果：{PASS} 通过 / {FAIL} 失败")
print("=" * 66)
sys.exit(1 if FAIL else 0)
