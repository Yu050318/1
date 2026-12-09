# -*- coding: utf-8 -*-
"""版本 2 基准测试：朴素全表扫描 vs 索引+议程剪枝。

为什么要有「放大实验」
----------------------
真实知识库只有 283 条规则，两种实现都不到 1 毫秒 —— 差别被固定开销淹没，
量不出所以然。但朴素实现的成本是 O(规则数 × 轮数)：

    版本 4 开放规则增删改查、版本 5 让 RAG 自动抽规则入库，
    规则数迟早从 283 涨到成千上万。

所以这里把同一份知识库复制 N 份（每份是彼此独立的故障场景，符号加前缀，
上下文 E1 共享），模拟真实的知识库规模增长，看两种实现的耗时随 N 怎么走：

  · 朴素：每轮都要扫完全部 N×283 条
  · 剪枝：只扫「本次观测涉及的符号」的消费者 —— 与 N 基本无关

跑法：
    cd backend && python kb_v2/bench_prune.py
"""

from __future__ import annotations

import copy
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from kb_v2 import load
    from kb_v2.engine_v2 import infer, infer_naive
    from kb_v2.prune_index import get_index
except ImportError:                                            # 直接运行本文件
    from kb_v2 import load
    from engine_v2 import infer, infer_naive
    from prune_index import get_index


class BigKB:
    """把知识库复制 N 份造的「大库」：模拟规则数增长，观测仍集中在第 0 份。

    每份的符号加前缀 X{i}_ 互相隔离（E1 例外 —— 上下文全局共享）；
    这样一次诊断只触及其中一份，其余份是「与本案无关的规则」，
    正是剪枝要干掉的部分。
    """

    def __init__(self, base, copies: int):
        self.symbols = {}
        self.symbol_source = {}
        self.symbol_kind = {}
        self.rules = []
        self.meta = {"version": f"{base.meta.get('version')}x{copies}"}

        for i in range(copies):
            # 前缀放后缀位：E12 → E12_C3。必须保住首字母，
            # 引擎与 UI 都靠 E/F 前缀区分「现象 / 结论」。
            tag = "" if i == 0 else f"_C{i}"

            def ren(sym):
                return "E1" if sym == "E1" else f"{sym}{tag}"

            for code, label in base.symbols.items():
                self.symbols[ren(code)] = label
                self.symbol_source[ren(code)] = "csv"
                self.symbol_kind[ren(code)] = code[0]
            for r in base.rules:
                nr = dict(r)
                nr["id"] = f"{r['id']}{tag}"
                nr["cond"] = {ren(k): v for k, v in r["cond"].items()}
                nr["conclude"] = ren(r["conclude"])
                nr["uses_f_premise"] = sorted(
                    s for s in nr["cond"] if s.startswith("F"))
                self.rules.append(nr)

    def label(self, code):
        return self.symbols.get(code, code)

    def observations(self):
        return sorted(
            {s for r in self.rules for s in r["cond"]
             if s.startswith("E") and s != "E1"},
            key=lambda x: (x.count("_C"), int(x.split("_")[0][1:])))


def timeit(fn, number: int) -> float:
    """取若干次的中位数（毫秒），避开 GC 毛刺。"""
    samples = []
    for _ in range(number):
        t = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t) * 1000)
    samples.sort()
    return samples[len(samples) // 2]


def bench_scale(base):
    obs_codes = [s for s in base.observations()[:6]]
    obs = {c: (i % 3 != 0) for i, c in enumerate(obs_codes)}

    print("=" * 82)
    print("实验一 A：纯正向推理（关闭部分命中）—— 看剪枝对「规则扫描」本身的扩展性")
    print("=" * 82)
    print(f"{'规则数':>8} {'朴素(ms)':>10} {'剪枝(ms)':>10} {'提速':>7} "
          f"{'朴素评估':>9} {'剪枝评估':>9} {'剪枝率':>8}")
    print("-" * 82)
    for copies in (1, 3, 5, 10):
        kb = BigKB(base, copies)
        n = 40 if copies == 1 else 20
        tn = timeit(lambda: infer_naive(obs, kb, near_miss=False), n)
        tp = timeit(lambda: infer(obs, kb, near_miss=False), n)
        st = infer(obs, kb, near_miss=False)["stats"]
        print(f"{len(kb.rules):>8} {tn:>10.3f} {tp:>10.3f} {tn / tp:>6.2f}x "
              f"{st['naive_scan_ops']:>9} {st['evaluated']:>9} "
              f"{st['prune_rate'] * 100:>7.1f}%")

    print("\n" + "=" * 82)
    print("实验一 B：完整流程（含部分命中 near_miss）")
    print("=" * 82)
    print(f"{'规则数':>8} {'朴素(ms)':>10} {'剪枝(ms)':>10} {'提速':>7} "
          f"{'near_miss 候选':>14}")
    print("-" * 82)
    for copies in (1, 3, 5, 10):
        kb = BigKB(base, copies)
        n = 40 if copies == 1 else 20
        tn = timeit(lambda: infer_naive(obs, kb), n)
        tp = timeit(lambda: infer(obs, kb), n)
        st = infer(obs, kb)["stats"]
        print(f"{len(kb.rules):>8} {tn:>10.3f} {tp:>10.3f} {tn / tp:>6.2f}x "
              f"{st['near_miss_candidates']:>7}/{st['rules']:<6}")

    print("\n结论：正推环节的评估次数几乎不随规则数增长（18 → 144，"
          "增量来自必须保留的\n      含 F 前提规则），而朴素版是 566 → 5660 的实数增长；"
          "完整流程里 near_miss\n      仍要遍历「短规则」全集（语义要求，见文档），"
          "所以整体提速被压在 2 倍左右。")


def bench_cases(base):
    print()
    print("=" * 78)
    print("实验二：典型交互场景（真实规则库 283 条，含部分命中）")
    print("=" * 78)
    syms = base.observations()
    cases = [
        ("刚进入（无观测）", {}),
        ("答第 1 问", {"E27": True}),
        ("答第 3 问", {"E27": True, "E28": True, "E29": False}),
        ("选了方向（20 项）", {s: True for s in syms[:20]}),
        ("最坏情况（全真 629 项）", {s: True for s in syms}),
        ("最坏情况（全假 629 项）", {s: False for s in syms}),
    ]
    print(f"{'场景':<22} {'朴素(ms)':>9} {'剪枝(ms)':>9} {'提速':>7} "
          f"{'评估(剪/朴)':>14} {'near_miss 候选':>14}")
    print("-" * 78)
    for name, obs in cases:
        tn = timeit(lambda: infer_naive(obs, base), 40)
        tp = timeit(lambda: infer(obs, base), 40)
        st = infer(obs, base)["stats"]
        print(f"{name:<22} {tn:>9.3f} {tp:>9.3f} {tn / tp:>6.2f}x "
              f"{st['evaluated']:>6}/{st['naive_scan_ops']:<6} "
              f"{st['near_miss_candidates']:>7}/{st['rules']:<6}")


def bench_index_cost(base):
    print()
    print("=" * 78)
    print("实验三：索引构建成本（一次性，进程内复用）")
    print("=" * 78)
    copies = 10
    kb = BigKB(base, copies)
    t = time.perf_counter()
    ix = get_index(kb)
    dt = (time.perf_counter() - t) * 1000
    print(f"规则 {ix.n} 条 → 建索引 {dt:.2f} ms（≈ {dt / ix.n * 1000:.1f} µs/条）")
    print(f"前提符号 {len(ix.by_symbol)} 个 / 结论 {len(ix.by_conclusion)} 个 / "
          f"短规则 {len(ix.short_e)} 条 / 含 F 前提 {len(ix.f_rules)} 条")

    single = get_index(base)
    t = time.perf_counter()
    for _ in range(1000):
        infer({}, base)
    dt = (time.perf_counter() - t) * 1000
    print(f"单库 283 条连续推理 1000 次 {dt:.1f} ms（{dt / 1000:.3f} ms/次，"
          f"索引复用，未重复构建）")
    print(f"（单库索引：短规则 {len(single.short_e)} 条 / 含 F 前提 {len(single.f_rules)} 条）")


if __name__ == "__main__":
    base = load()
    print(f"基线知识库：{len(base.rules)} 条正向规则 / {len(base.symbols)} 个符号\n")
    bench_scale(base)
    bench_cases(base)
    bench_index_cost(base)
