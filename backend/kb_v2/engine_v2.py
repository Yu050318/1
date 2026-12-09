# -*- coding: utf-8 -*-
"""规则库 v2.0 推理引擎：三值正向链式推理 + 部分命中 + 反向问询 + 现象搜索。

与 v1.1 `rule_engine.py` 的关键差异
----------------------------------
1. **链式（多跳）**：结论 F 可以作为后续规则的前提，因此推理是「迭代到不动点」，
   不是一遍扫描。
2. **三值语义**：证据可以是 True / False / 未观测(None)。
   `¬E` 只在 E 确知为 False 时成立；未观测既不是 True 也不是 False。
3. **反向问询**：给定目标 F，返回「要确认它，还缺哪些 E」。
   这是 623 个现象能用的前提 —— UI 不可能让用户一次勾 623 个框。
4. **部分命中（near_miss）**：v2.0 里 256/266 个结论只有一条规则支持，
   且 599/622 个现象只服务一条规则。这意味着**缺任意一项证据，结论永远不出现**。
   本引擎在规则未命中时，仍报出「只差 1~2 项证据」的接近结论，
   让用户知道「再确认哪一项就能定性」，而不是给一片空白。
5. **搜索剪枝（版本 2）**：`infer()` 不再每轮全表扫描，改用
   `prune_index` 的倒排索引 + 议程驱动；`infer_naive()` 保留版本 1 的
   全表扫描实现，只作为等价性测试的 oracle 与基准对照。
   两者输出逐字段一致（含 fired 顺序与 round 号），差别只在算多少。

零第三方依赖。
"""

from __future__ import annotations

import re

try:  # 包内导入（backend/kb_v2 作为包）
    from .kb_importer import CONTEXT_SYMBOLS, load
    from .prune_index import get_index
except ImportError:  # 直接 python engine_v2.py 运行时
    from kb_importer import CONTEXT_SYMBOLS, load
    from prune_index import get_index


# 部分命中：允许缺几项证据仍作为「接近结论」报出
NEAR_MISS_MAX_GAP = 2
# 部分命中最多回报多少条（按「缺口少、已满足多」排序后截断）
NEAR_MISS_LIMIT = 12


# ----------------------------------------------------------------------
# 正向推理
# ----------------------------------------------------------------------
def infer_naive(observations: dict, kb=None, max_rounds: int = 20,
                near_miss: bool = True, near_miss_max_gap: int = NEAR_MISS_MAX_GAP,
                near_miss_min_satisfied: int = 1,
                near_miss_limit: int = NEAR_MISS_LIMIT) -> dict:
    """【对照基线】三值正向链式推理 + 部分命中（每轮全表扫描）。

    这就是版本 1 的实现，原封不动留在这里，作用有两个：
      1. `test_prune.py` 拿它当 oracle，逐字段比对索引版的结果是否等价；
      2. `bench_prune.py` 拿它当基线，量剪枝到底省了多少评估次数。

    生产路径走下面的 `infer()`（索引 + 议程驱动）。
    observations: {symbol: True/False}，未给出的即「未观测」。
                  上下文符号（E1）自动视为成立。
    """
    kb = kb or load()

    known = {k: bool(v) for k, v in (observations or {}).items()}
    for c in CONTEXT_SYMBOLS:
        known.setdefault(c, True)

    derived = {}          # F -> True
    fired = []

    state = dict(known)

    for rnd in range(1, max_rounds + 1):
        newly = False
        for rule in kb.rules:
            # 逐条核对：任一符号「已知但不符」→ 直接否决；
            # 任一符号「未知」→ 本轮不触发（三值语义核心）。
            ok = True
            miss = []
            for sym, want in rule["cond"].items():
                if sym in state:
                    if state[sym] != want:
                        ok = False
                else:
                    miss.append(sym)
            if not ok or miss:
                continue

            c = rule["conclude"]
            if c not in derived:
                derived[c] = True
                state[c] = True
                fired.append(_fired_record(rule, rnd))
                newly = True
        if not newly:
            break

    groups = {"stage": [], "candidate": [], "locating": [], "exclusion": [],
              "advice": [], "boundary": [], "other": []}
    seen_concl = set()
    for f in fired:
        if f["conclusion"] in seen_concl:
            continue
        seen_concl.add(f["conclusion"])
        groups[f["strength"]].append({
            "fault_code": f["conclusion"],
            "fault": f["conclusion_text"],
            "rule_id": f["rule_id"],
            "rule_type": f["rule_type"],
            "strength": f["strength"],
            "priority": f["priority"],
            "category": f["category"],
            "source": f["source"],
            "verification_steps": f["verification_steps"],
            "source_ids": f["source_ids"],
            "source_urls": f["source_urls"],
            "path": f["logic_expression"],
            "uses_f_premise": f["uses_f_premise"],
        })

    conflicts = _detect_conflicts(groups)

    result = {
        "status": "ok",
        "observations_used": {k: v for k, v in known.items() if k not in CONTEXT_SYMBOLS},
        "rounds": len({f["round"] for f in fired}) or 0,
        "fired_count": len(fired),
        "derived_count": len(derived),
        "conclusions": groups,
        "conflicts": conflicts,
        "reason_path": fired,
        "near_misses": [],
        "questions": [],
        "note": "三值正向链式推理；¬E 需 E 确知为 False，未观测不满足。"
                "结论分「阶段/候选/定位/排除/处置/边界」六级证据强度。",
    }

    if near_miss:
        nm = _near_misses_scan(kb, state, derived, max_gap=near_miss_max_gap,
                               min_satisfied=near_miss_min_satisfied,
                               limit=near_miss_limit)
        result["near_misses"] = nm
        result["questions"] = _questions_from(nm, kb)

    return result


# ----------------------------------------------------------------------
# 版本 2：索引 + 议程驱动的剪枝版推理（生产路径）
# ----------------------------------------------------------------------
def infer(observations: dict, kb=None, max_rounds: int = 20,
          near_miss: bool = True, near_miss_max_gap: int = NEAR_MISS_MAX_GAP,
          near_miss_min_satisfied: int = 1,
          near_miss_limit: int = NEAR_MISS_LIMIT,
          with_stats: bool = True) -> dict:
    """三值正向链式推理 + 部分命中（版本 2：搜索剪枝）。

    与 `infer_naive` 结果逐字段等价，差别只在「评估哪些规则」：
    朴素版每轮把 283 条规则全部扫一遍；本版只评估**可能被新事实改变**的那部分。

    四道剪枝闸门
    ------------
    1. **议程驱动**：第 1 轮全量（初始事实可能激活任意规则），之后每一轮的
       议程 = 「本轮新派生结论 F」的消费者集合 `by_symbol[F]`。其余规则的前提
       一个符号都没变，上一轮什么结论这一轮还是什么结论 —— 物理上不必重算。
    2. **结论抢占**：同一结论只认第一条触发的规则（v2.0 语义）。触发前先查
       `conclude in derived`，命中就整条跳过，连前提都不核对。
    3. **否决熔断**：某前提「已知但相反」时立即 break，并把该规则记入 dead。
       已观测事实不会变、结论 F 只会从「未知」变 True，所以否决不可逆，
       之后所有轮次直接跳过这条规则。
    4. **前提预展开**：内循环遍历索引里编译好的 tuple，不重复创建 dict 视图。

    返回里多一个 `stats`（with_stats=False 可关掉），如实报出
    评估次数 / 各类跳过次数 / 剪枝率 —— 报告和前端都可以直接展示。
    """
    kb = kb or load()
    index = get_index(kb, near_miss_max_gap)
    rules = index.rules

    known = {k: bool(v) for k, v in (observations or {}).items()}
    for c in CONTEXT_SYMBOLS:
        known.setdefault(c, True)

    derived = {}          # F -> True
    fired = []
    state = dict(known)

    dead = set()                        # 已被已知相反值否决的规则（不可逆）
    # 首轮只评估「可能被初始事实点亮」的规则；含 F 前提的必须全留，见索引注释
    agenda = index.first_round_agenda(known)
    rnd = 0
    evaluated = 0
    skipped_dead = 0
    skipped_derived = 0
    agenda_total = len(agenda)

    while agenda and rnd < max_rounds:
        rnd += 1
        fresh = []                      # 本轮新派生的结论符号
        for idx in agenda:
            if idx in dead:
                skipped_dead += 1
                continue

            rule = rules[idx]
            c = rule["conclude"]
            # 结论已被别的规则抢先推导 → 本条不再产生任何输出，直接跳过
            if c in derived:
                skipped_derived += 1
                continue
            evaluated += 1

            miss = False
            blocked = False
            for sym, want in index.cond_items[idx]:
                got = state.get(sym)
                if got is None:
                    miss = True
                elif got != want:
                    blocked = True      # 已知却相反：这条规则此后永远不可能触发
                    break
            if blocked:
                dead.add(idx)
                continue
            if miss:
                continue

            derived[c] = True
            state[c] = True
            fired.append(_fired_record(rule, rnd))
            fresh.append(c)

        if not fresh:
            break
        # 下一轮只需要重算「前提里出现本轮新事实」的规则
        agenda = index.consumers(fresh)
        agenda_total += len(agenda)

    groups = {"stage": [], "candidate": [], "locating": [], "exclusion": [],
              "advice": [], "boundary": [], "other": []}
    seen_concl = set()
    for f in fired:
        if f["conclusion"] in seen_concl:
            continue
        seen_concl.add(f["conclusion"])
        groups[f["strength"]].append({
            "fault_code": f["conclusion"],
            "fault": f["conclusion_text"],
            "rule_id": f["rule_id"],
            "rule_type": f["rule_type"],
            "strength": f["strength"],
            "priority": f["priority"],
            "category": f["category"],
            "source": f["source"],
            "verification_steps": f["verification_steps"],
            "source_ids": f["source_ids"],
            "source_urls": f["source_urls"],
            "path": f["logic_expression"],
            "uses_f_premise": f["uses_f_premise"],
        })

    conflicts = _detect_conflicts(groups)
    rounds_used = len({f["round"] for f in fired}) or 0

    result = {
        "status": "ok",
        "observations_used": {k: v for k, v in known.items() if k not in CONTEXT_SYMBOLS},
        "rounds": rounds_used,
        "fired_count": len(fired),
        "derived_count": len(derived),
        "conclusions": groups,
        "conflicts": conflicts,
        "reason_path": fired,
        "near_misses": [],
        "questions": [],
        "note": "三值正向链式推理；¬E 需 E 确知为 False，未观测不满足。"
                "结论分「阶段/候选/定位/排除/处置/边界」六级证据强度。",
    }

    nm_count = 0
    nm_cands = 0
    if near_miss:
        cands = index.near_miss_candidates(state)      # 只算一次，stats 复用
        nm_cands = len(cands)
        nm = _near_misses(kb, state, derived, index=index, candidates=cands,
                          max_gap=near_miss_max_gap,
                          min_satisfied=near_miss_min_satisfied,
                          limit=near_miss_limit)
        nm_count = len(nm)
        result["near_misses"] = nm
        result["questions"] = _questions_from(nm, kb)

    if with_stats:
        naive_ops = index.n * (rounds_used + 1)
        result["stats"] = {
            "rules": index.n,
            "rounds": rounds_used,
            "agenda_scheduled": agenda_total,
            "evaluated": evaluated,
            "skipped_dead": skipped_dead,
            "skipped_derived": skipped_derived,
            "naive_scan_ops": naive_ops,
            "prune_rate": round(1 - evaluated / naive_ops, 4) if naive_ops else 0.0,
            "near_miss_candidates": nm_cands if near_miss else index.n,
            "near_miss_hits": nm_count,
        }
    return result


def _fired_record(rule, rnd):
    return {
        "round": rnd,
        "rule_id": rule["id"],
        "base_id": rule["base_id"],
        "conclusion": rule["conclude"],
        "conclusion_text": rule["conclusion_text"],
        "rule_type": rule["rule_type"],
        "strength": rule["strength"],
        "priority": rule["priority"],
        "category": rule["category"],
        "chinese": rule["chinese"],
        "logic_expression": rule["logic_expression"],
        "verification_steps": rule["verification_steps"],
        "source_ids": rule["source_ids"],
        "source_urls": rule["source_urls"],
        "source_basis": rule["source_basis"],
        "source": rule["source"],
        "rationale": rule["rationale"],
        "uses_f_premise": rule["uses_f_premise"],
    }


def _nm_record(rule, ok, unknown, kb):
    """构造一条「接近结论」记录（两个 near_miss 实现共用，保证字段一致）。"""
    c = rule["conclude"]
    return {
        "rule_id": rule["id"],
        "base_id": rule["base_id"],
        "conclusion": c,
        "conclusion_text": rule["conclusion_text"],
        "rule_type": rule["rule_type"],
        "strength": rule["strength"],
        "priority": rule["priority"],
        "category": rule["category"],
        "source": rule["source"],
        "logic_expression": rule["logic_expression"],
        "verification_steps": rule["verification_steps"],
        "rationale": rule["rationale"],
        "chinese": rule["chinese"],
        "satisfied_count": ok,
        "required_count": ok + len(unknown),
        "gap_count": len(unknown),
        "gap": [
            {
                "symbol": s,
                "label": kb.label(s),
                "want": w,
                "is_new": kb.symbol_source.get(s) == "overlay",
            }
            for s, w in sorted(unknown, key=lambda kv: kv[0])
        ],
    }


_NUM_RE = re.compile(r"\d+")


def _sym_num(code: str) -> int:
    """取编码里的第一个数字段，用于稳定排序（F123 → 123）。

    正常知识库的编码就是 F123，等价于 int(code[1:])；
    但基准测试要造 F12_C3 这类带后缀的假库，硬切 [1:] 会抛 ValueError。
    """
    m = _NUM_RE.search(code or "")
    return int(m.group()) if m else 0


def _nm_finalize(best, limit):
    """同一结论取缺口最小的分支 → 按「缺口少 / 已满足多 / 优先级高」排序截断。"""
    out = list(best.values())
    out.sort(key=lambda x: (x["gap_count"], -x["satisfied_count"], x["priority"],
                            _sym_num(x["conclusion"])))
    return out[:limit]


def _nm_keep(best, cand):
    """同一结论只保留缺口最小的那一条分支（并列时保留先出现的）。"""
    prev = best.get(cand["conclusion"])
    if prev is None or (cand["gap_count"], -cand["satisfied_count"]) < \
            (prev["gap_count"], -prev["satisfied_count"]):
        best[cand["conclusion"]] = cand


def _near_misses_scan(kb, state, derived, max_gap: int = 2,
                      min_satisfied: int = 1,
                      limit: int = NEAR_MISS_LIMIT) -> list:
    """【对照基线】全表扫描版的部分命中（版本 1 实现，保留给等价性测试）。

    规则未命中时不是没有信息 —— 距离命中还差几项，本身就是可操作的信息。
    这里对每条未命中规则计算「满足 / 未知 / 被否决」，只保留：
      · 没有被否决（没有「已知但相反」的证据）
      · **至少已满足 min_satisfied 项**（否则是「一项证据都没有的空想」，
        列出来只会淹没真正有用的线索）
      · 未知项数量在 1..max_gap
    同一结论只保留缺口最小的那一条分支，最终按「缺口少 → 已满足多 → 优先级高」
    排序并截断到 limit 条。
    """
    best = {}
    for rule in kb.rules:
        if rule["conclude"] in derived:
            continue
        ok, blocked, unknown = _evaluate(rule, state)
        if blocked:
            continue
        if ok < min_satisfied:
            continue
        # 缺口里只保留**用户可观测的 E 类现象**。
        # F 类前提是推理产出的结论，用户没法「去测一下 F1 成不成立」——
        # 实测踩过：链式规则的 F 前提进了缺口，结果「下一步」把
        # 「F1 阶段：疑似不上电」当成一个问题问用户（用户看到会懵）。
        unknown = [(s, w) for s, w in unknown if s.startswith("E")]
        if not (1 <= len(unknown) <= max_gap):
            continue
        _nm_keep(best, _nm_record(rule, ok, unknown, kb))
    return _nm_finalize(best, limit)


def _near_misses(kb, state, derived, index=None, candidates=None,
                 max_gap: int = 2, min_satisfied: int = 1,
                 limit: int = NEAR_MISS_LIMIT) -> list:
    """部分命中（版本 2：候选集剪枝）。

    与 `_near_misses_scan` 逐字段等价，但只遍历候选集而不是全库：

      候选 = 「至少一项非上下文前提已满足」∪「现象前提 ≤ max_gap 的短规则」

    为什么只需这两个集合（完整证明见 prune_index.near_miss_candidates）：
      · 不在候选里的规则，除上下文外**一项前提都没满足**，也**不是短规则**
        （现象前提 > max_gap 条）；
      · 它若不含上下文前提 → satisfied_count = 0，被 min_satisfied 剪掉；
      · 它若含上下文前提 → satisfied_count = 1，但现象前提全未知且条数 > max_gap，
        缺口过滤后必然超出上限，同样被剪掉。
    所以剪掉的部分在原实现里本来就产不出任何记录 —— 结果集完全一致。
    """
    if index is None:
        return _near_misses_scan(kb, state, derived, max_gap, min_satisfied, limit)

    best = {}
    if candidates is None:
        candidates = index.near_miss_candidates(state)
    for i in candidates:
        rule = index.rules[i]
        if rule["conclude"] in derived:
            continue

        ok = 0
        blocked = False
        unknown = []
        for sym, want in index.cond_items[i]:
            got = state.get(sym)
            if got is None:
                unknown.append((sym, want))
            elif got == want:
                ok += 1
            else:
                blocked = True
                break
        if blocked or ok < min_satisfied:
            continue

        unknown = [(s, w) for s, w in unknown if s.startswith("E")]
        if not (1 <= len(unknown) <= max_gap):
            continue
        _nm_keep(best, _nm_record(rule, ok, unknown, kb))
    return _nm_finalize(best, limit)


def _evaluate(rule, state):
    """对照三值 state 评估一条规则 → (已满足数, 被否决的符号, 未知的(符号,期望值))。"""
    ok = 0
    blocked = []
    unknown = []
    for sym, want in rule["cond"].items():
        if sym in state:
            if state[sym] == want:
                ok += 1
            else:
                blocked.append(sym)
        else:
            unknown.append((sym, want))
    return ok, blocked, unknown


def _questions_from(near_misses, kb, limit: int = 6) -> list:
    """把 near_miss 里反复出现的「缺失证据」汇总成补采建议。

    一个现象若同时是多个接近结论的缺口，补它一次的收益最高 —— 优先问它。
    只推荐 **E 类（现象）**：结论 F 由推理产出，不是用户能「观测」的东西，
    把它列成待补采项会让用户无从下手。
    """
    freq = {}
    for nm in near_misses:
        for g in nm["gap"]:
            s = g["symbol"]
            if not s.startswith("E"):
                continue
            if s not in freq:
                freq[s] = {
                    "symbol": s, "label": kb.label(s), "want": g["want"],
                    "is_new": g["is_new"], "bears_on": 0,
                    "unlocks": [],
                }
            freq[s]["bears_on"] += 1
            freq[s]["unlocks"].append(nm["conclusion_text"])
    out = sorted(freq.values(), key=lambda x: (-x["bears_on"], x["symbol"]))
    return out[:limit]


_CN_NORMAL = ("正常", "无异常", "未见异常")


def _detect_conflicts(groups) -> list:
    """轻量冲突检测：同时存在故障候选与「正常/无异常」类边界提示。"""
    out = []
    boundary = groups.get("boundary", [])
    cand = groups.get("candidate", [])
    normal = [b for b in boundary
              if any(k in (b.get("fault") or "") for k in _CN_NORMAL)]
    if normal and cand:
        out.append({
            "type": "boundary_vs_candidate",
            "message": "同时命中「正常/无异常」类边界提示与可能的原因，"
                       "需按阶段与时间序复核，勿直接下故障结论。",
            "boundary": [b["fault_code"] for b in normal],
            "candidates": [c["fault_code"] for c in cand[:5]],
        })
    return out


# ----------------------------------------------------------------------
# 反向问询
# ----------------------------------------------------------------------
def ask(goal: str, observations: dict, kb=None) -> dict:
    """给定目标 F，回答「要确认/排除它，还缺哪些证据」。

    只用正向规则前提与 backward 行，不生成新的因果（文档 §3：不能写成 Fj ⇒ E…）。
    """
    kb = kb or load()
    goal = (goal or "").strip()

    # 允许传中文：先尝试用文本命中一个结论
    if not goal.startswith("F"):
        hit = search(goal, kb=kb, kinds=("F",), limit=1)
        goal = hit[0]["symbol"] if hit else goal

    known = {k: bool(v) for k, v in (observations or {}).items()}
    for c in CONTEXT_SYMBOLS:
        known.setdefault(c, True)

    branches = []
    for rule in kb.rules_for_conclusion(goal):
        have, need, blocked = [], [], []
        for sym, want in rule["cond"].items():
            if sym in CONTEXT_SYMBOLS:
                continue
            item = {"symbol": sym, "label": kb.label(sym), "want": want,
                    "is_new": kb.symbol_source.get(sym) == "overlay"}
            if sym in known:
                (have if known[sym] == want else blocked).append(
                    dict(item, got=known[sym]))
            else:
                need.append(item)
        branches.append({
            "rule_id": rule["id"],
            "rule_type": rule["rule_type"],
            "source": rule["source"],
            "chinese": rule["chinese"],
            "verification_steps": rule["verification_steps"],
            "logic_expression": rule["logic_expression"],
            "rationale": rule["rationale"],
            "satisfied": not blocked and not need,
            "available": have,
            "unknown": need,
            "blocked": blocked,
        })

    freq = {}
    for b in branches:
        for u in b["unknown"]:
            s = u["symbol"]
            freq[s] = freq.get(s, 0) + 1
    questions = [
        {"symbol": s, "label": kb.label(s), "is_new": kb.symbol_source.get(s) == "overlay",
         "bears_on": n}
        for s, n in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "goal": goal,
        "goal_text": kb.label(goal),
        "branches": branches,
        "already_satisfied": any(b["satisfied"] for b in branches),
        "questions": questions,
        "note": "反向只列「待验证前提」，不反推生成证据；未知项需补采。",
    }


# ----------------------------------------------------------------------
# 现象搜索（服务端兜底；前端可拉全量符号表做本地过滤）
#
# ⚠ 匹配分档与 frontend/src/utils/fuzzy.js 严格同构 —— 改一处必须改两处。
#   1. 编码完全相同        E91 / e91                  1000
#   2. 编码前缀            "E9" → E91、E92…            880（仅输入以 e/f 开头时）
#   3. 标签前缀            "风扇" → 「风扇不转」        820
#   4. 标签子串            "风扇" → 「散热风扇…」       700 - 位置罚分
#   5. 标签子序列（跳字）  "内识" → 「固件识别全部内存」 430 - 跳字罚分
#   6. 标签乱序全含        "扇风" → 「主机风扇转动」     300 - 跨度罚分
#   7. 容许 1 个错字        "内存稳定姓"                240（token ≥ 3 字才开）
#   多词（空格 / 逗号 / 顿号 / 分号）按 AND 语义。
#   「子串」不算模糊；第 5~7 档才在返回里带 fuzzy=True，UI 据此打标记。
# ----------------------------------------------------------------------
_SEPARATOR_CHARS = " \t\r\n\u3000-_/\\|·、,，。.;；:：!！?？~^*+=()（）[]【】{}《》<>\"'`“”‘’…"

_SCORE = {
    "code_exact": 1000,
    "code_prefix": 880,
    "label_prefix": 820,
    "label_sub": 700,
    "subseq": 430,
    "charset": 300,
    "typo": 240,
}


def _normalize(text):
    """小写 + 去分隔符。返回 (归一化串, 归一化下标 → 原下标 的映射)。"""
    lower = str(text or "").lower()
    chars, mapping = [], []
    for i, ch in enumerate(lower):
        if ch in _SEPARATOR_CHARS:
            continue
        chars.append(ch)
        mapping.append(i)
    return "".join(chars), mapping


def _tokenize(query):
    parts = re.split(r"[\s\u3000,，、;；|]+", str(query or ""))
    return [t for t in (_normalize(p)[0] for p in parts) if t]


def _subsequence_positions(needle, hay):
    """保序子序列匹配，返回各字符位置；不匹配返回 None。"""
    pos, i = [], 0
    for j, ch in enumerate(hay):
        if i < len(needle) and ch == needle[i]:
            pos.append(j)
            i += 1
    return pos if i == len(needle) else None


def _positions_of_chars(needle, hay):
    """乱序全含：每个字符都要在 hay 里找到独占的一个位置。"""
    used, pos = set(), []
    for ch in needle:
        found = -1
        for j, h in enumerate(hay):
            if j not in used and h == ch:
                found = j
                break
        if found < 0:
            return None
        used.add(found)
        pos.append(found)
    return pos


def _within_edit(a, b, maxd):
    """编辑距离是否 <= maxd（行最小值剪枝，超限立即返回 False）。"""
    la, lb = len(a), len(b)
    if abs(la - lb) > maxd:
        return False
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        best = i
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur[j] = v
            if v < best:
                best = v
        if best > maxd:
            return False
        prev = cur
    return prev[lb] <= maxd


def _fuzzy_window(token, hay, maxd):
    """在 hay 上滑窗找一段与 token 编辑距离 <= maxd 的片段，返回其位置。"""
    lt = len(token)
    for start in range(len(hay)):
        for size in (lt - 1, lt, lt + 1):
            if size < 1 or start + size > len(hay):
                continue
            if _within_edit(token, hay[start:start + size], maxd):
                return list(range(start, start + size))
    return None


def _shares_enough(token, hay):
    """廉价预筛：token 里至少 len-1 个字符出现在 hay 中，才值得跑编辑距离。"""
    if len(token) <= 2:
        return True
    used, found = set(), 0
    for ch in token:
        for j, h in enumerate(hay):
            if j in used:
                continue
            if h == ch:
                used.add(j)
                found += 1
                break
    return found >= len(token) - 1


def _score_token(token, code, label):
    """单个词对一个符号打分 → (score, marks, fuzzy)；不匹配返回 None。

    marks 为 None 表示命中在编码上（标签不高亮）。
    """
    if code == token:
        return _SCORE["code_exact"], None, False
    if token[0].isalpha() and token[0].isascii() and code.startswith(token):
        # 编码前缀只在输入像编码时才生效，否则输入 "1" 会命中 E1 全家
        return _SCORE["code_prefix"], None, False

    idx = label.find(token)
    if idx == 0:
        return _SCORE["label_prefix"], list(range(len(token))), False
    if idx > 0:
        return (_SCORE["label_sub"] - min(40, idx * 2),
                list(range(idx, idx + len(token))), False)

    sub = _subsequence_positions(token, label)
    if sub is not None:
        gap = (sub[-1] - sub[0] + 1) - len(token)
        return _SCORE["subseq"] - min(150, gap * 8), sub, True

    if len(token) >= 2:
        chars = _positions_of_chars(token, label)
        if chars is not None:
            span = max(chars) - min(chars) + 1
            return (_SCORE["charset"] - min(100, (span - len(token)) * 4),
                    chars, True)
        # 容错只在 token 够长时开：两字词允许 1 个错字 = 50% 错误率，噪音太大
        if len(token) >= 3 and _shares_enough(token, label):
            near = _fuzzy_window(token, label, 1)
            if near is not None:
                return _SCORE["typo"], near, True
    return None


def search(query: str, kb=None, kinds=("E",), limit: int = 20) -> list:
    """按 code 或中文标签模糊搜索符号。

    支持乱序（扇风→风扇）、跳字（内识→固件识别全部内存）、错字与多词 AND。
    返回项带 fuzzy（是否属于真·模糊命中）与 marks（原标签高亮位置）。

    kinds: 限定搜哪一类（"E" 现象 / "F" 结论）。
    """
    kb = kb or load()
    tokens = _tokenize(query)
    if not tokens:
        return []

    scored = []
    for code, raw_label in kb.symbols.items():
        if kinds and code[0] not in kinds:
            continue
        if code in CONTEXT_SYMBOLS:
            continue

        label, mapping = _normalize(raw_label)
        low = code.lower()
        total, matched, fuzzy, marks = 0, 0, False, set()
        hit_all = True
        for token in tokens:
            hit = _score_token(token, low, label)
            if hit is None:
                hit_all = False
                break
            total += hit[0]
            matched += len(token)
            if hit[2]:
                fuzzy = True
            if hit[1]:
                marks.update(hit[1])
        if not hit_all:
            continue

        coverage = min(1.0, matched / max(1, len(label)))
        scored.append({
            "symbol": code,
            "label": raw_label,
            "kind": code[0],
            "source": kb.symbol_source.get(code, "csv"),
            "fuzzy": fuzzy,
            "marks": sorted(mapping[p] for p in marks if p < len(mapping)),
            "_s": total + coverage * 40,
            "_len": len(label),
        })

    scored.sort(key=lambda x: (-x["_s"], x["_len"], x["symbol"]))
    for x in scored:
        x.pop("_s", None)
        x.pop("_len", None)
    return scored[:limit]


# ----------------------------------------------------------------------
# 分诊入口
# ----------------------------------------------------------------------
def triage(kb=None) -> dict:
    """给 UI 的入口数据：阶段分类规则 + 类别清单。

    629 个现象不可能一次勾选，用户需要一个「从哪儿开始」的锚点。
    v2.0 的阶段分类规则天生就是这个锚点 —— 它们的前提本身就是一份
    「开机先看这几件事」的检查清单。
    """
    kb = kb or load()
    stages = []
    for rule in kb.rules:
        if rule["rule_type"] != "阶段分类":
            continue
        stages.append({
            "code": rule["conclude"],
            "text": rule["conclusion_text"],
            "label": kb.label(rule["conclude"]),
            "rule_id": rule["id"],
            "source": rule["source"],
            "chinese": rule["chinese"],
            "logic_expression": rule["logic_expression"],
            "verification_steps": rule["verification_steps"],
            "requires": [
                {"symbol": s, "label": kb.label(s), "want": w,
                 "is_new": kb.symbol_source.get(s) == "overlay"}
                for s, w in rule["cond"].items() if s not in CONTEXT_SYMBOLS
            ],
        })
    return {
        "stages": stages,
        "categories": kb.categories(),
        "total_symptoms": len(kb.observations()),
        "note": "阶段分类是分诊锚点：先确认处于哪个阶段，再沿该类别的候选规则收窄。",
    }


def category_detail(name: str, kb=None, max_symptoms: int = 60) -> dict:
    """某个类别下的现象、结论与规则 —— UI 的「按类别分诊」页面用它。

    629 个现象没法平铺，但一个类别下的现象通常只有十几到几十个，
    而且它们共享上下文（同一类故障场景），用户能在这个尺度上做勾选。
    """
    kb = kb or load()
    rules = [r for r in kb.rules if r["category"] == name]

    sym_counter = {}
    for r in rules:
        for s in r["cond"]:
            if s in CONTEXT_SYMBOLS or not s.startswith("E"):
                continue
            sym_counter[s] = sym_counter.get(s, 0) + 1
    symptoms = [
        {"code": s, "label": kb.label(s), "used_by_rules": n,
         "is_new": kb.symbol_source.get(s) == "overlay"}
        for s, n in sorted(sym_counter.items(), key=lambda kv: int(kv[0][1:]))
    ][:max_symptoms]

    concl = {}
    for r in rules:
        c = r["conclude"]
        if c not in concl:
            concl[c] = {
                "code": c,
                "label": kb.label(c),
                "text": r["conclusion_text"],
                "rule_type": r["rule_type"],
                "strength": r["strength"],
                "priority": r["priority"],
                "rule_count": 0,
            }
        concl[c]["rule_count"] += 1
    conclusions = sorted(concl.values(), key=lambda x: (x["priority"], int(x["code"][1:])))

    return {
        "category": name,
        "symptom_count": len(symptoms),
        "symptoms": symptoms,
        "conclusions": conclusions,
        "rules": [
            {
                "id": r["id"],
                "source": r["source"],
                "conclusion": r["conclude"],
                "conclusion_text": r["conclusion_text"],
                "logic_expression": r["logic_expression"],
                "chinese": r["chinese"],
                "verification_steps": r["verification_steps"],
                "priority": r["priority"],
                "requires": [
                    {"symbol": s, "label": kb.label(s), "want": w,
                     "is_new": kb.symbol_source.get(s) == "overlay"}
                    for s, w in r["cond"].items() if s not in CONTEXT_SYMBOLS
                ],
            }
            for r in rules
        ],
        "note": "该类别下的现象与结论；勾选现象后回到推理面板提交。",
    }


# ----------------------------------------------------------------------
if __name__ == "__main__":
    kb = load()

    demo = {"E12": True, "E11": True}          # 风扇转 + 显示器无画面
    print("=" * 74)
    print("输入：主机风扇转动(E12) + 显示器无画面(E11)")
    print("=" * 74)
    res = infer(demo, kb)
    print(f"触发 {res['fired_count']} 条规则，派生 {res['derived_count']} 个结论，{res['rounds']} 轮")
    for strength, items in res["conclusions"].items():
        for it in items:
            print(f"  [{strength}] {it['fault_code']} {it['fault']}  ({it['rule_id']}/{it['source']})")

    print(f"\n部分命中（只差 1~2 项证据）：{len(res['near_misses'])} 个")
    for nm in res["near_misses"][:6]:
        gaps = "，".join(f"{g['symbol']}={g['want']}" + ("(新)" if g["is_new"] else "")
                        for g in nm["gap"])
        print(f"  {nm['conclusion']:5s} {nm['conclusion_text'][:28]:30s} 缺 {gaps}")

    print("\n最该补采的现象：")
    for q in res["questions"]:
        print(f"  {q['symbol']:5s} {q['label'][:36]:38s} 可解锁 {q['bears_on']} 个结论")

    print("\n" + "=" * 74)
    print("现象搜索：'内存'")
    print("=" * 74)
    for h in search("内存", kb, kinds=("E",), limit=8):
        print(f"  {h['symbol']:5s} {h['label'][:44]}")
