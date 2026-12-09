# -*- coding: utf-8 -*-
"""版本 2 剪枝优化的回归测试：先证等价，再证真的剪掉了。

分 6 组：
  P0  索引正确性            倒排索引 / 短规则 / 含 F 前提规则 的静态集合
  P1  等价性（定向）        手写案例，含链式、否决、全部现象
  P2  等价性（随机）        400 组不同规模的随机观测，逐字段比对
  P3  等价性（放大库）      规则复制 1/3/5 份，跨份隔离仍等价
  P4  剪枝效果断言          评估次数、候选集必须真的缩小
  P5  参数与边界            不同 max_gap / 关闭部分命中 / 关闭 stats

等价性的 oracle 是 `infer_naive()`（版本 1 的原实现，原封不动保留）。
比对除 `stats` 外的所有字段 —— 包括 fired 顺序与 round 号，
即「剪枝不改变任何可观测输出，只少算了不算的」。

零第三方依赖。运行：
    cd backend
    python -m kb_v2.test_prune
"""

import json
import random
import sys

try:
    from .engine_v2 import infer, infer_naive
    from .kb_importer import load
    from .prune_index import RuleIndex, get_index, invalidate
    from .bench_prune import BigKB
except ImportError:                                            # 直接运行脚本
    from engine_v2 import infer, infer_naive
    from kb_importer import load
    from prune_index import RuleIndex, get_index, invalidate
    from bench_prune import BigKB

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}"
          + (f"   → {detail}" if detail and not cond else ""))


def norm(res):
    """去掉 stats 后的规范化 JSON —— 用来逐字段比对两版结果。"""
    return json.dumps({k: v for k, v in res.items() if k != "stats"},
                      sort_keys=True, ensure_ascii=False)


def main():
    kb = load()
    ix = get_index(kb)

    print("=" * 76)
    print("版本 2 剪枝优化回归（索引 + 议程驱动）")
    print("=" * 76)

    # ---------------- P0 索引 ----------------
    print("\nP0 索引正确性")
    check("索引规则数 = 知识库规则数", ix.n == len(kb.rules))
    check("每条规则都有预展开的前提元组", len(ix.cond_items) == ix.n)

    ok_by_symbol = all(
        ri in ix.by_symbol[sym]
        for ri, rule in enumerate(kb.rules)
        for sym in rule["cond"])
    check("by_symbol 覆盖所有规则前提", ok_by_symbol)

    ok_by_concl = all(
        ri in ix.by_conclusion[rule["conclude"]]
        for ri, rule in enumerate(kb.rules))
    check("by_conclusion 覆盖所有规则结论", ok_by_concl)

    check("short_e 只收「现象前提 ≤ 2」的含上下文规则",
          all(1 <= sum(1 for s in kb.rules[i]["cond"] if s.startswith("E") and s != "E1") <= 2
              and "E1" in kb.rules[i]["cond"] for i in ix.short_e),
          f"{len(ix.short_e)} 条")

    check("f_rules 与「含 F 前提」完全一致",
          {i for i, r in enumerate(kb.rules) if r["uses_f_premise"]} == set(ix.f_rules),
          f"{len(ix.f_rules)} 条")

    check("ctx_only 为空（本知识库没有「只靠上下文成立」的规则）",
          ix.ctx_only == [])

    # 索引缓存：同一 kb 只建一次
    check("索引被缓存复用", get_index(kb) is ix)
    invalidate(kb)
    check("invalidate 后重建", get_index(kb) is not ix)

    # ---------------- P1 定向等价 ----------------
    print("\nP1 等价性（定向案例）")
    syms = kb.observations()
    cases = {
        "无观测": {},
        "单现象": {"E12": True},
        "两项（风扇转 + 无画面）": {"E12": True, "E11": True},
        "否定证据": {"E13": False},
        "三项混合": {"E27": True, "E28": True, "E29": False},
        "全部成立": {s: True for s in syms},
        "全部不成立": {s: False for s in syms},
        "全真但一个否定": dict({s: True for s in syms}, **{syms[0]: False}),
    }
    for name, obs in cases.items():
        a, b = infer_naive(obs, kb), infer(obs, kb)
        check(f"{name}：结果与朴素版完全一致", norm(a) == norm(b),
              f"fired {a['fired_count']} vs {b['fired_count']}")

    # 链式：14 条含 F 前提的规则，逐个点亮其全部 E 前提
    print("\nP1b 等价性（链式规则逐条）")
    f_rules = [r for r in kb.rules if r["uses_f_premise"]]
    check("链式规则共 14 条", len(f_rules) == 14, f"实际 {len(f_rules)}")
    all_eq = True
    for r in f_rules:
        obs = {s: w for s, w in r["cond"].items() if s.startswith("E") and s != "E1"}
        a, b = infer_naive(obs, kb), infer(obs, kb)
        if norm(a) != norm(b):
            all_eq = False
            print(f"      不一致：{r['id']} {r['cond']}")
    check("14 条链式规则全部等价（含 round 号）", all_eq)

    # ---------------- P2 随机等价 ----------------
    print("\nP2 等价性（随机压测 400 组）")
    rnd = random.Random(20261026)
    sizes = [0, 1, 2, 3, 5, 8, 13, 20, 35, 60, 120, 300, 629]
    bad = []
    for _ in range(400):
        n = rnd.choice(sizes)
        obs = {s: rnd.random() > 0.45
               for s in rnd.sample(syms, min(n, len(syms)))}
        if norm(infer_naive(obs, kb)) != norm(infer(obs, kb)):
            bad.append(n)
    check("400 组随机观测全部等价", not bad, f"不一致 {len(bad)} 组：{bad[:5]}")

    # ---------------- P3 放大库等价 ----------------
    print("\nP3 等价性（放大库：模拟规则数增长）")
    for copies in (2, 3, 5):
        big = BigKB(kb, copies)
        obs = {s: True for s in [c for c in big.observations()][:5]}
        a, b = infer_naive(obs, big), infer(obs, big)
        check(f"{len(big.rules)} 条规则库（{copies} 份）等价", norm(a) == norm(b),
              f"fired {a['fired_count']} vs {b['fired_count']}")

    # ---------------- P4 剪枝效果 ----------------
    print("\nP4 剪枝效果（必须真的少算）")
    st = infer({}, kb)["stats"]
    check("空观测：只评估含 F 前提的规则",
          st["evaluated"] == len(ix.f_rules),
          f"实际 {st['evaluated']}，期望 {len(ix.f_rules)}")
    check("空观测：剪枝率 > 90%", st["prune_rate"] > 0.9, f"{st['prune_rate']:.3f}")

    st2 = infer({"E12": True, "E11": True}, kb)["stats"]
    check("两项观测：评估次数 < 全库 10%",
          st2["evaluated"] < ix.n * 0.1, f"{st2['evaluated']}/{ix.n}")

    cand = ix.near_miss_candidates({"E1": True})
    check("空观测时 near_miss 候选远小于全库",
          len(cand) < ix.n * 0.5, f"{len(cand)}/{ix.n}")

    # 结论抢占：同一结论的多条规则只触发一次
    concl_rules = {c: ids for c, ids in ix.by_conclusion.items() if len(ids) > 1}
    check("知识库存在多规则支持的结论（可验证抢占剪枝）", bool(concl_rules),
          f"{len(concl_rules)} 个结论有多条规则")

    # ---------------- P5 参数与边界 ----------------
    print("\nP5 参数与边界")
    for gap in (1, 2, 3):
        obs = {"E12": True, "E11": True}
        a = infer_naive(obs, kb, near_miss_max_gap=gap)
        b = infer(obs, kb, near_miss_max_gap=gap)
        check(f"near_miss_max_gap={gap} 时仍等价", norm(a) == norm(b))

    for ms in (1, 2):
        obs = {"E12": True}
        a = infer_naive(obs, kb, near_miss_min_satisfied=ms)
        b = infer(obs, kb, near_miss_min_satisfied=ms)
        check(f"near_miss_min_satisfied={ms} 时仍等价", norm(a) == norm(b))

    obs = {"E12": True, "E11": True}
    a = infer_naive(obs, kb, near_miss=False)
    b = infer(obs, kb, near_miss=False)
    check("关闭部分命中后仍等价", norm(a) == norm(b))
    check("关闭部分命中无 near_misses", b["near_misses"] == [] and b["questions"] == [])

    c = infer(obs, kb, with_stats=False)
    check("with_stats=False 不返回 stats", "stats" not in c)
    check("with_stats 开关不影响结果", norm(infer(obs, kb)) == norm(c))

    obs = {s: True for s in syms}
    d = infer(obs, kb, max_rounds=1)
    e = infer_naive(obs, kb, max_rounds=1)
    check("max_rounds=1 截断后仍等价", norm(d) == norm(e))

    # 不变量：派生出的每个结论都必须有规则支持
    res = infer({"E12": True, "E11": True, "E13": True}, kb)
    supported = all(f["rule_id"] in kb.rules_by_id for f in res["reason_path"])
    check("触发记录都指向真实规则", supported)
    check("派生数 = 触发记录数（同结论只 fire 一次）",
          res["derived_count"] == len(res["reason_path"])
          == len({f["conclusion"] for f in res["reason_path"]}))

    # ---------------- 汇总 ----------------
    print("\n" + "=" * 76)
    print(f"通过 {len(PASS)} / {len(PASS) + len(FAIL)}")
    if FAIL:
        print("失败项：")
        for f in FAIL:
            print(f"  - {f}")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
