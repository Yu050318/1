# -*- coding: utf-8 -*-
"""
validate_kb.py —— 知识库自检工具

用途：知识库里的现象、故障、规则、先验、CPT 是由人手工补充的。
      任何人改完 knowledge.py，**先跑这个脚本**，确认没写坏再提交。

    python validate_kb.py

检查项：
  [E] 错误 —— 会导致程序报错或静默给出错误结论，必须修
  [W] 警告 —— 不致命，但很可能是笔误

退出码：有 E 级问题时返回 1（方便挂到 CI / pre-commit）。
"""

import itertools
import sys

import knowledge as K

ERRORS = []
WARNINGS = []


def err(msg):
    ERRORS.append(msg)


def warn(msg):
    WARNINGS.append(msg)


def check_symptoms():
    if not K.SYMPTOMS:
        err("SYMPTOMS 为空。")
        return
    seen = set()
    for code, meta in K.SYMPTOMS.items():
        if not isinstance(code, str) or not code.startswith("E"):
            err(f"现象编码 {code!r} 不符合 E 开头约定。")
        if code in seen:
            err(f"现象编码重复：{code}")
        seen.add(code)
        if not meta.get("name"):
            err(f"现象 {code} 缺少 name。")
        aliases = meta.get("aliases")
        if aliases is not None and not isinstance(aliases, list):
            err(f"现象 {code} 的 aliases 必须是列表。")


def check_faults():
    if "NONE" not in K.FAULTS:
        err("FAULTS 缺少 NONE 桶。贝叶斯模型依赖它承接「以上均不成立」，缺了会导致归一化后语义错误。")
    for code, meta in K.FAULTS.items():
        if code != "NONE" and not str(code).startswith("F"):
            err(f"故障编码 {code!r} 不符合 F 开头约定。")
        if not meta.get("name"):
            err(f"故障 {code} 缺少 name。")


def check_suggestions():
    for code in K.FAULTS:
        if code not in K.SUGGESTIONS:
            warn(f"故障 {code} 没有对应的 SUGGESTIONS 文案，命中时会返回空建议。")
    for code in K.SUGGESTIONS:
        if code not in K.FAULTS:
            warn(f"SUGGESTIONS 里的 {code} 不在 FAULTS 中，是不会被用到的死文案。")


def check_mutex():
    for pair in K.MUTEX_PAIRS:
        if len(pair) != 2:
            err(f"MUTEX_PAIRS 条目 {pair} 必须恰好包含两个现象编码。")
            continue
        a, b = pair
        if a == b:
            err(f"MUTEX_PAIRS 条目 {pair} 自己和自己互斥。")
        for c in (a, b):
            if c not in K.SYMPTOMS:
                err(f"MUTEX_PAIRS 引用了不存在的现象 {c}。")


def check_priors():
    keys = set(K.BAYES_PRIORS)
    expected = set(K.FAULTS)
    if keys != expected:
        err(f"BAYES_PRIORS 与 FAULTS 的编码集合不一致。多出 {keys - expected}，缺少 {expected - keys}。")
        return
    for code, p in K.BAYES_PRIORS.items():
        if not isinstance(p, (int, float)):
            err(f"先验 {code} 不是数字：{p!r}")
        elif not (0 <= p <= 1):
            err(f"先验 {code}={p} 超出 [0,1]。")
    total = sum(v for v in K.BAYES_PRIORS.values() if isinstance(v, (int, float)))
    if abs(total - 1.0) > 1e-6:
        err(f"先验概率之和 = {total}，必须等于 1.000000。")
    else:
        print(f"  · 先验之和 = {total:.6f} ✓")


def check_cpt():
    for sym, parents in K.PARENTS.items():
        if sym not in K.SYMPTOMS:
            err(f"PARENTS 里的 {sym} 不是已定义的现象。")
        for p in parents:
            if p not in K.FAULTS:
                err(f"PARENTS[{sym}] 引用了不存在的故障 {p}。")

    for sym in K.SYMPTOMS:
        if sym not in K.PARENTS:
            err(f"现象 {sym} 没有在 PARENTS 中声明父节点（哪怕没有父节点也要写空元组）。")
            continue
        if sym not in K.CPT:
            err(f"现象 {sym} 缺少 CPT。")
            continue

        parents = K.PARENTS[sym]
        expected_keys = set(itertools.product([True, False], repeat=len(parents)))
        actual_keys = set(K.CPT[sym].keys())
        missing = expected_keys - actual_keys
        extra = actual_keys - expected_keys
        if missing:
            err(
                f"现象 {sym} 的 CPT 缺少组合 {sorted(missing)}。"
                f"父节点 {parents} 共 {len(parents)} 个，需要 2^{len(parents)}={len(expected_keys)} 行。"
            )
        if extra:
            err(f"现象 {sym} 的 CPT 存在多余组合 {sorted(extra)}，元数与父节点个数不符。")
        for k, v in K.CPT[sym].items():
            if not isinstance(v, (int, float)):
                err(f"CPT {sym}{k} 不是数字：{v!r}")
            elif not (0 <= v <= 1):
                err(f"CPT {sym}{k} = {v} 超出 [0,1]。")


def check_rules():
    ids = set()
    cond_signature = {}
    for rule in K.RULES:
        rid = rule.get("id")
        if not rid:
            err(f"规则缺少 id：{rule}")
            continue
        if rid in ids:
            err(f"规则 id 重复：{rid}")
        ids.add(rid)

        rtype = rule.get("type")
        if rtype not in ("diagnosis", "prediction"):
            err(f"规则 {rid} 的 type={rtype!r} 非法，只能是 diagnosis 或 prediction。")
            continue

        cond = rule.get("cond")
        if not isinstance(cond, dict) or not cond:
            err(f"规则 {rid} 的 cond 必须是非空字典。")
            continue
        for code, expected in cond.items():
            if not isinstance(expected, bool):
                err(f"规则 {rid} 的前提 {code} 取值必须是 True/False，当前是 {expected!r}。")
            if code not in K.SYMPTOMS and code not in K.FAULTS:
                err(f"规则 {rid} 引用了未定义的现象/故障编码 {code}。")

        conclude = rule.get("conclude")
        if not conclude:
            err(f"规则 {rid} 缺少 conclude。")
            continue

        if rtype == "diagnosis":
            if conclude not in K.FAULTS:
                err(f"诊断规则 {rid} 的结论 {conclude} 不在 FAULTS 中。")
            elif conclude == "NONE":
                err(f"诊断规则 {rid} 不能把结论定为 NONE（NONE 只属于贝叶斯模型的假设桶）。")
            bad = [c for c in cond if c in K.FAULTS]
            if bad:
                warn(
                    f"诊断规则 {rid} 的前提里出现了故障 {bad} —— 诊断规则应当只由现象触发。"
                    f"如果这是「故障→故障」的推理，请确认是否应归类为 prediction。"
                )
        else:  # prediction
            if conclude not in K.SYMPTOMS:
                err(f"预测规则 {rid} 的结论 {conclude} 不在 SYMPTOMS 中。")
            bad = [c for c in cond if c in K.SYMPTOMS]
            if bad:
                warn(f"预测规则 {rid} 的前提里出现了现象 {bad}，预测规则应当由故障触发。")

        if not isinstance(rule.get("priority"), int):
            warn(f"规则 {rid} 的 priority 建议写整数。")

        if rtype == "diagnosis":
            sig = frozenset((c, v) for c, v in cond.items())
            if sig in cond_signature and cond_signature[sig] != conclude:
                err(
                    f"规则 {rid} 与 {cond_signature[sig]} 的前提完全相同但结论不同，后者永远不会生效。"
                )
            cond_signature[sig] = rid

    # 孤儿预测规则：结论为故障的规则若永远不会被任何诊断规则推出，则预测规则永远不触发
    derivable = {r["conclude"] for r in K.RULES if r.get("type") == "diagnosis"}
    for rule in K.RULES:
        if rule.get("type") != "prediction":
            continue
        trigger = next(iter(rule.get("cond", {})), None)
        if trigger and trigger not in derivable:
            warn(
                f"预测规则 {rule['id']} 依赖 {trigger}，但没有任何诊断规则能推出 {trigger}，它永远不会触发。"
            )


def check_engine_smoke():
    """冒烟测试：确认两个推理引擎能真正跑通当前知识库。

    这一项防的是「知识库本身合规、引擎却跑不动」的情况。
    典型场景：在 FAULTS 里新增了 F4，并让某个现象的 PARENTS 指向 F4，
    但引擎里某处硬编码了 F1~F3 —— 此时所有结构检查全过，一推理就 KeyError。
    这种错误必须在自检阶段拦下来，而不是等上线后被用户触发。
    """
    import bayes_engine
    import rule_engine

    # 1) 逐个现象单独喂给贝叶斯引擎：任何现象都无法让引擎抛异常。
    #    这是最能暴露「引擎不认识某个新故障」的探测方式 ——
    #    因为只有当某个现象的 PARENTS 指向了引擎不认识的故障时才会炸。
    for sym in K.SYMPTOMS:
        for state in (True, False):
            try:
                bayes_engine.infer({sym: state})
            except Exception as e:  # noqa: BLE001
                parents = K.PARENTS.get(sym, ())
                err(
                    f"贝叶斯引擎在处理现象 {sym}={state} 时抛异常：{type(e).__name__}: {e}。"
                    f"该现象的父节点为 {parents} —— 常见原因是引擎里硬编码了故障集合，"
                    f"而你在 FAULTS 中新增了故障。"
                )
                return

    # 2) 全量证据：后验必须覆盖 FAULTS 全部编码，且归一化为 1。
    mutex_codes = {c for pair in K.MUTEX_PAIRS for c in pair}
    safe_facts = {s: True for s in K.SYMPTOMS if s not in mutex_codes}
    try:
        res = bayes_engine.infer(safe_facts)
    except Exception as e:  # noqa: BLE001
        err(f"贝叶斯引擎在「全部现象成立」时抛异常：{type(e).__name__}: {e}")
        return

    codes = [i["fault_code"] for i in res.get("posterior", [])]
    if set(codes) != set(K.FAULTS):
        err(f"贝叶斯后验返回的故障集合 {sorted(codes)} 与 FAULTS {sorted(K.FAULTS)} 不一致。")
    total = sum(i["prob"] for i in res.get("posterior", []))
    if abs(total - 1.0) > 1e-3:
        err(f"贝叶斯后验之和 = {total:.6f}，互斥假设下必须归一化为 1。")

    # 3) 规则引擎：空输入与满输入都不能抛异常。
    for facts, tag in (({}, "空输入"), (safe_facts, "全部现象成立")):
        try:
            rule_engine.run(facts)
        except Exception as e:  # noqa: BLE001
            err(f"规则引擎在「{tag}」时抛异常：{type(e).__name__}: {e}")
            return


def check_rule_bayes_consistency():
    """交叉校验：把每条诊断规则的前提当成证据喂给贝叶斯网络，
    规则结论应当就是贝叶斯的 top-1。不一致通常意味着 CPT 需要调。"""
    import bayes_engine

    for rule in K.RULES:
        if rule.get("type") != "diagnosis":
            continue
        evidences = {c: v for c, v in rule["cond"].items() if c in K.SYMPTOMS}
        if not evidences:
            continue
        try:
            res = bayes_engine.infer(evidences)
        except Exception as e:  # noqa: BLE001
            # 网络本身残缺时不能让它把自检过程带崩，降级成一条警告。
            warn(
                f"规则 {rule['id']} 的一致性校验无法完成："
                f"{type(e).__name__}: {e}（通常是 CPT 缺项导致的）"
            )
            continue
        if not res.get("posterior"):
            continue
        top = res["posterior"][0]
        if top["fault_code"] != rule["conclude"]:
            warn(
                f"规则 {rule['id']} 推 {rule['conclude']}，但同一组证据下贝叶斯 top-1 是 "
                f"{top['fault_code']}（{top['prob']:.4f}）。规则与概率模型指向不一致，建议核对 CPT。"
            )


def main():
    print("=" * 70)
    print(f"知识库自检　KB_VERSION = {K.KB_VERSION}")
    print("=" * 70)

    # 任何一步抛异常都不能吞掉已收集到的问题 —— 报告必须在 finally 里输出。
    try:
        check_symptoms()
        check_faults()
        check_suggestions()
        check_mutex()
        check_priors()
        check_cpt()
        check_rules()

        if ERRORS:
            warn("已检测到结构性错误，跳过「引擎冒烟测试」与「规则 ↔ 贝叶斯」一致性交叉校验。")
        else:
            check_engine_smoke()
            check_rule_bayes_consistency()
    except Exception as e:  # noqa: BLE001
        err(f"自检过程本身异常退出（通常意味着知识库结构已破损）：{type(e).__name__}: {e}")

    print(f"\n现象 {len(K.SYMPTOMS)} 个 ｜ 故障 {len(K.FAULTS)} 个 ｜ 规则 {len(K.RULES)} 条")

    if WARNINGS:
        print(f"\n警告 {len(WARNINGS)} 项：")
        for w in WARNINGS:
            print(f"  [W] {w}")
    if ERRORS:
        print(f"\n错误 {len(ERRORS)} 项：")
        for e in ERRORS:
            print(f"  [E] {e}")
        print("\n自检未通过。")
        return 1

    print("\n自检通过。" + ("（有警告，建议看一眼）" if WARNINGS else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
