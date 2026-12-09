# -*- coding: utf-8 -*-
"""kb_v2 —— 规则库 v2.0 的知识层（已转正为后端主线）。

模块结构
--------
kb_importer   CSV（+ overlay 补充分支）→ 内存知识库
prune_index   剪枝索引层（版本 2）：符号→规则倒排 / 短规则集 / 含 F 前提规则集
engine_v2     三值正向链式推理（索引+议程剪枝） / 反向问询 / 部分命中 / 现象搜索
bayes_v2      Noisy-OR 贝叶斯网络概率推理（结论互不排斥，不归一化为 1）
overlay_branches.json   补充分支（AI 生成，待人工复核）

版本 2 说明：`infer()` 换成了索引 + 议程驱动的剪枝实现，
`infer_naive()` 是版本 1 的全表扫描原版，只保留给等价性测试与基准对照。

对外只暴露下面这几个符号，上层（main.py）不需要知道内部结构。
"""

from .kb_importer import (
    CONTEXT_SYMBOLS,
    STRENGTH,
    KnowledgeBase,
    load,
    reload,
)
from .bayes_v2 import infer_probabilities
from .engine_v2 import ask, category_detail, infer, infer_naive, search, triage
from .prune_index import RuleIndex, get_index as rule_index, invalidate as invalidate_index

__all__ = [
    "CONTEXT_SYMBOLS",
    "STRENGTH",
    "KnowledgeBase",
    "load",
    "reload",
    "infer",
    "infer_naive",
    "ask",
    "search",
    "triage",
    "category_detail",
    "infer_probabilities",
    "RuleIndex",
    "rule_index",
    "invalidate_index",
]
