# -*- coding: utf-8 -*-
"""
dev_server.py —— 零依赖开发后端（stdlib 版）

用途：当本机装不上 fastapi 时，用标准库起一个**接口契约与 main.py 完全一致**的
服务，让前后端可以立刻联调。它复用同一套引擎（rule_engine / bayes_engine /
knowledge），所以推理结果与正式 FastAPI 服务逐字节一致。

启动：
    python dev_server.py            # 默认 127.0.0.1:8000
    PORT=8001 python dev_server.py

正式环境请用 fastapi 版：
    uvicorn main:app --reload --port 8000

接口（与 main.py 一致）
    GET  /api/health
    GET  /api/knowledge/meta
    POST /api/chat/rule    { "evidences": {"E2": true, "E3": true, "E4": false} }
    POST /api/chat/bayes   { "evidences": {...} }
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bayes_engine  # noqa: E402
import knowledge as K  # noqa: E402
import rule_engine  # noqa: E402

ALLOW_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def _err(code, message, http=400):
    return http, {"status": "error", "code": code, "message": message}


def _validate(evidences):
    """与 main.py 的 _validate 保持一致。"""
    if not evidences:
        return _err("EMPTY_INPUT", "请至少观察并选择一项现象后再提交。")
    unknown = [k for k in evidences if k not in K.SYMPTOMS]
    if unknown:
        return _err("UNKNOWN_SYMPTOM", f"未知现象编码：{unknown}")
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "DFS-DevServer/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[dev] %s\n" % (fmt % args))

    # ---------- helpers ----------
    def _cors(self):
        origin = self.headers.get("Origin")
        if origin in ALLOW_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    # ---------- routes ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            return self._json({"status": "ok", "kb_version": K.KB_VERSION})

        if path == "/api/knowledge/meta":
            return self._json(
                {
                    "kb_version": K.KB_VERSION,
                    "storage": "in-memory",
                    "symptoms": [
                        {"code": c, "name": v["name"], "aliases": v.get("aliases", [])}
                        for c, v in K.SYMPTOMS.items()
                    ],
                    "faults": [{"code": c, "name": v["name"]} for c, v in K.FAULTS.items()],
                    "mutex_pairs": [list(p) for p in K.MUTEX_PAIRS],
                }
            )

        if path.startswith("/api/"):
            return self._json({"status": "error", "code": "NOT_FOUND", "message": "no route"}, 404)

        # 非 /api 的 GET 交回 404（本服务只做接口；页面由 Vite 提供）
        return self._json({"status": "error", "code": "NOT_FOUND", "message": "no route"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            payload = json.loads(raw or b"{}")
            if not isinstance(payload, dict):
                raise ValueError
        except Exception:
            return self._json(
                {"status": "error", "code": "BAD_JSON", "message": "请求体不是合法 JSON。"}, 400
            )

        ev = payload.get("evidences")
        if ev is None:
            ev = {}
        if not isinstance(ev, dict):
            return self._json(
                {"status": "error", "code": "BAD_EVIDENCES", "message": "evidences 必须是对象。"}, 400
            )

        bad = _validate(ev)
        if bad is not None:
            code, body = bad
            return self._json(body, code)

        if path == "/api/chat/rule":
            return self._json(rule_engine.run(ev))

        if path == "/api/chat/bayes":
            conflicts = rule_engine.run(ev)["conflicts"]
            if conflicts:
                return self._json(
                    {
                        "status": "warning",
                        "posterior": [],
                        "suggest": "",
                        "confidence": "low",
                        "conflicts": conflicts,
                        "note": "现象组合自相矛盾，概率结论不予输出。",
                    }
                )
            result = bayes_engine.infer(ev)
            result["status"] = "ok"
            result["conflicts"] = []
            result["note"] = "posterior 为互斥假设下的归一化后验概率，求和恒为 1。"
            return self._json(result)

        return self._json({"status": "error", "code": "NOT_FOUND", "message": "no route"}, 404)


def main():
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"[dev_server] KB_VERSION={K.KB_VERSION}  ->  http://{host}:{port}")
    print(f"[dev_server] GET /api/health | /api/knowledge/meta")
    print(f"[dev_server] POST /api/chat/rule | /api/chat/bayes")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
