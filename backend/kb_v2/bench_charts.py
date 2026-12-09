# -*- coding: utf-8 -*-
"""版本 2 图表生成：把 bench_prune 的实测数据画成报告 / PPT 可直接引用的 PNG。

为什么单独一个文件
------------------
`bench_prune.py` 只往终端打印，适合开发时看一眼；但作业的「进阶挑战层」明确要求
**绘制折线图 / 柱状图做量化分析**，报告与 PPT 都需要成品图。手抄数字进 Excel 画图
有两个毛病：数字会抄错、重跑基准后图和正文对不上。

这里复用同一套实验函数（BigKB / timeit），跑完直接出图，并把原始数字写成
`docs/charts/bench-data.json` —— 图、JSON、报告正文三者同源，改一次全改。

主题
----
默认出**浅色**（Word 报告用），加 `--theme dark` 出深色版（PPT 深底用）。
配色沿用项目语义：灰蓝 = 版本 1 朴素实现，蓝 = 版本 2 剪枝实现，
红 = 退化场景（剪枝反而更慢），如实标出，不粉饰。

跑法
----
    cd backend
    python kb_v2/bench_charts.py                  # 浅色，输出 docs/charts/
    python kb_v2/bench_charts.py --theme dark     # 深色版，输出 docs/charts/dark/
    python kb_v2/bench_charts.py --theme both     # 两套一起出

matplotlib 只在这个离线脚本里用，**不属于后端运行时依赖**
（`requirements.txt` 仍然只有 fastapi / uvicorn，服务端零绘图依赖）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:                                                    # 包内导入
    from kb_v2 import load
    from kb_v2.bench_prune import BigKB, timeit
    from kb_v2.engine_v2 import infer, infer_naive
except ImportError:                                     # 直接运行本文件
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from kb_v2 import load
    from kb_v2.bench_prune import BigKB, timeit
    from kb_v2.engine_v2 import infer, infer_naive

import matplotlib
matplotlib.use("Agg")                                   # 无窗口后端：只出文件
import matplotlib.pyplot as plt                          # noqa: E402
from matplotlib.ticker import FuncFormatter              # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "docs", "charts")

# 中文必须显式指定字体，否则 matplotlib 出一堆方框。
plt.rcParams["font.sans-serif"] = [
    "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC", "DejaVu Sans",
]
plt.rcParams["axes.unicode_minus"] = False

THEMES = {
    "light": {
        "bg": "#ffffff", "fg": "#1f2733", "sub": "#5b6675", "grid": "#e3e8ef",
        "naive": "#94a3b8", "prune": "#2563eb", "accent": "#0ea5e9",
        "violet": "#7c3aed", "danger": "#dc2626", "bar_edge": "#ffffff",
    },
    "dark": {
        "bg": "#0b1220", "fg": "#e6edf7", "sub": "#8fa3bd", "grid": "#1e293b",
        "naive": "#64748b", "prune": "#38bdf8", "accent": "#22d3ee",
        "violet": "#a78bfa", "danger": "#f87171", "bar_edge": "#0b1220",
    },
}


# ----------------------------------------------------------------------
# 一、采数（与 bench_prune 完全同一套构造，保证数字可比）
# ----------------------------------------------------------------------
def collect(base) -> dict:
    obs_codes = list(base.observations()[:6])
    obs = {c: (i % 3 != 0) for i, c in enumerate(obs_codes)}

    # 实验一 A：纯正向（关部分命中）
    scale = []
    for copies in (1, 3, 5, 10):
        kb = BigKB(base, copies)
        # 283 条时剪枝只要 10 µs 量级，采样不足会让「×N 倍」这种比值四处乱跳
        n = 200 if copies == 1 else 40
        tn = timeit(lambda: infer_naive(obs, kb, near_miss=False), n)
        tp = timeit(lambda: infer(obs, kb, near_miss=False), n)
        st = infer(obs, kb, near_miss=False)["stats"]
        # 实验一 B：完整流程
        tn_full = timeit(lambda: infer_naive(obs, kb), n)
        tp_full = timeit(lambda: infer(obs, kb), n)
        st_full = infer(obs, kb)["stats"]
        scale.append({
            "rules": len(kb.rules),
            "naive_ms": round(tn, 4),
            "prune_ms": round(tp, 4),
            "speedup": round(tn / tp, 2) if tp else None,
            "naive_ops": st["naive_scan_ops"],
            "prune_ops": st["evaluated"],
            "prune_rate": round(st["prune_rate"], 4),
            "naive_ms_full": round(tn_full, 4),
            "prune_ms_full": round(tp_full, 4),
            "speedup_full": round(tn_full / tp_full, 2) if tp_full else None,
            "nm_candidates": st_full["near_miss_candidates"],
        })

    # 实验二：典型交互场景（真实库 283 条）
    syms = base.observations()
    cases_raw = [
        ("刚进入（无观测）", {}),
        ("答第 1 问", {"E27": True}),
        ("答第 3 问", {"E27": True, "E28": True, "E29": False}),
        ("选方向（20 项）", {s: True for s in syms[:20]}),
        ("全真（629 项）", {s: True for s in syms}),
        ("全假（629 项）", {s: False for s in syms}),
    ]
    cases = []
    for name, ob in cases_raw:
        # 全量观测场景的耗时贴着 1.0× 抖（剪枝省下的扫描 ≈ 集合构造成本），
        # 40 次采样量出来会在 0.84~1.08 之间跳 —— 报告要引用，必须加大样本取中位数。
        tn = timeit(lambda: infer_naive(ob, base), 120)
        tp = timeit(lambda: infer(ob, base), 120)
        st = infer(ob, base)["stats"]
        cases.append({
            "case": name,
            "naive_ms": round(tn, 4),
            "prune_ms": round(tp, 4),
            "speedup": round(tn / tp, 2) if tp else None,
            "prune_ops": st["evaluated"],
            "naive_ops": st["naive_scan_ops"],
            "nm_candidates": st["near_miss_candidates"],
        })

    # 实验三：索引成本
    big = BigKB(base, 10)
    import time as _t
    t0 = _t.perf_counter()
    from kb_v2.prune_index import get_index
    ix = get_index(big)
    idx_ms = (_t.perf_counter() - t0) * 1000
    t0 = _t.perf_counter()
    for _ in range(1000):
        infer({}, base)
    loop_ms = (_t.perf_counter() - t0) * 1000
    index_cost = {
        "rules": ix.n,
        "build_ms": round(idx_ms, 2),
        "us_per_rule": round(idx_ms / ix.n * 1000, 2),
        "symbols": len(ix.by_symbol),
        "conclusions": len(ix.by_conclusion),
        "short_e": len(ix.short_e),
        "f_rules": len(ix.f_rules),
        "loop_1000_ms": round(loop_ms, 1),
        "per_run_ms": round(loop_ms / 1000, 4),
    }

    return {
        "base": {
            "rules": len(base.rules),
            "symbols": len(base.symbols),
            "observations": len(base.observations()),
        },
        "scale": scale,
        "cases": cases,
        "index_cost": index_cost,
    }


# ----------------------------------------------------------------------
# 二、绘图工具
# ----------------------------------------------------------------------
def _style(ax, c, title, ylabel, xlabel=""):
    ax.set_facecolor(c["bg"])
    ax.figure.patch.set_facecolor(c["bg"])
    ax.set_title(title, color=c["fg"], fontsize=13, pad=14, fontweight="bold")
    ax.set_ylabel(ylabel, color=c["sub"], fontsize=10)
    if xlabel:
        ax.set_xlabel(xlabel, color=c["sub"], fontsize=10)
    ax.tick_params(colors=c["sub"], labelsize=9)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(c["grid"])
    ax.grid(True, axis="y", color=c["grid"], linewidth=0.8, alpha=0.9)
    ax.set_axisbelow(True)


def _save(fig, path):
    # 底部留 4.5% 给 _foot 脚注 —— tight_layout 不会自动避开 fig.text
    fig.tight_layout(rect=(0, 0.045, 1, 1))
    fig.savefig(path, dpi=200, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"  ✓ {os.path.basename(path)}")


def _note(ax, text, c, xy, ha="right"):
    """图内说明文字：带半透明底衬，压在网格或曲线上也能读清。"""
    ax.text(*xy, text, transform=ax.transAxes, ha=ha, va="center",
            fontsize=9, color=c["sub"],
            bbox=dict(boxstyle="round,pad=0.35", fc=c["bg"], ec="none", alpha=0.88))


def _foot(fig, text, c):
    """图脚注：统一贴在图外底部，绝不与数据区抢地方。"""
    # x 留到 0.985：紧贴 1.0 时右端会被画布裁掉半个字
    fig.text(0.985, 0.008, text, ha="right", va="bottom", fontsize=8.4,
             color=c["sub"])


# ----------------------------------------------------------------------
# 三、四张图
# ----------------------------------------------------------------------
def fig_scale_time(data, c, out):
    """图 1｜规则规模 vs 单次推理耗时（纯正向推理）—— 本版的核心图。"""
    xs = [d["rules"] for d in data["scale"]]
    yn = [d["naive_ms"] for d in data["scale"]]
    yp = [d["prune_ms"] for d in data["scale"]]

    fig, ax = plt.subplots(figsize=(7.6, 4.6))
    _style(ax, c, "图 1  规则规模增长时的单次推理耗时（观测固定 6 项）",
           "单次推理耗时 / ms", "知识库规则数 / 条")

    ax.plot(xs, yn, "o-", color=c["naive"], linewidth=2.2, markersize=7,
            label="版本 1：全表扫描（朴素）")
    ax.plot(xs, yp, "o-", color=c["prune"], linewidth=2.6, markersize=7,
            label="版本 2：索引 + 议程剪枝")

    for x, y in zip(xs, yn):
        ax.annotate(f"{y:.2f}", (x, y), textcoords="offset points", xytext=(0, 10),
                    ha="center", fontsize=8.5, color=c["naive"])
    for x, y in zip(xs, yp):
        # 剪枝线几乎贴在轴上，标注往上放，并加底衬以免压住线
        ax.annotate(f"{y:.3f}", (x, y), textcoords="offset points", xytext=(0, 11),
                    ha="center", fontsize=8.5, color=c["prune"],
                    bbox=dict(boxstyle="round,pad=0.15", fc=c["bg"], ec="none", alpha=0.9))

    ax.set_xticks(xs)
    # 上下都留白：上方给末点标注，下方不让数值贴上 x 轴刻度
    ax.set_ylim(-max(yn) * 0.06, max(yn) * 1.14)
    ax.legend(frameon=False, labelcolor=c["fg"], fontsize=9.5, loc="upper left")
    _note(ax, f"规则数 ×10：朴素版耗时 ×{yn[-1] / yn[0]:.1f}，剪枝版仅 ×{yp[-1] / yp[0]:.1f}",
          c, (0.97, 0.28))
    _save(fig, os.path.join(out, "fig1-scale-time.png"))


def fig_scale_space(data, c, out):
    """图 2｜搜索空间对比：实际评估的规则条数 + 剪枝率。

    作业要求的「迭代次数 / 搜索空间」两个指标都落在这张图上。
    """
    xs = [d["rules"] for d in data["scale"]]
    on = [d["naive_ops"] for d in data["scale"]]
    op = [d["prune_ops"] for d in data["scale"]]
    rate = [d["prune_rate"] * 100 for d in data["scale"]]

    fig, ax = plt.subplots(figsize=(7.6, 4.6))
    _style(ax, c, "图 2  搜索空间对比：一次推理实际评估了多少条规则",
           "规则评估次数 / 次", "知识库规则数 / 条")

    idx = range(len(xs))
    b1 = ax.bar([i - 0.19 for i in idx], on, width=0.36, color=c["naive"],
                edgecolor=c["bar_edge"], linewidth=0.6, label="版本 1：全表扫描")
    b2 = ax.bar([i + 0.19 for i in idx], op, width=0.36, color=c["prune"],
                edgecolor=c["bar_edge"], linewidth=0.6, label="版本 2：议程剪枝")

    ax.set_xticks(list(idx))
    ax.set_xticklabels([f"{x}\n({x / xs[0]:.0f}×)" for x in xs])
    ax.bar_label(b1, fmt="%d", padding=2, fontsize=8, color=c["naive"])
    ax.bar_label(b2, fmt="%d", padding=2, fontsize=8.5, color=c["prune"],
                 fontweight="bold")
    ax.set_ylim(0, max(on) * 1.14)

    ax2 = ax.twinx()
    ax2.plot(list(idx), rate, "s--", color=c["violet"], linewidth=1.8,
             markersize=6, label="剪枝率（右轴）")
    # 右轴上限定高到 118%，把 97% 的折线与它的标注让到安全区
    ax2.set_ylim(0, 118)
    ax2.set_ylabel("剪枝率 / %", color=c["violet"], fontsize=10)
    ax2.tick_params(colors=c["violet"], labelsize=9)
    for side in ("top", "left"):
        ax2.spines[side].set_visible(False)
    ax2.spines["right"].set_color(c["grid"])
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}%"))
    for i, v in zip(idx, rate):
        # 标注压到折线下方：上方要留给图例，且 97% 已接近右轴顶
        ax2.annotate(f"{v:.1f}%", (i, v), textcoords="offset points", xytext=(0, -16),
                     ha="center", va="top", fontsize=8.5, color=c["violet"],
                     bbox=dict(boxstyle="round,pad=0.15", fc=c["bg"], ec="none", alpha=0.9))

    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    # 图例移到图外顶部横排：图内左上被折线占着，放里面必然压字
    ax.set_title("图 2  搜索空间对比：一次推理实际评估了多少条规则",
                 color=c["fg"], fontsize=13, pad=40, fontweight="bold")
    ax.legend(h1 + h2, l1 + l2, frameon=False, labelcolor=c["fg"],
              fontsize=9, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3)
    # 图内柱子从 y=0 铺到顶，没有贯穿的空白带；这条说明放在图外，别压柱
    _foot(fig, f"{xs[-1]} 条规则下仍需评估 {op[-1]} 条 —— 实际搜索空间与规则总量基本脱钩",
          c)
    _save(fig, os.path.join(out, "fig2-search-space.png"))


def fig_cases(data, c, out):
    """图 3｜典型交互场景的提速比（横柱；<1 的退化场景用红色如实标出）。"""
    cases = data["cases"]
    names = [d["case"] for d in cases]
    vals = [d["speedup"] for d in cases]

    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    _style(ax, c, "图 3  典型交互场景的提速比（真实库 283 条规则）",
           "", "提速比（朴素耗时 ÷ 剪枝耗时）")

    # 阈值取 0.95 而非 1.0：贴着 1.0 的抖动属于测量噪声，不能拿来说「剪枝更慢」。
    # 只有明显低于 1.0 才算退化场景。
    colors = [c["danger"] if v < 0.95 else c["prune"] for v in vals]
    bars = ax.barh(names, vals, color=colors, height=0.56, edgecolor=c["bar_edge"])
    ax.bar_label(bars, fmt="%.2f×", padding=4, fontsize=9,
                 color=c["fg"], fontweight="bold")
    ax.axvline(1.0, color=c["sub"], linewidth=1.0, linestyle=(0, (4, 3)), alpha=0.8)
    ax.set_xlim(0, max(vals) * 1.30)
    ax.grid(True, axis="x", color=c["grid"], linewidth=0.8)
    ax.grid(False, axis="y")
    ax.invert_yaxis()          # 最常用的「刚进入」排在最上面，符合阅读顺序
    _foot(fig, "虚线 1.0× = 两者持平；红色 = 明显慢于全表扫描（< 0.95×，见文档第六节边界说明）", c)
    _save(fig, os.path.join(out, "fig3-cases-speedup.png"))


def fig_full_flow(data, c, out):
    """图 4｜完整流程（含部分命中 near_miss）的耗时对比。

    这张图和图 1 的差别要讲清楚：正推被剪到几乎不涨，但 near_miss 必须遍历
    「短规则」全集，所以整体提速被压在 2 倍 —— 图要如实呈现这个天花板。
    """
    xs = [d["rules"] for d in data["scale"]]
    yn = [d["naive_ms_full"] for d in data["scale"]]
    yp = [d["prune_ms_full"] for d in data["scale"]]

    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    _style(ax, c, "图 4  完整流程耗时（正推 + 部分命中 near_miss）",
           "单次推理耗时 / ms", "知识库规则数 / 条")

    ax.plot(xs, yn, "o-", color=c["naive"], linewidth=2.2, markersize=7,
            label="版本 1：全表扫描")
    ax.plot(xs, yp, "o-", color=c["prune"], linewidth=2.6, markersize=7,
            label="版本 2：剪枝")

    for i in range(len(xs)):
        if xs[i] in (xs[0], xs[-1]):
            # 首点两条线挨得近，只在右侧错开上下位置；末点放线上/下方
            if i == 0:
                ax.annotate(f"{yn[i]:.2f}", (xs[i], yn[i]), textcoords="offset points",
                            xytext=(14, 9), ha="left", va="center",
                            fontsize=8.5, color=c["naive"])
                ax.annotate(f"{yp[i]:.2f}", (xs[i], yp[i]), textcoords="offset points",
                            xytext=(14, -11), ha="left", va="center",
                            fontsize=8.5, color=c["prune"])
            else:
                ax.annotate(f"{yn[i]:.2f}", (xs[i], yn[i]), textcoords="offset points",
                            xytext=(0, 11), ha="center", va="bottom",
                            fontsize=8.5, color=c["naive"])
                ax.annotate(f"{yp[i]:.2f}", (xs[i], yp[i]), textcoords="offset points",
                            xytext=(0, -13), ha="center", va="top",
                            fontsize=8.5, color=c["prune"])

    ax.set_xticks(xs)
    # 下方多留一截：首点数值要写在蓝线下面，不能贴 x 轴刻度
    ax.set_ylim(-max(yn) * 0.10, max(yn) * 1.10)
    ax.legend(frameon=False, labelcolor=c["fg"], fontsize=9.5, loc="upper left")
    # 两条线中间的空档不够长，这句放图外，免得压线
    _foot(fig, "near_miss 需遍历「短规则」全集（语义要求），故整体提速≈2× 而非正推环节的 30×", c)
    _save(fig, os.path.join(out, "fig4-full-flow.png"))


# ----------------------------------------------------------------------
# 四、入口
# ----------------------------------------------------------------------
def render(data, theme: str):
    c = THEMES[theme]
    out = OUT_DIR if theme == "light" else os.path.join(OUT_DIR, "dark")
    os.makedirs(out, exist_ok=True)
    print(f"[{theme}] → {out}")
    fig_scale_time(data, c, out)
    fig_scale_space(data, c, out)
    fig_cases(data, c, out)
    fig_full_flow(data, c, out)


def main():
    ap = argparse.ArgumentParser(description="版本 2 基准图表生成")
    ap.add_argument("--theme", choices=("light", "dark", "both"), default="light")
    ap.add_argument("--json", default=os.path.join(OUT_DIR, "bench-data.json"),
                    help="原始数据落盘路径")
    args = ap.parse_args()

    base = load()
    print(f"基线知识库：{len(base.rules)} 条规则 / {len(base.symbols)} 个符号，开始采数…")
    data = collect(base)

    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"原始数据 → {args.json}\n")

    themes = ("light", "dark") if args.theme == "both" else (args.theme,)
    for t in themes:
        render(data, t)
    print("\n完成。图与 JSON 同源，报告正文直接引用 bench-data.json 的数字。")


if __name__ == "__main__":
    main()
