# -*- coding: utf-8 -*-
"""剪枝索引层（版本 2）：把产生式规则库编译成「符号 → 规则」倒排结构。

为什么需要这一层
----------------
三值正向推理最朴素的写法是「每一轮都把全部规则扫一遍、逐条核对前提」。
283 条规则时它只要 0.7 ms，看起来没必要优化 —— 但代价是
O(R × 轮数 × 平均前提数)，是**随规则数线性增长**的：

  · 版本 4 要开放知识库管理（人工持续增删规则）；
  · 版本 5 要让 RAG 从文档里自动抽规则入库。
两条路都会让 R 从 283 涨到上千，届时每次问答都在做「大部分规则根本不可能命中」
的无效评估，交互式「一步步问」会从毫秒变成几十毫秒。

本模块做的事，是把「全表扫描」换成「只评估可能被新事实改变的规则」：

  1. **前提倒排索引** by_symbol：符号 → 前提里提到它的规则。
     新事实 F 产生后，只有 by_symbol[F] 里的规则可能从「缺证据」变成「齐了」，
     其余规则的前提集合一个字都没变，物理上不可能改变结论 —— 不必再算。
  2. **结论抢占索引** by_conclusion：结论 → 支持它的规则。
     同一结论只认第一条触发的规则（v2.0 的语义），结论一旦派生，
     其余支持它的规则直接跳过，连前提都不用核对。
  3. **短规则集** short_e：除上下文外只有 1~2 个现象前提的规则。
     它们是「只差一两步就能定性」的兜底候选，即使当前一个证据都没命中，
     也必须进入部分命中（near_miss）的候选集 —— 单独存一份，避免为此回退全表扫描。
  4. **前提预展开** cond_items：把 dict 前提预先摊成 tuple 列表。
     推理内循环里 dict.items() 的视图创建是纯开销，一次编译反复使用。

索引与规则库一样是「读多写少」的：构建一次，整个进程复用。
版本 4/5 改动知识库后调用 invalidate() 或重新 load() 即可重建。

零第三方依赖。
"""

from __future__ import annotations

from collections import defaultdict

try:  # 包内导入
    from .kb_importer import CONTEXT_SYMBOLS
except ImportError:  # 直接运行
    from kb_importer import CONTEXT_SYMBOLS


class RuleIndex:
    """把 kb.rules 编译成的只读索引。

    字段
    ----
    rules        规则对象列表（与 kb.rules 同序，下标即「规则顺序」）
    n            规则条数
    cond_items   每条规则的前提预展开：tuple[(symbol, want), ...]
    by_symbol    前提符号 → 规则下标列表（升序）
    by_conclusion 结论符号 → 规则下标列表（升序）
    short_e      除上下文外现象前提数 ≤ 短规则阈值的规则下标（升序）
    ctx_only     前提全是上下文符号的规则下标（无观测也该触发，通常为空）
    f_rules      含结论类（F）前提的规则下标 —— 首轮必须一并评估：
                 它们的 F 前提可能在同一轮里被别的规则派生，顺序敏感，
                 剪掉会改变触发轮次
    ctx_count    规则下标 → 该规则含几个上下文前提（near_miss 判定用）
    """

    __slots__ = ("rules", "n", "cond_items", "by_symbol", "by_conclusion",
                 "short_e", "ctx_only", "f_rules", "ctx_count", "max_gap",
                 "context_symbols")

    def __init__(self, rules, context_symbols=CONTEXT_SYMBOLS,
                 near_miss_max_gap=2):
        self.rules = rules
        self.n = len(rules)
        self.context_symbols = frozenset(context_symbols)
        self.max_gap = near_miss_max_gap

        self.cond_items = []
        self.by_symbol = defaultdict(list)
        self.by_conclusion = defaultdict(list)
        self.short_e = []
        self.ctx_only = []
        self.f_rules = []
        self.ctx_count = []

        ctx = self.context_symbols
        for idx, rule in enumerate(rules):
            items = tuple(rule["cond"].items())       # 预展开，内循环零分配
            self.cond_items.append(items)

            for sym in rule["cond"]:
                self.by_symbol[sym].append(idx)
            self.by_conclusion[rule["conclude"]].append(idx)

            n_ctx = 0
            n_e = 0
            n_f = 0
            for sym in rule["cond"]:
                if sym in ctx:
                    n_ctx += 1
                elif sym.startswith("E"):
                    n_e += 1
                else:
                    n_f += 1
            self.ctx_count.append(n_ctx)
            # 短规则：上下文之外的现象前提不超过 max_gap 条。
            # 这类规则即便一项证据都没有，也可能只差 1~2 步就命中，
            # 必须无条件进入 near_miss 候选。
            if n_ctx and n_e <= near_miss_max_gap:
                self.short_e.append(idx)
            # 只靠上下文就能成立（除 E1 外没有别的门槛）→ 首轮必触发
            if n_e == 0 and n_f == 0:
                self.ctx_only.append(idx)
            # 含 F 前提：同一轮内可能被上游结论点亮，首轮必须参与、且保持原顺序
            if n_f:
                self.f_rules.append(idx)

    # ------------------------------------------------------------------
    def first_round_agenda(self, known) -> list:
        """首轮候选规则：可能被初始事实直接点亮的那一批。

        三部分并集，缺一都会漏触发或让触发轮次漂移：

        A. **前提里出现已观测符号**的规则 —— 只有它们可能凑齐前提。
           其余规则除上下文外全是「未观测现象」，首轮物理上不可能触发。
        B. **ctx_only** —— 只靠上下文就能成立的规则（通常为空，但知识库里
           真出现「进入诊断即成立」的规则时必须能触发）。
        C. **f_rules（含 F 前提的规则）** —— 朴素实现是「边循环边更新 state」，
           同一轮里排在后面的规则能看到前面刚派生出的 F。所以这批规则必须
           参与首轮、并保持原有顺序，否则它们的触发轮次会从 1 变成 2。
        """
        hit = set(self.ctx_only)
        hit.update(self.f_rules)
        n = self.n
        by_symbol = self.by_symbol
        ctx = self.context_symbols
        for s in known:
            if s in ctx:
                continue
            ids = by_symbol.get(s)
            if ids:
                hit.update(ids)
                # 观测覆盖全库时不必再逐个符号累加，直接用全量顺序
                if len(hit) >= n:
                    return list(range(n))
        return sorted(hit)

    def consumers(self, symbols) -> list:
        """前提里提到这些符号的规则下标（升序去重）。

        推理的每一轮只需要重算这批规则：其余规则的前提集合没有变化，
        它们上一轮是什么结论，这一轮还是什么结论。
        """
        hit = set()
        by_symbol = self.by_symbol
        for s in symbols:
            ids = by_symbol.get(s)
            if ids:
                hit.update(ids)
        return sorted(hit)

    def near_miss_candidates(self, state) -> list:
        """部分命中的候选集：可能「至少满足一项前提」或「只差一两项」的规则。

        取两个集合的并集，缺一不可：

        A. 至少一项非上下文前提已在 state 里 —— 否则 satisfied_count 只可能来自
           上下文符号（E1），拿不到「已满足 ≥ 1 项」。
        B. 短规则集 short_e —— 它们即使一项证据都没命中，上下文那一条也够
           satisfied_count = 1，且缺口恰好落在 1~2 内，正是最该报出来的
           「再确认一项就能定性」的结论。

        这两类之外，规则要么 satisfied_count = 0（含上下文前提 → 必被
        min_satisfied 剪掉），要么现象前提超过 max_gap 且一项未满足
        （缺口超限 → 被 gap 条件剪掉）。所以并集与全表扫描等价。
        """
        ctx = self.context_symbols
        hit = set(self.short_e)
        by_symbol = self.by_symbol
        n = self.n
        for s in state:
            if s in ctx:
                continue
            ids = by_symbol.get(s)
            if ids:
                hit.update(ids)
                # 观测一多，并集很快就会覆盖全库；此时不必再逐个符号累加
                if len(hit) >= n:
                    return list(range(n))
        return sorted(hit)


# ----------------------------------------------------------------------
# 索引缓存：挂在知识库对象上，load() 一次构建一次
# ----------------------------------------------------------------------
_ATTR = "_rule_index_v2"


def get_index(kb, near_miss_max_gap: int = 2) -> RuleIndex:
    """取（或首次构建）某知识库的剪枝索引。"""
    idx = getattr(kb, _ATTR, None)
    if idx is None or idx.max_gap != near_miss_max_gap:
        idx = RuleIndex(kb.rules, CONTEXT_SYMBOLS, near_miss_max_gap)
        try:
            setattr(kb, _ATTR, idx)
        except AttributeError:      # 只读对象（bench 用的假 KB）
            pass
    return idx


def invalidate(kb) -> None:
    """知识库被改动后让索引失效（版本 4 的增删改查会用到）。"""
    if hasattr(kb, _ATTR):
        try:
            delattr(kb, _ATTR)
        except AttributeError:
            pass


if __name__ == "__main__":
    import os
    import sys

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from kb_v2 import load

    kb = load()
    ix = get_index(kb)
    print(f"规则 {ix.n} 条")
    print(f"前提符号 {len(ix.by_symbol)} 个，结论 {len(ix.by_conclusion)} 个")
    print(f"短规则（现象前提 ≤ {ix.max_gap}）{len(ix.short_e)} 条")

    top = sorted(ix.by_symbol.items(), key=lambda kv: -len(kv[1]))[:5]
    print("\n被最多规则引用的前提：")
    for sym, ids in top:
        print(f"  {sym:5s} {kb.label(sym)[:30]:32s} {len(ids)} 条规则")
