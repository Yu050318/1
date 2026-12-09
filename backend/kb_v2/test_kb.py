# -*- coding: utf-8 -*-
"""kb_v2 转正后的完整回归：知识层 + 引擎 + overlay 补充分支。

分 10 组：
  T0  载入与规模（276 原始 + 7 补充）
  T1  单跳触发                E → F
  T2  链式（多跳）             E → F阶段 → F候选
  T3  三值语义                ¬E 只在 E 确知为 False 时成立
  T4  反向问询                给目标 F，产出「还缺哪些 E」
  T5  边界 / 冲突             不把「正常」和「故障候选」混为一谈
  T6  overlay 补充分支        7 条全部分别可触发
  T7  对照组（关键）          关闭 overlay 后，同样证据推不出这些结论
  T8  部分命中（near_miss）   只差 1~2 项证据时给出接近结论与补采建议
  T9  现象搜索（模糊：乱序/跳字/多词）与分诊入口

零第三方依赖。运行：
    cd backend
    python -m kb_v2.test_kb        （或在 kb_v2 目录内 python test_kb.py）
"""

import sys

try:
    from .engine_v2 import ask, infer, search, triage
    from .kb_importer import KnowledgeBase, load
except ImportError:  # 直接运行脚本时
    from engine_v2 import ask, infer, search, triage
    from kb_importer import KnowledgeBase, load

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"   → {detail}" if detail and not cond else ""))


def codes(res):
    return {c["fault_code"] for g in res["conclusions"].values() for c in g}


def main():
    kb = load()
    print("=" * 76)
    print("kb_v2 转正回归（知识层 + 引擎 + overlay）")
    print("=" * 76)

    # ---------------- T0 载入 ----------------
    print("\nT0 载入与规模")
    check("正向规则 = 276 原始 + 7 补充 = 283", kb.meta["forward_rules"] == 283,
          f"实际 {kb.meta['forward_rules']}")
    check("overlay 已生效", kb.overlay_applied and kb.meta["overlay_rules"] == 7)
    check("新增符号 E624~E630 已注册", all(kb.label(f"E{i}") != f"E{i}" for i in range(624, 631)))
    check("主库符号未被 overlay 覆盖(E1 仍是上下文)", kb.symbol_source.get("E1") == "csv")

    # ---------------- T1 单跳 ----------------
    print("\nT1 单跳触发")
    r = infer({"E12": True, "E11": True, "E13": True}, kb)
    got = codes(r)
    check("风扇转+无画面+POST未知 ⇒ F5", "F5" in got, f"实际 {sorted(got)}")
    check("未误触发无关结论", len(got) == 1, f"实际 {sorted(got)}")

    # ---------------- T2 链式 ----------------
    print("\nT2 链式（多跳）推理")
    ev = {"E2": True, "E3": False, "E4": False, "E5": False, "E23": True}
    r = infer(ev, kb)
    got = codes(r)
    check("第1跳 F1 阶段：疑似不上电", "F1" in got, f"实际 {sorted(got)}")
    check("第2跳 F11 候选：外部供电路径异常（R11 用 F1 作前提）", "F11" in got, f"实际 {sorted(got)}")
    check("R11 记录使用了 F 前提", any(
        "F1" in f["uses_f_premise"] for f in r["reason_path"] if f["rule_id"] == "R11"))

    # ---------------- T3 三值 ----------------
    print("\nT3 三值语义（¬E 需 E 确知为 False）")
    g_false = codes(infer({"E16": True, "E17": False}, kb))
    g_unknown = codes(infer({"E16": True}, kb))
    g_true = codes(infer({"E16": True, "E17": True}, kb))
    check("E17 确知 False ⇒ 触发 F7", "F7" in g_false, f"实际 {sorted(g_false)}")
    check("E17 未观测 ⇒ 不触发 F7（未知≠false）", "F7" not in g_unknown, f"实际 {sorted(g_unknown)}")
    check("E17 确知 True ⇒ 不触发 F7", "F7" not in g_true, f"实际 {sorted(g_true)}")

    # ---------------- T4 反向问询 ----------------
    print("\nT4 反向问询")
    a = ask("F11", {"E1": True}, kb)
    b11 = [b for b in a["branches"] if b["rule_id"] == "R11"]
    check("F11 有反向分支", len(a["branches"]) >= 1, f"分支数 {len(a['branches'])}")
    check("分支列出未满足前提", any(b["unknown"] for b in a["branches"]))
    check("已满足时 already_satisfied=True",
          ask("F5", {"E11": True, "E12": True, "E13": True}, kb)["already_satisfied"])
    check("ask 支持中文目标", ask("内存接触异常", {}, kb)["goal"] == "F51")

    # ---------------- T5 边界 / 冲突 ----------------
    print("\nT5 边界与冲突")
    r = infer({"E18": True, "E8": True}, kb)
    b8 = {c["fault_code"] for c in r["conclusions"]["boundary"]}
    check("正常自检轮询 ⇒ F8 归入 boundary", "F8" in b8, f"boundary={sorted(b8)}")
    check("F8 未被当成故障候选",
          "F8" not in {c["fault_code"] for c in r["conclusions"]["candidate"]})

    # ---------------- T6 overlay 分支可触发 ----------------
    print("\nT6 overlay 补充分支（7 条各自独立可触发）")
    cases = [
        ("F51", "内存接触异常",      {"E91": True, "E624": True},              "R53-O1"),
        ("F12", "电源线或其接触异常", {"F1": True, "E625": True},               "R12-O1"),
        ("F14", "UPS或插排输出异常",  {"F1": True, "E27": True, "E626": True},  "R14-O1"),
        ("F29", "显卡初始化路径异常", {"E55": True, "E56": True, "E627": True}, "R29-O1"),
        ("F99", "存储控制器驱动缺失", {"E170": True, "E227": True, "E228": True, "E628": True}, "R102-O1"),
        ("F142", "CPU风扇供电连接异常", {"E326": False, "E328": True, "E629": True}, "R146-O1"),
        ("F26", "按钮路径或主板启动控制异常", {"E54": True, "E630": True},      "R26-O1"),
    ]
    for code, name, ev, rid in cases:
        r = infer(ev, kb)
        hit = code in codes(r)
        used = any(f["rule_id"] == rid for f in r["reason_path"])
        check(f"{code} {name} ← {rid} 可触发", hit and used,
              f"命中={hit} 用到{rid}={used} 实际{sorted(codes(r))}")
        # 触发的确实标记为 overlay
        rec = next((f for f in r["reason_path"] if f["rule_id"] == rid), None)
        check(f"  {rid} 标记 source=overlay", bool(rec) and rec["source"] == "overlay")

    # ---------------- T7 对照组：关掉 overlay ----------------
    print("\nT7 对照组：关闭 overlay 后，同样证据应推不出上述结论")
    kb_plain = KnowledgeBase(with_overlay=False)
    check("关闭 overlay 后规则数回到 276", kb_plain.meta["forward_rules"] == 276,
          f"实际 {kb_plain.meta['forward_rules']}")
    missed = []
    for code, name, ev, rid in cases:
        if code in codes(infer(ev, kb_plain)):
            missed.append(code)
    check("7 个结论在无 overlay 时全部推不出（证明分支真的新增了路径）",
          not missed, f"仍能推出: {missed}")
    # 原始路径依然可用（overlay 没有破坏原分支）
    orig = codes(infer({"E91": True, "E113": True}, kb))
    check("原有路径 E91+E113 ⇒ F51 仍可用（未被 overlay 破坏）", "F51" in orig,
          f"实际 {sorted(orig)}")

    # ---------------- T8 部分命中 ----------------
    print("\nT8 部分命中（near_miss）")
    r = infer({"E12": True, "E11": True}, kb)      # 差 E13
    nm = {x["conclusion"]: x for x in r["near_misses"]}
    check("F5 出现在 near_miss（差 E13）", "F5" in nm, f"实际 {sorted(nm)[:8]}")
    if "F5" in nm:
        gap_syms = {g["symbol"] for g in nm["F5"]["gap"]}
        check("F5 的缺口正是 E13", gap_syms == {"E13"}, f"实际 {gap_syms}")
    check("near_miss 不包含「零证据支持」的项",
          all(x["satisfied_count"] >= 1 for x in r["near_misses"]))
    check("补采建议里只有 E 类现象",
          all(q["symbol"].startswith("E") for q in r["questions"]),
          f"实际 {[q['symbol'] for q in r['questions']]}")
    check("near_miss 数量收敛（<=15，且按缺口排序）", len(r["near_misses"]) <= 15,
          f"实际 {len(r['near_misses'])}")
    check("near_miss 首条缺口最少（gap=1 排在 gap=2 之前）",
          all(r["near_misses"][i]["gap_count"] <= r["near_misses"][i + 1]["gap_count"]
              for i in range(len(r["near_misses"]) - 1)))

    # ---------------- T9 搜索 / 分诊 ----------------
    print("\nT9 现象搜索（模糊匹配）与分诊入口")
    hits = search("内存", kb, kinds=("E",), limit=5)
    check("搜索「内存」返回结果", len(hits) > 0)
    check("搜索结果全是 E 类", all(h["symbol"].startswith("E") for h in hits))
    check("按 code 精确搜索 E624 命中第一条",
          search("E624", kb, kinds=("E",), limit=3)[0]["symbol"] == "E624")
    check("空查询返回空", search("", kb, kinds=("E",), limit=5) == [])
    check("纯空白返回空", search("   ", kb, kinds=("E",), limit=5) == [])

    r_sub = search("风扇", kb, kinds=("E",), limit=5)
    check("普通子串命中不标记 fuzzy", len(r_sub) > 0 and all(not h["fuzzy"] for h in r_sub),
          f"实际 {[(h['symbol'], h['fuzzy']) for h in r_sub]}")
    check("命中结果带高亮位置 marks", all(h["marks"] for h in r_sub))

    r_pre = search("E9", kb, kinds=("E",), limit=10)
    check("「E9」只返回 E9x 前缀族",
          len(r_pre) > 0 and all(h["symbol"].lower().startswith("e9") for h in r_pre),
          f"实际 {[h['symbol'] for h in r_pre]}")

    r_swap = search("扇风", kb, kinds=("E",), limit=5)
    check("乱序「扇风」命中「风扇」类标签",
          len(r_swap) > 0 and all("风" in h["label"] and "扇" in h["label"] for h in r_swap),
          f"实际 {[h['label'] for h in r_swap]}")
    check("乱序命中被标记为 fuzzy", all(h["fuzzy"] for h in r_swap))

    r_skip = search("内识", kb, kinds=("E",), limit=5)
    check("跳字「内识」命中（保序子序列）",
          len(r_skip) > 0 and all("内" in h["label"] and "识" in h["label"] for h in r_skip),
          f"实际 {[h['label'] for h in r_skip]}")

    r_multi = search("风扇 转", kb, kinds=("E",), limit=5)
    check("多词 AND：「风扇 转」两词都需命中",
          len(r_multi) > 0 and all("风扇" in h["label"] and "转" in h["label"] for h in r_multi),
          f"实际 {[h['label'] for h in r_multi]}")
    check("互斥多词返回空", search("风扇 显卡 蓝屏", kb, kinds=("E",), limit=5) == [])

    tr = triage(kb)
    check("分诊入口含阶段分类规则（>=4 条）", len(tr["stages"]) >= 4, f"实际 {len(tr['stages'])}")
    check("分诊入口含 22 个类别", len(tr["categories"]) == 22, f"实际 {len(tr['categories'])}")

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 76)
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        for f in FAIL:
            print("   FAIL:", f)
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
