# -*- coding: utf-8 -*-
"""
main.py —— FastAPI 入口（v2.0）

启动：
    uvicorn main:app --reload --port 8000

v2.0 相比 v1.1 的变化
--------------------
1. 知识层换成规则库 v2.0（CSV + overlay），**概率推理重建为 Noisy-OR 贝叶斯网络**：
   v2.0 的 266 个结论互不排斥，v1 的「互斥假设归一化后验」不再适用（故一度下线）。
   现由 `kb_v2/bayes_v2.py` 提供「基于规则证据的置信度」——CPT 由规则置信度
   （CSV probability 列，可空）与未观测前提的先验满足概率生成，互不排斥、不归一化为 1。
   详见該模块文档。
2. 现象规模从 5 个涨到 629 个，复选框 UI 作废。新增「反向问询」接口
   `/api/chat/ask`（给目标结论 → 还缺哪些现象）与「现象搜索」`/api/search`。
3. `/api/knowledge/symbols` 一次性下发全量符号表（889 条），前端据此做本地过滤，
   避免每敲一个字都打后端。
4. 推理结果新增 `near_misses`（只差 1~2 项证据的接近结论）—— 这是 256 个
   「孤证结论」的兜底：缺一项证据也不会给一片空白，而是告诉你再确认什么。
5. 所有异常统一走 { "status": "error", "code": ..., "message": ... }。
"""

import json
from typing import Dict, List, Optional, Union

from fastapi import FastAPI, Query, Request
from starlette.datastructures import UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from kb_v2 import ask as kb_ask
from kb_v2 import category_detail as kb_category
from kb_v2 import infer as kb_infer
from kb_v2 import infer_probabilities as kb_bayes
from kb_v2 import invalidate_index as kb_invalidate_index
from kb_v2 import load as kb_load
from kb_v2 import reload as kb_reload
from kb_v2 import rule_index as kb_rule_index
from kb_v2 import search as kb_search
from kb_v2 import triage as kb_triage
from kb_v2.ds_engine import SENSORS, infer_memory
from fewshot import model_status as fewshot_model_status
from fewshot import predict as fewshot_predict

KB = kb_load()
KB_VERSION = KB.meta.get("version") or "2.0"
OVERLAY_VERSION = KB.meta.get("overlay_version")

app = FastAPI(title="台式机故障诊断专家系统 API", version=KB_VERSION)

# 前端可能落在 5173（默认）或 5180（5173 被其它项目占用时的备用端口）
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:5180", "http://127.0.0.1:5180",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------------------------------------------------------------------
# 请求模型与校验
# ----------------------------------------------------------------------
class DiagnoseRequest(BaseModel):
    # 只放「已观察」的现象；未观察的直接不要出现在字典里。
    # True = 已观察到成立，False = 已观察到不成立
    # strict：拒绝 "yes"/1 这类会被静默转成 bool 的写法 —— 推理输入必须明确，
    # 让「用户没勾」与「用户说了不成立」在传输层就不可能混淆。
    model_config = ConfigDict(strict=True)

    evidences: Dict[str, bool] = Field(default_factory=dict)


class AskRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    goal: str = Field(default="", description="目标结论编码（F51）或中文标签")
    evidences: Dict[str, bool] = Field(default_factory=dict)


class DSRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    evidences: Dict[str, bool] = Field(default_factory=dict)
    reliabilities: Dict[str, float] = Field(default_factory=dict)

    @field_validator('reliabilities')
    @classmethod
    def valid_reliabilities(cls, values):
        import math
        if any(not math.isfinite(v) or not 0 <= v <= 1 for v in values.values()):
            raise ValueError('可靠度必须在 [0,1] 内且为有限数')
        return values


def _err(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code,
                        content={"status": "error", "code": code, "message": message})


def _validate_evidences(evidences: Dict[str, bool]) -> Optional[JSONResponse]:
    if not isinstance(evidences, dict):
        return _err(400, "BAD_TYPE", "evidences 必须是对象：{ \"E12\": true }")
    if not evidences:
        return _err(400, "EMPTY_INPUT", "请至少标注一项现象（成立 / 不成立）后再提交。")
    bad_type = [k for k, v in evidences.items() if not isinstance(v, bool)]
    if bad_type:
        return _err(400, "BAD_VALUE",
                    f"现象取值必须是 true / false（不接受 null 或字符串）：{bad_type}")
    unknown = [k for k in evidences if k not in KB.symbols]
    if unknown:
        return _err(400, "UNKNOWN_SYMBOL", f"未知现象编码：{unknown}")
    not_symptom = [k for k in evidences if k.startswith("F")]
    if not_symptom:
        return _err(400, "NOT_OBSERVABLE",
                    f"结论编码不能作为观测输入（它由推理产出）：{not_symptom}")
    ctx = [k for k in evidences if k in ("E1",)]
    if ctx:
        return _err(400, "CONTEXT_NOT_INPUT",
                    "E1 是上下文（进入本诊断器即成立），不需要也不应作为输入。")
    return None


# ----------------------------------------------------------------------
# 元信息
# ----------------------------------------------------------------------
@app.get("/api/health")
def health():
    """健康检查 + 引擎形态（版本 2 起带剪枝索引规模，便于确认索引已建好）。"""
    ix = kb_rule_index(KB)
    return {
        "status": "ok",
        "kb_version": KB_VERSION,
        "overlay_version": OVERLAY_VERSION,
        "rules": KB.meta.get("forward_rules"),
        "symbols": KB.meta.get("symbols"),
        "engine": "三值正向链式推理 + 部分命中（索引 + 议程剪枝）",
        "engine_version": "v2.0-prune",
        "prune": {
            "inverted_index": len(ix.by_symbol),
            "short_rules": len(ix.short_e),
            "chain_rules": len(ix.f_rules),
        },
        "bayes": "noisy-or-bayes-v1",
        "ds": "binary-memory-ds-v1",
    }


@app.get("/api/knowledge/meta")
def knowledge_meta():
    """知识库元信息（不含规则体）。前端启动时先拉这个。"""
    return KB.meta_public()


@app.get("/api/knowledge/symbols")
def knowledge_symbols(kind: Optional[str] = Query(None, description="E / F，缺省全部")):
    """全量符号表。前端据此做本地现象搜索与中文名展示，避免逐字打后端。

    629 现象 + 267 结论 ≈ 900 条，JSON 约 60KB —— 一次拉取可接受。
    """
    kinds = (kind.upper(),) if kind else ("E", "F")
    items = [
        {"code": c, "label": l, "kind": KB.symbol_kind.get(c, c[0]),
         "source": KB.symbol_source.get(c, "csv"),
         "is_context": c in ("E1",)}
        for c, l in KB.symbols.items()
        if c[0] in kinds
    ]
    items.sort(key=lambda x: (x["kind"], int(x["code"][1:])))
    return {"count": len(items), "items": items}


@app.get("/api/knowledge/category/{name}")
def knowledge_category(name: str):
    """某个类别下的现象 / 结论 / 规则 —— UI 的「按类别分诊」用它。

    629 个现象没法平铺；但一个类别下通常只有一二十个现象，且共享同一故障场景，
    用户能在这个尺度上完成勾选。
    """
    detail = kb_category(name, KB)
    if not detail["rules"]:
        return _err(404, "NO_SUCH_CATEGORY", f"没有名为「{name}」的类别。")
    return detail


@app.get("/api/knowledge/triage")
def knowledge_triage():
    """分诊入口：阶段分类规则 + 类别清单。

    629 个现象不可能一次勾完，用户需要「从哪儿开始」的锚点。
    """
    return kb_triage(KB)


@app.get("/api/search")
def api_search(q: str = Query(..., min_length=1),
               kind: Optional[str] = Query(None, description="E / F"),
               limit: int = Query(20, ge=1, le=100)):
    """按编码或中文标签模糊搜索符号。"""
    kinds = (kind.upper(),) if kind else ("E",)
    return {"query": q, "items": kb_search(q, KB, kinds=kinds, limit=limit)}


# ----------------------------------------------------------------------
# 推理
# ----------------------------------------------------------------------
@app.post("/api/chat/rule")
def chat_rule(req: DiagnoseRequest):
    """三值正向链式推理（v2.0 主线引擎）。"""
    err = _validate_evidences(req.evidences)
    if err is not None:
        return err
    return kb_infer(req.evidences, KB)


@app.post("/api/chat/ask")
def chat_ask(req: AskRequest):
    """反向问询：给定目标结论，回答「要确认/排除它，还缺哪些现象」。"""
    if not req.goal.strip():
        return _err(400, "EMPTY_GOAL", "请提供目标结论编码（如 F51）或中文标签。")
    err = _validate_evidences(req.evidences) if req.evidences else None
    if err is not None:
        return err
    res = kb_ask(req.goal, req.evidences, KB)
    if not res["branches"]:
        return _err(404, "NO_SUCH_GOAL",
                    f"没有指向「{req.goal}」的规则，无法给出验证路径。")
    return res


@app.post("/api/chat/bayes")
def chat_bayes(req: DiagnoseRequest):
    """贝叶斯概率推理（Noisy-OR 贝叶斯网络）。

    与 v1.1 的差异：不再把结论当成互斥假设归一化成和为 1 ——
    v2.0 的 266 个结论可以同时成立（多个原因并存），互斥归一化会抹掉这一点。
    本接口输出「基于规则证据的置信度」，互不排斥、不要求和为 1，
    并如实标注数字来源（人工标定 / 按规则类型推导）。
    """
    err = _validate_evidences(req.evidences)
    if err is not None:
        return err
    return kb_bayes(req.evidences, KB)


# ----------------------------------------------------------------------
# 开发辅助
# ----------------------------------------------------------------------
@app.get("/api/knowledge/ds")
def ds_model():
    """公开教学证据模型与默认参数，不把假设包装为标定结果。"""
    return {'target': 'F59', 'sensors': SENSORS, 'calibrated': False}


@app.post("/api/chat/ds")
def chat_ds(req: DSRequest):
    err = _validate_evidences(req.evidences) if req.evidences else None
    if err is not None:
        return err
    try:
        return infer_memory(req.evidences, req.reliabilities, KB)
    except ValueError as exc:
        return _err(400, 'BAD_DS_INPUT', str(exc))


@app.post("/api/knowledge/reload")
def knowledge_reload():
    """重载 CSV / overlay（开发期改完规则不用重启进程）。

    注意：这是给开发联调用的，生产环境应当移除或加鉴权。
    """
    global KB, KB_VERSION, OVERLAY_VERSION
    KB = kb_reload()
    KB_VERSION = KB.meta.get("version") or KB_VERSION
    OVERLAY_VERSION = KB.meta.get("overlay_version")
    return {"status": "ok", "reloaded": True, **KB.meta_public()}


@app.get("/api/fewshot/models")
def fewshot_models():
    return fewshot_model_status()


@app.post("/api/fewshot/predict")
async def fewshot_classify(request: Request):
    try:
        async with request.form(max_files=55, max_fields=4) as form:
            support_files = form.getlist("support_files")
            query_files = form.getlist("query_files")
            method = form.get("method", "calibrated")
            if not isinstance(method, str) or method not in ("baseline", "calibrated"):
                return _err(400, "BAD_METHOD", "method must be baseline or calibrated")
            encoded_labels = form.get("support_labels", "[]")
            if not isinstance(encoded_labels, str):
                return _err(400, "BAD_LABELS", "support_labels must be a JSON array")
            labels = json.loads(encoded_labels)
            if not isinstance(labels, list) or any(not isinstance(label, str) or not label.strip() or len(label) > 100 for label in labels):
                return _err(400, "BAD_LABELS", "support_labels must contain non-empty class names of at most 100 characters")
            if not support_files or not query_files or any(not isinstance(file, UploadFile) for file in support_files + query_files):
                return _err(400, "BAD_FILES", "support_files and query_files must contain uploaded images")
            if len(support_files) > 25 or len(query_files) > 30:
                return _err(413, "TOO_MANY_IMAGES", "maximum 25 support and 30 query images")
            files = support_files + query_files
            if any(file.size is not None and file.size > 5 * 1024 * 1024 for file in files):
                return _err(413, "IMAGE_TOO_LARGE", "each image must be no larger than 5 MiB")
            if sum(file.size or 0 for file in files) > 100 * 1024 * 1024:
                return _err(413, "UPLOAD_TOO_LARGE", "combined image payload exceeds 100 MiB")
            support = [await file.read(5 * 1024 * 1024 + 1) for file in support_files]
            query = [(file.filename or f"query-{index + 1}", await file.read(5 * 1024 * 1024 + 1)) for index, file in enumerate(query_files)]
        return fewshot_predict(method, support, labels, query)
    except AssertionError:
        return _err(503, "MULTIPART_UNAVAILABLE", "Install backend/requirements.txt to enable image uploads")
    except FileNotFoundError as exc:
        return _err(503, "MODEL_UNAVAILABLE", str(exc))
    except RuntimeError as exc:
        return _err(503, "FEWSHOT_RUNTIME_UNAVAILABLE", str(exc))
    except ValueError as exc:
        return _err(400, "BAD_FEWSHOT_INPUT", str(exc))
