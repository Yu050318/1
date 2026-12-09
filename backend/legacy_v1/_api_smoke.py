# -*- coding: utf-8 -*-
"""
_api_smoke.py —— 无网络环境下的接口层冒烟测试

本机沙箱无法 pip install fastapi，这里用模块桩把 fastapi/pydantic 顶掉，
直接调用 main.py 里的处理函数，验证：
  - 两个接口的成功响应结构与文档一致
  - posterior 归一化（求和 = 1）
  - 互斥冲突、空输入、未知编码三个错误分支
  - E4 未观察时不产生结论

用法：
    python _api_smoke.py
"""

import json
import sys
import types

# ---------- 模块桩：fastapi ----------
m_fastapi = types.ModuleType("fastapi")


class FastAPI:
    def __init__(self, **kw):
        pass

    def get(self, path):
        def deco(fn):
            return fn

        return deco

    def post(self, path):
        def deco(fn):
            return fn

        return deco

    def add_middleware(self, *a, **kw):
        pass


m_fastapi.FastAPI = FastAPI

m_resp = types.ModuleType("fastapi.responses")


class JSONResponse:
    def __init__(self, content=None, status_code=200, **kw):
        self.content = content
        self.status_code = status_code


m_resp.JSONResponse = JSONResponse

m_cors = types.ModuleType("fastapi.middleware.cors")


class CORSMiddleware:
    def __init__(self, **kw):
        pass


m_cors.CORSMiddleware = CORSMiddleware
m_mw = types.ModuleType("fastapi.middleware")
m_mw.cors = m_cors

m_fastapi.responses = m_resp
m_fastapi.middleware = m_mw

# ---------- 模块桩：pydantic ----------
m_pydantic = types.ModuleType("pydantic")


class BaseModel:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def Field(default=None, **kw):
    if default is not None:
        return default
    return kw.get("default_factory", lambda: {})()


m_pydantic.BaseModel = BaseModel
m_pydantic.Field = Field

sys.modules["fastapi"] = m_fastapi
sys.modules["fastapi.responses"] = m_resp
sys.modules["fastapi.middleware"] = m_mw
sys.modules["fastapi.middleware.cors"] = m_cors
sys.modules["pydantic"] = m_pydantic

from main import DiagnoseRequest, chat_bayes, chat_rule, health, knowledge_meta  # noqa: E402

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}")
    else:
        failed += 1
        print(f"[FAIL] {name}  {detail}")


def call(fn, ev):
    res = fn(DiagnoseRequest(evidences=ev))
    if isinstance(res, JSONResponse):
        return res.status_code, res.content
    return 200, res


print("=" * 70)
print("接口层冒烟测试（模块桩）")
print("=" * 70)

# 1 健康检查
print("\n--- GET /api/health ---")
h = health()
print(json.dumps(h, ensure_ascii=False))
check("health 返回 kb_version", h["kb_version"] == "1.1.0", h)

# 2 知识库元信息
print("\n--- GET /api/knowledge/meta ---")
km = knowledge_meta()
print(f"kb_version={km['kb_version']} storage={km['storage']} "
      f"symptoms={len(km['symptoms'])} faults={len(km['faults'])}")
check("meta 现象数 = 5", len(km["symptoms"]) == 5)
check("meta 故障数 = 4（含 NONE）", len(km["faults"]) == 4)

# 3 规则接口 —— 成功
print("\n--- POST /api/chat/rule  {'E2':T,'E3':T,'E4':T} ---")
code, body = call(chat_rule, {"E2": True, "E3": True, "E4": True})
print("HTTP", code)
print(json.dumps(body, ensure_ascii=False, indent=2))
check("rule HTTP 200", code == 200)
check("rule status=ok", body["status"] == "ok")
check("rule 命中 R2 -> F2",
      len(body["conclusions"]) == 1
      and body["conclusions"][0]["rule_id"] == "R2"
      and body["conclusions"][0]["fault_code"] == "F2")
check("rule 有 predictions", len(body["predictions"]) == 1)
check("rule reason_path 非空", len(body["reason_path"]) == 1)
check("rule 无冲突", body["conflicts"] == [])

# 4 贝叶斯接口 —— 成功，且必须归一化
print("\n--- POST /api/chat/bayes  {'E2':T,'E3':T,'E4':T} ---")
code, body = call(chat_bayes, {"E2": True, "E3": True, "E4": True})
print("HTTP", code)
print(json.dumps(body, ensure_ascii=False, indent=2))
total = round(sum(i["prob"] for i in body["posterior"]), 6)
print(f"\nposterior 求和 = {total}")
check("bayes HTTP 200", code == 200)
check("bayes posterior 求和 = 1", abs(total - 1.0) < 1e-3, total)
check("bayes top1 = F2 0.8289",
      body["posterior"][0]["fault_code"] == "F2"
      and abs(body["posterior"][0]["prob"] - 0.8289) < 5e-4,
      body["posterior"][0])
check("bayes confidence=high", body["confidence"] == "high")
check("bayes 降序排列",
      all(body["posterior"][i]["prob"] >= body["posterior"][i + 1]["prob"]
          for i in range(len(body["posterior"]) - 1)))
check("bayes 含 NONE 桶",
      any(i["fault_code"] == "NONE" for i in body["posterior"]))

# 5 贝叶斯 —— 键盘灯亮分支
print("\n--- POST /api/chat/bayes  {'E2':T,'E3':T,'E4':F} ---")
code, body = call(chat_bayes, {"E2": True, "E3": True, "E4": False})
print(f"HTTP {code}  top1={body['posterior'][0]['fault']} "
      f"{body['posterior'][0]['prob']}  confidence={body['confidence']}")
check("bayes E4=F 时 top1 = F3 0.5867",
      body["posterior"][0]["fault_code"] == "F3"
      and abs(body["posterior"][0]["prob"] - 0.5867) < 5e-4,
      body["posterior"][0])

# 6 互斥冲突 —— 规则
print("\n--- POST /api/chat/rule  {'E1':T,'E2':T} 互斥 ---")
code, body = call(chat_rule, {"E1": True, "E2": True})
print("HTTP", code, json.dumps(body, ensure_ascii=False))
check("rule 互斥 status=warning", body["status"] == "warning")
check("rule 互斥 无结论", body["conclusions"] == [])
check("rule 互斥 conflicts 非空", len(body["conflicts"]) == 1)

# 7 互斥冲突 —— 贝叶斯
print("\n--- POST /api/chat/bayes  {'E1':T,'E2':T} 互斥 ---")
code, body = call(chat_bayes, {"E1": True, "E2": True})
print("HTTP", code, json.dumps(body, ensure_ascii=False))
check("bayes 互斥 status=warning", body["status"] == "warning")
check("bayes 互斥 posterior 为空", body["posterior"] == [])

# 8 空输入
print("\n--- POST /api/chat/rule  {} 空输入 ---")
code, body = call(chat_rule, {})
print("HTTP", code, json.dumps(body, ensure_ascii=False))
check("空输入 HTTP 400", code == 400)
check("空输入 code=EMPTY_INPUT", body["code"] == "EMPTY_INPUT")

# 9 未知编码
print("\n--- POST /api/chat/bayes  {'E9':T} 未知编码 ---")
code, body = call(chat_bayes, {"E9": True})
print("HTTP", code, json.dumps(body, ensure_ascii=False))
check("未知编码 HTTP 400", code == 400)
check("未知编码 code=UNKNOWN_SYMPTOM", body["code"] == "UNKNOWN_SYMPTOM")

# 10 E4 未观察 —— v1.0 的误诊 bug 点
print("\n--- POST /api/chat/rule  {'E2':T,'E3':T} E4 未观察 ---")
code, body = call(chat_rule, {"E2": True, "E3": True})
print("HTTP", code, json.dumps(body, ensure_ascii=False))
check("E4 未观察时无结论（v1.0 会误判 F3）", body["conclusions"] == [])
check("E4 未观察时 status=ok（不是错误）", body["status"] == "ok")
check("E4 未观察时 unused_facts=[E2,E3]", body["unused_facts"] == ["E2", "E3"])

print()
print("=" * 70)
if failed:
    print(f"{failed} 个用例未通过")
    sys.exit(1)
print(f"ALL PASSED（{passed} 项）")
print("=" * 70)
