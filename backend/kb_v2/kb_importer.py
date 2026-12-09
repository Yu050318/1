# -*- coding: utf-8 -*-
"""规则库 v2.0 导入器：把「课堂命题逻辑格式」的 CSV (+ overlay 补充分支) 载入内存。

设计原则
--------
1. 只读 CSV 的 forward 行作为正向规则；backward 行建立「目标 → 待验证前提」索引，
   用于反向问询（给目标 F，只问缺哪些 E），不做任何因果反推。
2. 不解析中文。符号的正负由 `antecedent_expression` 里的 `¬` 显式给出；
   中文只作为显示标签。这是文档 §8 明确要求的（"不自动解析中文为额外逻辑原子"）。
3. 三值语义：symbol ∈ {True, False, None(unknown)}。
   `¬E` 成立当且仅当 E 已确知为 False；E 未知不满足 `¬E`。
4. 结论 F 可以反过来作为后续规则的前提（链式），由引擎迭代到不动点。
5. **overlay**：`overlay_branches.json` 里的补充分支与新增符号在载入后并入，
   与 CSV 规则完全同构，但每条规则带 `source` 标记（"csv" / "overlay"），
   上层据此区分「原始权威规则」与「AI 补充、待人工复核的分支」。

零第三方依赖，纯标准库。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from collections import defaultdict

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb_data")
CSV_NAME = "规则库-v2.0.csv"
OVERLAY_NAME = "overlay_branches.json"

# 上下文事实：所有规则都要求 E1 = 本案例为台式计算机整机诊断。
# 它在 UI 里不是一个「可勾选现象」，而是「进入本诊断器」这个动作本身。
CONTEXT_SYMBOLS = ("E1",)

# rule_type 的证据强度分级（文档 §7：边界/风险不是故障结论）
STRENGTH = {
    "阶段分类": "stage",
    "故障候选": "candidate",
    "定位支持": "locating",
    "排除支持": "exclusion",
    "处置建议": "advice",
    "边界或风险提示": "boundary",
}


def _parse_cond(expr: str) -> dict:
    """把 `E1 ∧ E12 ∧ ¬E13` 解析成 {"E1": True, "E12": True, "E13": False}。

    正负号完全来自表达式本身的 ¬，不猜测中文语义。
    """
    cond = {}
    for m in re.finditer(r"(¬?)\s*([EF]\d+)", expr or ""):
        neg, sym = m.group(1), m.group(2)
        cond[sym] = (neg == "")
    return cond


def _parse_probability(text) -> float:
    """解析 probability 列 → (0,1] 的规则置信度；空/非法一律返回 None。

    允许三种写法：`0.7`、`70%`、`70`（>1 视作百分数）。
    返回 None 表示「未标定」，由贝叶斯引擎按 rule_type 推导默认值 ——
    这保证了「知识库一条概率都不填也能跑，填了就立刻生效」。
    """
    t = str(text or "").strip()
    if not t:
        return None
    t = t.rstrip("%").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    if v > 1:
        v = v / 100.0
    if not (0.0 < v <= 1.0):
        return None
    return round(v, 6)


class KnowledgeBase:
    def __init__(self, csv_path: str = None, overlay_path: str = None,
                 with_overlay: bool = True):
        self.csv_path = csv_path or os.path.join(DATA_DIR, CSV_NAME)
        self.overlay_path = overlay_path or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), OVERLAY_NAME)
        self.with_overlay = with_overlay

        self.symbols = {}          # code -> label
        self.symbol_kind = {}      # code -> "E" / "F"
        self.symbol_source = {}    # code -> "csv" / "overlay"
        self.rules = []            # 正向规则列表（csv + overlay）
        self.rules_by_id = {}
        self.backward = {}         # rule_id -> backward 行
        self.by_symbol = defaultdict(list)      # 前提里出现过该 symbol 的正向规则 id
        self.by_conclusion = defaultdict(list)  # 结论 symbol -> 正向规则 id
        self.overlay_applied = False
        self.overlay_rationale = {}
        self._overlay_version = None
        self.meta = {}

        self._load()

    # ------------------------------------------------------------------
    def _load(self):
        with io.open(self.csv_path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))

        for r in rows:
            for line in (r["symbol_definitions"] or "").splitlines():
                m = re.match(r"^\s*([EF]\d+)\s*[:：]\s*(.+?)\s*$", line)
                if m:
                    code, label = m.group(1), m.group(2)
                    self.symbols[code] = label
                    self.symbol_kind[code] = code[0]
                    self.symbol_source[code] = "csv"

        for r in rows:
            rid = r["rule_id"].strip()
            if r["direction"] != "forward":
                self.backward[rid] = r
                continue
            cond = _parse_cond(r["antecedent_expression"])
            rule = {
                "id": rid,
                "base_id": r["base_rule_id"].strip(),
                "category": r["category"].strip(),
                "category_code": r["category_code"].strip(),
                "phase": r["phase"].strip(),
                "title": r["title"].strip(),
                "cond": cond,
                "conclude": r["conclusion_symbol"].strip(),
                "rule_type": r["rule_type"].strip(),
                "strength": STRENGTH.get(r["rule_type"].strip(), "other"),
                "priority": int(r["priority"] or 0),
                # 规则置信度：probability 列人工标定；为空则 None（由贝叶斯引擎推导默认值）
                "confidence": _parse_probability(r.get("probability")),
                "scope": r["scope"].strip(),
                "chinese": r["chinese_rule"].strip(),
                "conclusion_text": r["conclusion_text"].strip(),
                "verification_steps": r["verification_steps"].strip(),
                "source_ids": r["source_ids"].strip(),
                "source_urls": r["source_urls"].strip(),
                "source_basis": r["source_basis"].strip(),
                "validation_status": r["validation_status"].strip(),
                "logic_expression": r["logic_expression"].strip(),
                "paired_rule_id": r["paired_rule_id"].strip(),
                "rationale": "",
                "source": "csv",
                "uses_f_premise": sorted(s for s in cond if s.startswith("F")),
            }
            self._register(rule)

        if self.with_overlay and os.path.exists(self.overlay_path):
            self._apply_overlay()

        self.meta = {
            "version": rows[0]["version"].strip(),
            "overlay_version": self._overlay_version,
            "symbols": len(self.symbols),
            "symptom_count": sum(1 for k in self.symbol_kind.values() if k == "E"),
            "conclusion_count": sum(1 for k in self.symbol_kind.values() if k == "F"),
            "forward_rules": len(self.rules),
            "csv_rules": sum(1 for x in self.rules if x["source"] == "csv"),
            "overlay_rules": sum(1 for x in self.rules if x["source"] == "overlay"),
            "backward_rules": len(self.backward),
            "categories": sorted({r["category"] for r in self.rules}),
            "sources": sorted({s for r in self.rules for s in r["source_ids"].split(";") if s}),
            "validation_status": rows[0]["validation_status"].strip(),
        }

    # ------------------------------------------------------------------
    def _register(self, rule):
        self.rules.append(rule)
        self.rules_by_id[rule["id"]] = rule
        for s in rule["cond"]:
            self.by_symbol[s].append(rule["id"])
        self.by_conclusion[rule["conclude"]].append(rule["id"])

    # ------------------------------------------------------------------
    def _apply_overlay(self):
        with io.open(self.overlay_path, encoding="utf-8") as f:
            data = json.load(f)

        for code, label in (data.get("symbols") or {}).items():
            if code in self.symbols:
                # 已存在则不覆盖 —— overlay 不应该悄悄改写主库符号定义
                continue
            self.symbols[code] = label
            self.symbol_kind[code] = code[0]
            self.symbol_source[code] = "overlay"

        for b in data.get("branches") or []:
            rid = b["id"]
            if rid in self.rules_by_id:
                continue
            cond = {k: bool(v) for k, v in (b["cond"] or {}).items()}
            conclude = b["conclude"]
            rule = {
                "id": rid,
                "base_id": b.get("base_id", ""),
                "category": b.get("category", ""),
                "category_code": b.get("category_code", ""),
                "phase": b.get("phase", ""),
                "title": b.get("title", ""),
                "cond": cond,
                "conclude": conclude,
                "rule_type": b.get("rule_type", "故障候选"),
                "strength": STRENGTH.get(b.get("rule_type", ""), "candidate"),
                "priority": int(b.get("priority", 50)),
                "confidence": _parse_probability(b.get("probability")),
                "scope": b.get("scope", ""),
                "chinese": b.get("chinese", ""),
                "conclusion_text": b.get("conclusion_text") or self.symbols.get(conclude, conclude),
                "verification_steps": b.get("verification_steps", ""),
                "source_ids": b.get("source_ids", ""),
                "source_urls": b.get("source_urls", ""),
                "source_basis": b.get("source_basis", "补充分支（AI 生成，待人工复核）"),
                "validation_status": b.get("validation_status", "未实机验证；需人工复核"),
                "logic_expression": b.get("logic_expression", ""),
                "paired_rule_id": "",
                "rationale": b.get("rationale", ""),
                "source": "overlay",
                "uses_f_premise": sorted(s for s in cond if s.startswith("F")),
            }
            self._register(rule)
            self.overlay_rationale[rid] = rule["rationale"]

        self.overlay_applied = True
        self._overlay_version = data.get("overlay_version")

    # ------------------------------------------------------------------
    def label(self, code: str) -> str:
        return self.symbols.get(code, code)

    def is_context(self, code: str) -> bool:
        return code in CONTEXT_SYMBOLS

    def condition_symbols(self, rule) -> list:
        """规则前提里的符号（排除上下文 E1）。"""
        return [s for s in rule["cond"] if s not in CONTEXT_SYMBOLS]

    def observations(self) -> list:
        """所有「可被用户观测/勾选」的符号：E 类，且出现在某个规则前提里。"""
        seen = set()
        for r in self.rules:
            for s in r["cond"]:
                if s.startswith("E") and s not in CONTEXT_SYMBOLS:
                    seen.add(s)
        return sorted(seen, key=lambda x: int(x[1:]))

    def describable_conclusions(self) -> list:
        """所有可能被推出的结论 F。"""
        return sorted(self.by_conclusion, key=lambda x: int(x[1:]))

    def rules_for_conclusion(self, code: str) -> list:
        return [self.rules_by_id[rid] for rid in self.by_conclusion.get(code, [])]

    def categories(self) -> list:
        return sorted({r["category"] for r in self.rules})

    def meta_public(self) -> dict:
        """给前端的知识库元信息（不含规则体，体积可控）。"""
        return {
            "kb_version": self.meta.get("version"),
            "overlay_version": self.meta.get("overlay_version"),
            "storage": "csv+overlay (in-memory)",
            "symbols": self.meta.get("symbols"),
            "symptoms": self.meta.get("symptom_count"),
            "conclusions": self.meta.get("conclusion_count"),
            "rules": self.meta.get("forward_rules"),
            "csv_rules": self.meta.get("csv_rules"),
            "overlay_rules": self.meta.get("overlay_rules"),
            "categories": self.meta.get("categories"),
            "sources": len(self.meta.get("sources") or []),
            "validation_status": self.meta.get("validation_status"),
        }


_KB = None


def load(csv_path: str = None, overlay_path: str = None,
         with_overlay: bool = True) -> KnowledgeBase:
    global _KB
    if _KB is None or csv_path or overlay_path:
        _KB = KnowledgeBase(csv_path, overlay_path, with_overlay)
    return _KB


def reload(csv_path: str = None, overlay_path: str = None,
           with_overlay: bool = True) -> KnowledgeBase:
    """强制重载（开发期改完 CSV/overlay 后调用，不用重启进程）。"""
    global _KB
    _KB = KnowledgeBase(csv_path, overlay_path, with_overlay)
    return _KB


if __name__ == "__main__":
    kb = load()
    m = kb.meta
    print("=" * 70)
    print(f"规则库 v{m['version']}  +  overlay {m.get('overlay_version')}")
    print("=" * 70)
    print(f"符号 {m['symbols']} 个（现象 {m['symptom_count']} / 结论 {m['conclusion_count']}）")
    print(f"正向规则 {m['forward_rules']} 条（原始 {m['csv_rules']} + 补充 {m['overlay_rules']}）")
    print(f"反向分支 {m['backward_rules']} 条")
    print(f"类别 {len(m['categories'])} 个  |  来源 {len(m['sources'])} 个")
    print(f"可观测现象（排除上下文）: {len(kb.observations())} 个")
    print(f"可派生结论: {len(kb.describable_conclusions())} 个")
    print(f"\noverlay 新增符号示例: E624={kb.label('E624')!r}")
