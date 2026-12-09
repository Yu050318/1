# -*- coding: utf-8 -*-
"""
rule_engine.py —— 产生式正向链式推理引擎（v1.1）

相对 v1.0 的修复：
1. 「结论」不再是单个字符串。多条规则可能同时命中，改为返回候选结论列表
   （带命中规则、命中事实、优先级），由前端或调用方决定如何呈现。
2. 显式三态匹配：只有「已观察且取值与规则前提一致」的现象才算命中。
   v1.0 的 NOT E4 依赖「没勾选 = 不成立」的闭合世界假设，会把「没注意键盘灯」
   误判成「键盘灯是亮的」，从而稳定误诊为显卡故障。v1.1 要求 E4 必须被显式
   观察为 True 或 False。
3. 新增物理互斥校验：E1(整机无反应) 与 E2(风扇在转) 不可能同时成立。
4. R4 归类为 prediction 规则，不参与诊断，只做「由因推果」的预期现象提示。
"""

from knowledge import (
    FAULTS,
    MUTEX_PAIRS,
    RULES,
    SYMPTOMS,
)

MAX_ITER = 10


def _check_conflicts(facts: dict) -> list:
    """检测物理互斥的现象组合。facts 中只含已观察且取值为 True/False 的现象。"""
    conflicts = []
    for a, b in MUTEX_PAIRS:
        if facts.get(a) is True and facts.get(b) is True:
            conflicts.append(
                {
                    "facts": [a, b],
                    "message": f"{a}({SYMPTOMS[a]['name']}) 与 {b}({SYMPTOMS[b]['name']}) "
                    f"在物理上不可能同时成立，请确认实际现象。",
                }
            )
    return conflicts


def _match(rule: dict, known: dict) -> bool:
    """规则的每一个前提都必须在 known 中被显式满足。"""
    for code, expected in rule["cond"].items():
        if known.get(code) is not expected:
            return False
    return True


def run(facts: dict) -> dict:
    """
    参数
        facts: {"E2": True, "E3": True, "E4": False}
               只放已观察的现象；未观察的不要出现在这里。
    返回
        {
          "status": "ok" | "warning",
          "conclusions": [ {fault_code, fault, rule_id, rule_text, matched_facts, priority} ],
          "reason_path": [str],
          "predictions": [str],
          "conflicts": [ {facts, message} ],
          "unused_facts": [code],
          "truncated": bool,
        }
    """
    conflicts = _check_conflicts(facts)
    if conflicts:
        # 输入自相矛盾时不出结论，交回前端澄清，避免输出看起来「很像那么回事」的错答案。
        return {
            "status": "warning",
            "conclusions": [],
            "reason_path": [],
            "predictions": [],
            "conflicts": conflicts,
            "unused_facts": sorted(facts.keys()),
            "truncated": False,
        }

    # ---- 正向链式推理：把「已观察现象」作为初始事实集 ----
    known = dict(facts)
    fired = []
    truncated = False

    for _ in range(MAX_ITER):
        progressed = False
        for rule in RULES:
            if rule["type"] != "diagnosis":
                continue
            if rule["id"] in {f["rule_id"] for f in fired}:
                continue
            if _match(rule, known):
                fired.append(
                    {
                        "fault_code": rule["conclude"],
                        "fault": FAULTS[rule["conclude"]]["name"],
                        "rule_id": rule["id"],
                        "rule_text": rule["text"],
                        "matched_facts": sorted(rule["cond"].keys()),
                        "priority": rule["priority"],
                    }
                )
                known[rule["conclude"]] = True
                progressed = True
        if not progressed:
            break
    else:
        truncated = True  # 达到迭代上限仍未收敛，理论上不会发生

    fired.sort(key=lambda f: (f["priority"], f["rule_id"]))
    reason_path = [f"{f['rule_id']} 命中 ⇒ {f['fault_code']} {f['fault']}" for f in fired]

    # ---- 预测规则：由已推出的故障推断预期现象，仅作提示，不作为诊断依据 ----
    predictions = []
    for rule in RULES:
        if rule["type"] != "prediction":
            continue
        fault_code = next(iter(rule["cond"]))
        if known.get(fault_code) is True:
            predictions.append(
                f"若判定为 {fault_code} {FAULTS[fault_code]['name']}，则预期出现 "
                f"{rule['conclude']}({SYMPTOMS[rule['conclude']]['name']})"
            )

    used = set()
    for f in fired:
        used.update(f["matched_facts"])
    unused_facts = sorted([c for c in facts if c not in used])

    return {
        "status": "ok",
        "conclusions": fired,
        "reason_path": reason_path,
        "predictions": predictions,
        "conflicts": [],
        "unused_facts": unused_facts,
        "truncated": truncated,
    }


if __name__ == "__main__":
    import json

    cases = [
        {"E2": True, "E3": True, "E4": True},
        {"E2": True, "E3": True, "E4": False},
        {"E1": True},
        {"E1": True, "E2": True},          # 互斥
        {"E2": True, "E3": True},          # E4 未观察 —— v1.0 会误判为 F3
    ]
    for c in cases:
        print("事实:", c)
        print(json.dumps(run(c), ensure_ascii=False, indent=2))
        print("-" * 60)
