# mini-ImageNet 小样本图像分类实验

## 实验目的

比较普通监督 CNN、MAML 元学习与特征均值/方差校准 + 自适应原型，在新类别只有少量标注时的分类表现，并检验面向端侧 CPU 部署的可行性。所有数值从本仓库脚本实测生成；结果文件缺失时明确标为待测。mini-ImageNet 缓存已找到（train / val / test）。

## 数据与协议

数据集使用 mini-ImageNet 的 100 类、每类 600 张 84×84 彩色图像，并按上游 CSV 的 64/16/20 类划分训练、验证、测试。测试采用 5-way 1-shot 和 5-way 5-shot，每类 15 张 query，共 20 个 episode；95% 区间按 episode 准确率计算。校准方案使用无标签 query 集统计，属于 transductive 推理；query 标签只用于离线评估。

## 方法

- **Baseline**：ResNet12 在 64 个训练类上以交叉熵监督训练；测试时以支持样本特征均值构建原型。
- **MAML**：相同 ResNet12 主干，通过 episodic 训练优化初始化，测试时在支持集上执行内循环更新。
- **特征校准**：监督交叉熵加水平翻转视图之间的特征均值/标准差分布对齐损失。测试时按消融设置校准 query 特征统计，并对置信度不低于 0.9 的无标签 query 以 0.25 权重更新类别原型。

## 实测结果

| 方法 / 消融 | Shots | Accuracy ± 95% CI | Episodes |
|---|---:|---:|---:|
| 普通 ResNet12 / 无校准 | 1 | 41.60% ± 3.49% | 20 |
| 特征校准 ResNet12 / 无校准 | 1 | 43.73% ± 3.97% | 20 |
| 特征校准 ResNet12 / 仅均值校准 | 1 | 42.40% ± 3.62% | 20 |
| 特征校准 ResNet12 / 仅方差校准 | 1 | 42.73% ± 3.73% | 20 |
| 特征校准 ResNet12 / 均值 + 方差 | 1 | 42.80% ± 3.90% | 20 |
| 特征校准 ResNet12 / 仅原型自适应 | 1 | 41.47% ± 4.07% | 20 |
| 特征校准 ResNet12 / 均值 + 方差 + 自适应原型 | 1 | 43.53% ± 3.66% | 20 |
| 普通 ResNet12 / 无校准 | 5 | 57.00% ± 4.50% | 20 |
| 特征校准 ResNet12 / 无校准 | 5 | 59.13% ± 5.18% | 20 |
| 特征校准 ResNet12 / 仅均值校准 | 5 | 59.27% ± 5.14% | 20 |
| 特征校准 ResNet12 / 仅方差校准 | 5 | 59.27% ± 5.06% | 20 |
| 特征校准 ResNet12 / 均值 + 方差 | 5 | 59.73% ± 5.09% | 20 |
| 特征校准 ResNet12 / 仅原型自适应 | 5 | 57.93% ± 5.11% | 20 |
| 特征校准 ResNet12 / 均值 + 方差 + 自适应原型 | 5 | 59.53% ± 4.57% | 20 |

![实测准确率及 95% 置信区间](../experiments/fewshot/results/accuracy.png)

结果文件：`experiments/fewshot/results/episodes.json` 与 `episodes.csv`。不同训练种子应分别运行 `train.py`，并在评估时用 `--seeds` 指定对应权重；报告中的置信区间反映 episode 采样不确定性，不替代跨训练种子的方差。

## 消融与讨论

消融依次比较无校准、仅均值、仅方差、均值+方差、仅原型更新及校准+原型更新。若 query 集较小，逐维方差估计会不稳定；高置信伪标签错误时会产生确认偏差，固定的阈值和更新权重也可能不适用于新域。MAML 的内循环训练成本更高，训练类别与目标域差距也可能限制迁移。该 mini-ImageNet 结果不能直接外推至医疗/工业影像；实际部署需要按目标数据重新选择超参数并验证类别漂移和安全边界。

## 端侧验证

导出 ResNet12 编码器为 ONNX，原型计算与校准在后端 NumPy 完成。ONNX Runtime CPU（AMD64 Family 25 Model 117 Stepping 2, AuthenticAMD），batch=1，预热 20 次后测量 200 次：中位延迟 53.19 ms，P95 58.69 ms；进程 RSS 97.9 → 97.9 MiB。 硬件：运行脚本的 Windows CPU；应在结果中补充 CPU 型号和软件版本后再用于正式报告。

## 相关范式与参考文献

小样本学习常见路线包括基于度量的原型/匹配网络、基于优化的 MAML、基于参数或表示迁移的监督预训练方法，以及利用无标签 query 的 transductive 自适应。特征统计校准可降低 episode 间分布差异，但需要目标 query 分布可用，且高维小样本估计存在方差风险。

1. Vinyals et al., *Matching Networks for One Shot Learning*, NeurIPS 2016.
2. Snell et al., *Prototypical Networks for Few-shot Learning*, NeurIPS 2017.
3. Finn et al., *Model-Agnostic Meta-Learning for Fast Adaptation of Deep Networks*, ICML 2017.
4. Ravi & Larochelle, *Optimization as a Model for Few-Shot Learning*, ICLR 2017.

## 复现

在仓库根目录先按 `experiments/fewshot/README.md` 准备环境和数据，再运行训练、评估、ONNX 导出、CPU benchmark 与本报告生成脚本。数据遵从 ImageNet 使用条款，不随 Git 仓库分发。
