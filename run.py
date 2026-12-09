# -*- coding: utf-8 -*-
"""
run.py —— 一键启动前后端（自动探测带 fastapi 的 Python 解释器）

背景：本机存在多个 Python（Microsoft Store 3.13 / 托管 3.13 / Python314 / Python39 残目录），
fastapi 只装在其中一个里。手动 uvicorn 很容易"在错的解释器里 ModuleNotFoundError"。
本脚本自动找到那个装了 fastapi 的解释器来跑后端，然后用 Node 起 Vite 前端。

用法：
    python run.py            # 前后端一起起（Ctrl+C 全部停止）
    python run.py backend    # 只起后端
    python run.py frontend   # 只起前端
    python run.py --check    # 只做环境探测，不起服务

端口：
    后端 8000（FastAPI），前端 5180（Vite）。
    注意 5173 在本机被「民航售票管理系统」占用，故前端用 5180。
"""

import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "backend")
FRONTEND = os.path.join(HERE, "frontend")

BACKEND_PORT = "8000"
FRONTEND_PORT = "5180"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# ---------------------------------------------------------------- Python 探测

def _has_fastapi(exe):
    if not exe or not os.path.exists(exe):
        return False
    try:
        r = subprocess.run(
            [exe, "-c", "import fastapi,uvicorn"],
            capture_output=True,
            timeout=40,
        )
        return r.returncode == 0
    except Exception:
        return False


def find_backend_python():
    """返回 (解释器路径, 版本描述) 或 (None, None)"""
    cands = []

    # 1) 当前解释器
    cands.append(sys.executable)

    # 2) PATH 上的 python / python3
    for name in ("python", "python3"):
        p = shutil.which(name)
        if p:
            cands.append(p)

    # 3) 常见的 Windows 安装位置
    home = os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    cands += [
        os.path.join(local, "Microsoft", "WindowsApps", "python.exe"),
        os.path.join(local, "Programs", "Python", "Python313", "python.exe"),
        os.path.join(local, "Programs", "Python", "Python312", "python.exe"),
        os.path.join(local, "Programs", "Python", "Python311", "python.exe"),
        os.path.join(home, ".workbuddy", "binaries", "python", "envs", "default", "Scripts", "python.exe"),
        os.path.join(home, ".codebase-cli", "python", "python.exe"),
    ]

    seen = set()
    for exe in cands:
        if not exe:
            continue
        key = os.path.normcase(os.path.abspath(exe)) if os.path.exists(exe) else exe
        if key in seen:
            continue
        seen.add(key)
        if _has_fastapi(exe):
            try:
                v = subprocess.run(
                    [exe, "-c", "import sys,fastapi,uvicorn;print('%d.%d.%d|%s|%s' % (sys.version_info[0],sys.version_info[1],sys.version_info[2],fastapi.__version__,uvicorn.__version__))"],
                    capture_output=True, text=True, timeout=40,
                ).stdout.strip()
            except Exception:
                v = "?"
            return exe, v

    return None, None


def find_node():
    p = shutil.which("node")
    if p:
        return p
    home = os.path.expanduser("~")
    for v in ("24.15.0", "22.22.2-6"):
        c = os.path.join(home, ".workbuddy", "binaries", "node", "versions", v, "node.exe")
        if os.path.exists(c):
            return c
    return None


def find_vite_js():
    p = os.path.join(FRONTEND, "node_modules", "vite", "bin", "vite.js")
    return p if os.path.exists(p) else None


# ---------------------------------------------------------------- 启动

def start_backend(py, ver):
    print(f"[后端] 解释器: {py}")
    print(f"[后端] 版本  : {ver}")
    print(f"[后端] 地址  : http://127.0.0.1:{BACKEND_PORT}   (Swagger: /docs)")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.Popen(
        [py, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", BACKEND_PORT],
        cwd=BACKEND, env=env,
    )


def start_frontend(node, vite_js):
    print(f"[前端] Node   : {node}")
    print(f"[前端] 地址  : http://127.0.0.1:{FRONTEND_PORT}")
    if not vite_js:
        print("[前端] !! 找不到 node_modules/vite/bin/vite.js，请先在 frontend/ 执行 npm install")
        return None
    return subprocess.Popen(
        [node, vite_js, "--host", "127.0.0.1", "--port", FRONTEND_PORT, "--strictPort"],
        cwd=FRONTEND,
    )


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"

    py, ver = find_backend_python()
    node = find_node()
    vite_js = find_vite_js()

    print("=" * 62)
    print("台式机故障诊断专家系统 —— 本地启动器")
    print("=" * 62)
    print(f"[探测] 后端 Python : {py or '未找到带 fastapi 的解释器'}")
    if ver:
        print(f"[探测]     版本    : {ver}")
    print(f"[探测] Node        : {node or '未找到'}")
    print(f"[探测] Vite        : {vite_js or '未找到（需 npm install）'}")
    print("=" * 62)

    if arg == "--check":
        ok = bool(py) and bool(node) and bool(vite_js)
        print("\n环境检查：" + ("全部就绪 ✅" if ok else "有缺失 ❌"))
        return 0 if ok else 1

    procs = []
    try:
        if arg in ("all", "backend"):
            if not py:
                print("\n!! 找不到装了 fastapi 的 Python。请执行：")
                print("   python -m pip install \"fastapi[standard]\"")
                return 1
            procs.append(("后端", start_backend(py, ver)))

        if arg in ("all", "frontend"):
            if not node:
                print("\n!! 找不到 Node。")
                return 1
            p = start_frontend(node, vite_js)
            if p:
                procs.append(("前端", p))

        print("\n服务已启动，按 Ctrl+C 全部停止。\n")
        while True:
            for name, p in procs:
                code = p.poll()
                if code is not None:
                    print(f"[{name}] 进程已退出（exit={code}），一并停止其它服务。")
                    raise KeyboardInterrupt
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n正在停止 ...")
    finally:
        for name, p in procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=8)
                except Exception:
                    p.kill()
                print(f"[{name}] 已停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
