from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "datasets" / "mini-imagenet"
RESULTS = HERE / "results"
REPORT = HERE.parents[1] / "docs" / "fewshot-experiment.md"
NAMES = {
    "baseline": "普通 ResNet12",
    "calibrated": "特征校准 ResNet12",
    "maml": "MAML ResNet12",
    "none": "无校准",
    "mean": "仅均值校准",
    "variance": "仅方差校准",
    "mean_variance": "均值 + 方差",
    "prototype_update": "仅原型自适应",
    "full": "均值 + 方差 + 自适应原型",
}


def load_results() -> list[dict]:
    path = RESULTS / "episodes.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["rows"]


def make_chart(rows: list[dict]) -> str | None:
    if not rows:
        return None
    labels, means, errors = [], [], []
    selected = [row for row in rows if row["method"] == "baseline" or row["method"] == "maml" or row["ablation"] == "full"]
    for shots in (1, 5):
        subset = [row for row in selected if row["shots"] == shots]
        if not subset:
            continue
        labels.extend([f"{NAMES.get(row['method'], row['method'])}\n{shots}-shot" for row in subset])
        means.extend([row["accuracy"] * 100 for row in subset])
        errors.extend([row["ci95"] * 100 for row in subset])
    if not means:
        return None
    fig, ax = plt.subplots(figsize=(9, 4.8), constrained_layout=True)
    colors = ["#547b91" if "普通" in label else "#d28b48" if "MAML" in label else "#168b83" for label in labels]
    bars = ax.bar(range(len(means)), means, yerr=errors, color=colors, capsize=4, width=.68)
    ax.set_xticks(range(len(labels)), labels, fontsize=9)
    ax.set_ylabel("Accuracy (%)")
    ax.set_ylim(0, min(100, max(means) + max(errors) + 12))
    ax.set_title("mini-ImageNet 5-way few-shot classification (95% CI)", loc="left", weight="bold")
    ax.grid(axis="y", alpha=.2)
    ax.set_axisbelow(True)
    for bar, value in zip(bars, means):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1, f"{value:.1f}", ha="center", fontsize=9)
    output = RESULTS / "accuracy.png"
    fig.savefig(output, dpi=170)
    plt.close(fig)
    return Path(os.path.relpath(output, REPORT.parent)).as_posix()


def main() -> None:
    global RESULTS
    parser = argparse.ArgumentParser(description="Generate the experiment report from measured results")
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    RESULTS = args.results
    rows = load_results()
    chart = make_chart(rows)
    episode_count = rows[0]["episodes"] if rows else "600（默认设置，待运行）"
    cache_ready = all((DATA / f"mini-imagenet-cache-{split}.pkl").is_file() for split in ("train", "val", "test"))
    csv_ready = (DATA / "images").is_dir() and (DATA / "train.csv").is_file()
    data_status = "mini-ImageNet 缓存已找到（train / val / test）。" if cache_ready else ("mini-ImageNet 图片与划分表已找到。" if csv_ready else "未检测到完整 mini-ImageNet 数据；请运行 `prepare_data.py` 后再训练，当前没有实验指标。")
    table = "| 方法 / 消融 | Shots | Accuracy ± 95% CI | Episodes |\n|---|---:|---:|---:|\n"
    if rows:
        for row in rows:
            table += f"| {NAMES.get(row['method'], row['method'])} / {NAMES.get(row['ablation'], row['ablation'])} | {row['shots']} | {row['accuracy'] * 100:.2f}% ± {row['ci95'] * 100:.2f}% | {row['episodes']} |\n"
    else:
        table += "| **待实测** | — | 请运行 `evaluate.py`；此处不填模拟结果 | — |\n"
    figure = f"\n![实测准确率及 95% 置信区间]({chart})\n" if chart else ""
    onnx_path = RESULTS / "onnx-cpu-benchmark.json"
    onnx_summary = "尚无端侧实测数据，请运行 `benchmark_onnx.py`。"
    if onnx_path.is_file():
        bench = json.loads(onnx_path.read_text(encoding="utf-8"))
        onnx_summary = f"ONNX Runtime CPU（{bench.get('cpu') or 'CPU 型号未识别'}），batch=1，预热 {bench['warmup']} 次后测量 {bench['runs']} 次：中位延迟 {bench['latency_ms_median']:.2f} ms，P95 {bench['latency_ms_p95']:.2f} ms；进程 RSS {bench['process_rss_mb_before']:.1f} → {bench['process_rss_mb_after']:.1f} MiB。"
    report = f"""# mini-ImageNet 小样本图像分类实验

## 实验目的

比较普通监督 CNN、MAML 元学习与特征均值/方差校准 + 自适应原型，在新类别只有少量标注时的分类表现，并检验面向端侧 CPU 部署的可行性。所有数值从本仓库脚本实测生成；结果文件缺失时明确标为待测。{data_status}

## 数据与协议

数据集使用 mini-ImageNet 的 100 类、每类 600 张 84×84 彩色图像，并按上游 CSV 的 64/16/20 类划分训练、验证、测试。测试采用 5-way 1-shot 和 5-way 5-shot，每类 15 张 query，共 {episode_count} 个 episode；95% 区间按 episode 准确率计算。校准方案使用无标签 query 集统计，属于 transductive 推理；query 标签只用于离线评估。

## 方法

- **Baseline**：ResNet12 在 64 个训练类上以交叉熵监督训练；测试时以支持样本特征均值构建原型。
- **MAML**：相同 ResNet12 主干，通过 episodic 训练优化初始化，测试时在支持集上执行内循环更新。
- **特征校准**：监督交叉熵加水平翻转视图之间的特征均值/标准差分布对齐损失。测试时按消融设置校准 query 特征统计，并对置信度不低于 0.9 的无标签 query 以 0.25 权重更新类别原型。

## 实测结果

{table}{figure}
结果文件：`experiments/fewshot/results/episodes.json` 与 `episodes.csv`。不同训练种子应分别运行 `train.py`，并在评估时用 `--seeds` 指定对应权重；报告中的置信区间反映 episode 采样不确定性，不替代跨训练种子的方差。

## 消融与讨论

消融依次比较无校准、仅均值、仅方差、均值+方差、仅原型更新及校准+原型更新。若 query 集较小，逐维方差估计会不稳定；高置信伪标签错误时会产生确认偏差，固定的阈值和更新权重也可能不适用于新域。MAML 的内循环训练成本更高，训练类别与目标域差距也可能限制迁移。该 mini-ImageNet 结果不能直接外推至医疗/工业影像；实际部署需要按目标数据重新选择超参数并验证类别漂移和安全边界。

## 端侧验证

导出 ResNet12 编码器为 ONNX，原型计算与校准在后端 NumPy 完成。{onnx_summary} 硬件：运行脚本的 Windows CPU；应在结果中补充 CPU 型号和软件版本后再用于正式报告。

## 相关范式与参考文献

小样本学习常见路线包括基于度量的原型/匹配网络、基于优化的 MAML、基于参数或表示迁移的监督预训练方法，以及利用无标签 query 的 transductive 自适应。特征统计校准可降低 episode 间分布差异，但需要目标 query 分布可用，且高维小样本估计存在方差风险。

1. Vinyals et al., *Matching Networks for One Shot Learning*, NeurIPS 2016.
2. Snell et al., *Prototypical Networks for Few-shot Learning*, NeurIPS 2017.
3. Finn et al., *Model-Agnostic Meta-Learning for Fast Adaptation of Deep Networks*, ICML 2017.
4. Ravi & Larochelle, *Optimization as a Model for Few-Shot Learning*, ICLR 2017.

## 复现

在仓库根目录先按 `experiments/fewshot/README.md` 准备环境和数据，再运行训练、评估、ONNX 导出、CPU benchmark 与本报告生成脚本。数据遵从 ImageNet 使用条款，不随 Git 仓库分发。
"""
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")
    print(args.report)


if __name__ == "__main__":
    main()
