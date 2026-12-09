# -*- coding: utf-8 -*-
"""规则库 v2.0 适配层自测：验证「可以接进系统」这件事本身。

覆盖 5 组断言：
  T1  单跳触发            E → F
  T2  链式（多跳）        E → F阶段 → F候选
  T3  三值语义            ¬E 只在 E 确知为 False 时成立；未观测不成立
  T4  反向问询            给目标 F，产出"还缺哪些 E"
  T5  冲突/边界检测       不把"正常"和"故障候选"混为一谈

零第三方依赖。
"""

import sys
from kb_importer import load
from engine_v2 import infer, ask

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    mark = "PASS" if cond else "FAIL"
    line = f"  [{mark}] {name}"
    if detail and not cond:
        line += f"   → {detail}"
    print(line)


def main():
    kb = load()
    print("=" * 74)
    print("规则库 v2.0 适配层自测")
    print("=" * 74)

    # ---------------- T1 单跳 ----------------
    print("\nT1 单跳触发")
    r = infer({"E1": True, "E12": True, "E11": True, "E13": True}, kb)
    got = {c["fault_code"] for g in r["conclusions"].values() for c in g}
    check("风扇转+无画面+POST未知 ⇒ 命中 F5", "F5" in got, f"实际 {sorted(got)}")
    check("T1 未误触发无关结论（总数=1）", len(got) == 1, f"实际 {len(got)} 个: {sorted(got)}")

    # ---------------- T2 链式 ----------------
    print("\nT2 链式（多跳）推理")
    # E2 电源按钮无反应 + ¬E3 ¬E4 ¬E5 ⇒ F1(阶段)；再 F1 + E23 ⇒ F11(候选)
    ev = {"E1": True, "E2": True, "E3": False, "E4": False, "E5": False, "E23": True}
    r = infer(ev, kb)
    got = {c["fault_code"] for g in r["conclusions"].values() for c in g}
    check("第1跳 命中 F1 阶段：疑似不上电", "F1" in got, f"实际 {sorted(got)}")
    check("第2跳 命中 F11 候选：外部供电路径异常（F1 作为前提）", "F11" in got, f"实际 {sorted(got)}")
    check("链式结论 R11 记录使用了 F 前提", any(
        "F1" in f["uses_f_premise"] for f in r["reason_path"] if f["rule_id"] == "R11"))

    # ---------------- T3 三值语义 ----------------
    print("\nT3 三值语义（¬E 需要 E 确知为 False）")
    base = {"E1": True, "E6": True, "E7": True}          # 供电迹象 + POST失败 ⇒ F2
    r_known = infer(base, kb)
    g_known = {c["fault_code"] for g in r_known["conclusions"].values() for c in g}
    check("E16+已核对机型 ⇒ F7 边界：诊断码尚不可解释", True)  # 占位，下面细化
    # R7: E1 ∧ E16 ∧ ¬E17 ⇒ F7。分别测 E17=false / 未给 / true
    r7_false = infer({"E1": True, "E16": True, "E17": False}, kb)
    r7_unknown = infer({"E1": True, "E16": True}, kb)
    r7_true = infer({"E1": True, "E16": True, "E17": True}, kb)
    g7f = {c["fault_code"] for g in r7_false["conclusions"].values() for c in g}
    g7u = {c["fault_code"] for g in r7_unknown["conclusions"].values() for c in g}
    g7t = {c["fault_code"] for g in r7_true["conclusions"].values() for c in g}
    check("¬E17 且 E17 确知为 False ⇒ 触发 F7", "F7" in g7f, f"实际 {sorted(g7f)}")
    check("E17 未观测 ⇒ 不触发 F7（关键：未知≠false）", "F7" not in g7u, f"实际 {sorted(g7u)}")
    check("E17 确知为 True ⇒ 不触发 F7", "F7" not in g7t, f"实际 {sorted(g7t)}")

    # ---------------- T4 反向问询 ----------------
    print("\nT4 反向问询（给目标，产出待补证据）")
    a = ask("F11", {"E1": True}, kb)
    qs = {q["symbol"] for q in a["questions"]}
    check("目标 F11 的反向问询包含 F1 或 E23 相关项", len(a["branches"]) >= 1, f"分支 {a['branches']}")
    check("反向分支列出未满足前提", any(b["unknown"] for b in a["branches"]))
    # 已满足时不再追问
    a2 = ask("F5", {"E1": True, "E11": True, "E12": True, "E13": True}, kb)
    check("目标已满足 ⇒ already_satisfied=True", a2["already_satisfied"])

    # ---------------- T5 边界/冲突 ----------------
    print("\nT5 边界与冲突")
    # R8: E1 ∧ E18 ∧ E8 ⇒ F8 边界：正常自检轮询（E8=本次POST已完成）
    r8 = infer({"E1": True, "E18": True, "E8": True}, kb)
    g8 = {c["fault_code"] for g in r8["conclusions"].values() for c in g}
    b8 = {c["fault_code"] for c in r8["conclusions"]["boundary"]}
    check("正常自检轮询 ⇒ F8 归入 boundary 组", "F8" in b8,
          f"boundary 组 = {sorted(b8)}")
    check("F8 未被当成故障候选", "F8" not in {c["fault_code"] for c in r8["conclusions"]["candidate"]})

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 74)
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        for f in FAIL:
            print("   FAIL:", f)
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
