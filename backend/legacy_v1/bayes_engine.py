# -*- coding: utf-8 -*-
"""
bayes_engine.py —— 贝叶斯网络推理引擎（v1.1）

算法：互斥单故障假设下的精确枚举。
    P(Θ = h | E) ∝ P(Θ = h) · Π_{e ∈ E} P(e = 观测值 | h)

要点：
1. 假设空间 Θ ∈ {F1, F2, F3, NONE} 互斥且穷尽 ⇒ 归一化后验求和恒为 1。
   （v1.0 的「三个独立边缘概率」会导致和不为 1，前端无法当成分布展示，已废弃。）
2. 证据支持三态：True=已观察到成立 / False=已观察到不成立 / None=未观察。
   未观察的现象其似然贡献为 1，即不参与推理。
3. 网络规模极小，直接枚举 |FAULTS| 个假设即可，不需要通用贝叶斯库。
   故障/现象集合、先验、CPT、父节点**全部来自 knowledge.py**，本文件不含任何硬编码的
   故障编码 —— 在 knowledge.py 里新增故障或现象，本引擎无需改动。
"""

from knowledge import (
    BAYES_PRIORS,
    CPT,
    CONFIDENCE_HIGH,
    CONFIDENCE_MEDIUM,
    FAULTS,
    PARENTS,
    SUGGESTIONS,
)


def _fault_flags(hypothesis: str) -> dict:
    """把「互斥单故障」假设翻译成各故障的布尔取值。

    互斥单故障假设 ⇒ 假设是某个故障时它取 True、其余全部取 False；
    假设是 NONE 时所有故障都取 False。

    ⚠️ 故障集合来自 knowledge.FAULTS，**不硬编码**。
    早期版本把 F1/F2/F3 写死在这里，导致在 knowledge.py 里新增 F4 后
    本函数抛 KeyError、整个贝叶斯推理失效。改成动态生成后再加故障无需动引擎。
    """
    return {code: (code != "NONE" and code == hypothesis) for code in FAULTS}


def _likelihood(symptom: str, observed_state, hypothesis: str) -> float:
    """P(现象=观测值 | 假设)。observed_state 为 None 时视为未观察，返回 1。"""
    if observed_state is None:
        return 1.0

    flags = _fault_flags(hypothesis)
    key = tuple(flags[p] for p in PARENTS[symptom])
    p_true = CPT[symptom][key]
    return p_true if observed_state else (1.0 - p_true)


def infer(evidences: dict) -> dict:
    """
    参数
        evidences: {"E2": True, "E3": True, "E4": False}  —— 只放已观察的现象
    返回
        {
          "posterior": [ {fault_code, fault, prob}, ... ],  # 按概率降序，和为 1
          "suggest": str,
          "confidence": "high" | "medium" | "low",
        }
    """
    weights = {}
    for hypothesis, prior in BAYES_PRIORS.items():
        w = prior
        for symptom, state in evidences.items():
            if symptom in PARENTS:
                w *= _likelihood(symptom, state, hypothesis)
        weights[hypothesis] = w

    total = sum(weights.values())
    if total <= 0:
        # 所有假设似然为 0（理论上不会发生，兜底返回先验）
        posterior = [
            {"fault_code": h, "fault": FAULTS[h]["name"], "prob": round(p, 6)}
            for h, p in sorted(BAYES_PRIORS.items(), key=lambda kv: -kv[1])
        ]
        return {
            "posterior": posterior,
            "suggest": SUGGESTIONS["NONE"],
            "confidence": "low",
        }

    ranked = sorted(weights.items(), key=lambda kv: -kv[1])
    posterior = [
        {"fault_code": h, "fault": FAULTS[h]["name"], "prob": round(w / total, 4)}
        for h, w in ranked
    ]

    top_code, top_prob = ranked[0][0], ranked[0][1] / total
    if top_prob >= CONFIDENCE_HIGH:
        confidence = "high"
    elif top_prob >= CONFIDENCE_MEDIUM:
        confidence = "medium"
    else:
        confidence = "low"

    suggest = SUGGESTIONS["NONE"] if confidence == "low" else SUGGESTIONS[top_code]

    return {"posterior": posterior, "suggest": suggest, "confidence": confidence}


if __name__ == "__main__":
    import json

    for ev in (
        {"E2": True, "E3": True, "E4": True},
        {"E2": True, "E3": True, "E4": False},
        {"E1": True},
        {"E5": True},
    ):
        print("证据:", ev)
        print(json.dumps(infer(ev), ensure_ascii=False, indent=2))
        print("-" * 60)
