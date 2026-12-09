# -*- coding: utf-8 -*-
"""规则库 v2.0 贝叶斯概率推理引擎（Noisy-OR 贝叶斯网络）。

为什么不能直接套经典朴素贝叶斯
------------------------------
v2.0 的 266 个结论**互不排斥** —— 同一台机器可以同时是「电源路径异常」与
「内存接触不良」。经典朴素贝叶斯要求假设互斥并把后验归一化成和为 1，
在这里会强行把并存的多个原因压成互斥竞争，数字失去解释力。
这正是 v1 的 `/api/chat/bayes`（互斥假设归一化）在 v2.0 被下线的原因。

本引擎的模型（真·贝叶斯网络的一种参数化）
----------------------------------------
把每条规则看作结论的一条**充分证据组合**，两层结构：

  ① 单规则激活概率 P_r —— 该规则前提（含否定前提）在当前证据下全部成立的概率

       已观测且与期望一致  → 满足度 1
       已观测且与期望相反  → 规则被否决，P_r = 0
       未观测              → 按先验满足概率 π 折损（最大熵默认 0.5）

       P_r = w_r · π^(未观测前提个数)

     w_r 是**规则置信度**：前提全部成立时结论成立的概率。

  ② 同一结论的多条规则用 Noisy-OR 合并（即 CPT 的紧凑形式）

       P(F) = 1 − Π_{r⇒F} (1 − P_r)

   这等价于一个「结论为其父规则原因的 OR 节点」的贝叶斯网络，
   全概率表由 w_r / π 生成，不是凭空的数字。

参数来源：**不填也能算，填了就生效**
------------------------------------
  · w_r —— 优先取 CSV `probability` 列（人工标定）；为空则按 rule_type 推导（DEFAULT_W）。
  · π   —— 未标定，统一用 DEFAULT_PI。

诚实声明（前端必须照抄，不得包装成「实测概率」）
------------------------------------------------
输出的是「基于规则证据的置信度」，不是设备失效的统计频率。知识库
probability 列全空时，所有数字都由 rule_type 推导，只可用于排序与相对比较。

零第三方依赖。
"""

from __future__ import annotations

import re

try:  # 包内导入
    from .engine_v2 import infer as rule_infer
    from .kb_importer import CONTEXT_SYMBOLS, load
except ImportError:  # 直接运行
    from engine_v2 import infer as rule_infer
    from kb_importer import CONTEXT_SYMBOLS, load


MODEL_NAME = "noisy-or-bayes-v1"

# 规则置信度 w_r 的默认值（按证据强度）—— 仅在 CSV probability 列为空时使用。
# 依据：规则类型越接近「确定性判据」，前提齐备后结论成立的概率越高；
# 边界/风险提示是条件提醒，本身不是故障判断，故最低。
DEFAULT_W = {
    "stage": 0.90,       # 阶段分类：前提齐备基本可定性
    "locating": 0.75,    # 定位支持
    "candidate": 0.70,   # 故障候选
    "exclusion": 0.60,   # 排除支持
    "advice": 0.55,      # 处置建议
    "boundary": 0.45,    # 边界或风险提示，非故障结论
    "other": 0.50,
}

# 未观测前提的默认先验满足概率（最大熵，不偏向成立也不偏向不成立）
DEFAULT_PI = 0.5

# 参与概率输出的证据强度：只有「阶段 / 候选 / 定位」才是「哪里坏了」这个问题的答案。
# 排除支持 / 处置建议 / 边界提示不是原因，混进来会稀释概率分布。
DEFAULT_STRENGTHS = ("candidate", "locating", "stage")

# 低于此概率的结论不返回（避免尾巴拖出几百条 0.001）
DEFAULT_MIN_PROB = 0.03

DISCLAIMER = (
    "prob 为「基于规则证据的置信度」（Noisy-OR 贝叶斯网络，CPT 由规则置信度生成），"
    "不是设备失效的统计频率；结论互不排斥，因此不要求和为 1。"
    "probability 列未标定，数字由规则类型推导，仅用于排序与相对比较。"
)


# ----------------------------------------------------------------------
# 参数
# ----------------------------------------------------------------------
def rule_confidence(rule) -> tuple[float, str]:
    """取规则置信度 w_r → (值, 来源)。来源 'csv' 表示人工标定过。"""
    c = rule.get("confidence")
    if c is not None:
        return float(c), "csv"
    return DEFAULT_W.get(rule.get("strength"), DEFAULT_W["other"]), "default"


def _seq(code: str) -> int:
    digits = re.sub(r"\D", "", code or "")
    return int(digits) if digits else 0


# ----------------------------------------------------------------------
# 单规则激活概率
# ----------------------------------------------------------------------
def rule_activation(rule, state: dict, pi: float = DEFAULT_PI) -> tuple[float, dict]:
    """规则激活概率 = w_r · π^(未观测前提数)；任一前提被否决则为 0。

    state: {symbol: bool}，应已并入上下文符号与正向推理派生出的 F。
    返回 (激活概率, 明细)。
    """
    w, w_source = rule_confidence(rule)
    satisfied, blocked, missing = 0, [], []
    observable_sat = []          # 已满足的「可观测前提」（不含上下文 E1）
    for sym, want in rule["cond"].items():
        if sym in CONTEXT_SYMBOLS:
            satisfied += 1          # 上下文（本案例为台式机）恒成立
            continue
        if sym in state:
            if bool(state[sym]) == bool(want):
                satisfied += 1
                observable_sat.append(sym)
            else:
                blocked.append(sym)
        else:
            missing.append(sym)

    detail = {
        "w": w,
        "w_source": w_source,
        "satisfied": satisfied,
        "satisfied_observable": sorted(observable_sat),
        "required": satisfied + len(missing) + len(blocked),
        "missing": sorted(missing),
        "blocked": sorted(blocked),
    }
    if blocked:
        return 0.0, detail
    return w * (pi ** len(missing)), detail


# ----------------------------------------------------------------------
# 主推理
# ----------------------------------------------------------------------
def infer_probabilities(observations: dict, kb=None, top: int = 10,
                        min_prob: float = DEFAULT_MIN_PROB,
                        strengths=DEFAULT_STRENGTHS,
                        pi: float = DEFAULT_PI) -> dict:
    """在给定观测下，算出各结论的置信度（互不排斥，不归一化为 1）。

    observations: {symbol: True/False}，未给出即「未观测」。
    """
    kb = kb or load()

    known = {k: bool(v) for k, v in (observations or {}).items()}
    for c in CONTEXT_SYMBOLS:
        known.setdefault(c, True)

    # 先用正向引擎把派生的 F 拿到（链式规则的 F 前提要参与计算）
    res = rule_infer(known, kb, near_miss=False)
    derived = {f["conclusion"]: True for f in res["reason_path"]}
    state = dict(known)
    state.update(derived)

    acc = {}
    for rule in kb.rules:
        if rule["strength"] not in strengths:
            continue
        act, det = rule_activation(rule, state, pi)
        node = acc.setdefault(rule["conclude"], {
            "fault_code": rule["conclude"],
            "fault": rule["conclusion_text"],
            "fault_label": kb.label(rule["conclude"]),
            "strength": rule["strength"],
            "rule_type": rule["rule_type"],
            "category": rule["category"],
            "seq": _seq(rule["conclude"]),
            "rules": [],
            "_evidence": set(),
        })
        node["_evidence"].update(det["satisfied_observable"])
        node["rules"].append({
            "rule_id": rule["id"],
            "logic": rule["logic_expression"],
            "activation": round(act, 6),
            "confidence": det["w"],
            "confidence_source": det["w_source"],
            "satisfied": det["satisfied"],
            "required": det["required"],
            "missing": det["missing"],
            "blocked": det["blocked"],
            "verification_steps": rule["verification_steps"],
        })

    calibrated = sum(1 for r in kb.rules if r.get("confidence") is not None)

    # Noisy-OR 合并同结论的多条规则
    scored = []
    for node in acc.values():
        prod = 1.0
        for rr in node["rules"]:
            prod *= (1.0 - rr["activation"])
        node["probability"] = 1.0 - prod
        # 最关键的证据（激活度最高的那条规则），用于解释「为什么是它」
        node["rules"].sort(key=lambda x: -x["activation"])
        node["driver"] = node["rules"][0]
        node["support_count"] = sum(1 for rr in node["rules"] if rr["activation"] > 0)
        # 该结论已被多少项「可观测证据」直接支持。
        # = 0 说明这个概率纯粹由先验推导得来（用户一项相关证据都还没给），
        # 前端必须据此标注「仅供参考 / 先验推测」，不能当真。
        node["matched_evidence"] = sorted(node.pop("_evidence"))
        node.pop("seq", None)
        scored.append(node)

    # 排序：概率降序；同概率时「被更多实际证据支持」的优先（把纯先验推测压后）
    scored.sort(key=lambda x: (-x["probability"], -len(x["matched_evidence"]),
                               x["fault_code"]))

    total = sum(x["probability"] for x in scored) or 1.0
    for x in scored:
        x["probability"] = round(x["probability"], 4)
        x["share"] = round(x["probability"] / total, 4)

    shown = [x for x in scored if x["probability"] >= min_prob][:top]

    leading = shown[0]["probability"] if shown else 0.0
    runner_up = shown[1]["probability"] if len(shown) > 1 else 0.0

    return {
        "status": "ok",
        "model": MODEL_NAME,
        "calibrated_rules": calibrated,
        "total_rules": len(kb.rules),
        "fully_calibrated": calibrated == len(kb.rules),
        "pi": pi,
        "observable_evidence_count": sum(
            1 for k, v in known.items() if k not in CONTEXT_SYMBOLS),
        "considered": len(scored),
        "answers": shown,
        "leading_probability": round(leading, 4),
        "margin": round(leading - runner_up, 4),
        "note": DISCLAIMER,
    }
