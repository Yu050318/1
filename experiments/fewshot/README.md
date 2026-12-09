# mini-ImageNet 小样本实验

此目录与台式机故障诊断逻辑隔离。数据和权重保存在 Git 忽略目录中：`datasets/mini-imagenet/`、`artifacts/`、`results/`。

## 环境与数据

```powershell
python -m pip install -r experiments/fewshot/requirements.txt
python experiments/fewshot/prepare_data.py
```

数据获取脚本下载 [Kaggle 的 mini-ImageNet few-shot cache](https://www.kaggle.com/datasets/whitemoon/miniimagenet)，其中包含标准 64/16/20 class split、84×84 RGB 图像和 class 索引。镜像图片源自 ImageNet；请遵守 ImageNet 的使用条款，数据不会加入 Git。也可下载三个 `mini-imagenet-cache-{train,val,test}.pkl` 后运行 `prepare_data.py --archive-dir <目录>`。

## 训练与评估

```powershell
python experiments/fewshot/train.py --seeds 42 --epochs 80 --maml-episodes 10000
python experiments/fewshot/evaluate.py --seeds 42 --episodes 600
python experiments/fewshot/export_onnx.py --method calibrated --seed 42
python experiments/fewshot/benchmark_onnx.py
python experiments/fewshot/generate_report.py
```

默认测试 episode 为 5-way 1-shot / 5-shot，每类 15 张 query。训练种子可以重复运行，例如 `--seeds 42 123 2026`；评估会输出每个 episode 的均值和 95% 置信区间。评估时 query 标签仅用于计算指标；校准使用 query 图片特征，不读取 query 标签。

消融行分别评估无校准、均值、方差、均值+方差、单独原型更新、特征校准+自适应原型。校准模型含交叉熵和翻转视图均值/方差对齐正则；MAML 使用二阶梯度内循环，元学习 5-way 分类头与编码器初始化。训练加载 64 类 cache pickle，并在内存中缓存解码后的 84×84 张量；这需要约 4 GiB 主存。若内存不足，移除 `train.py` 中 `cache_images=True` 以节省内存；显存不足时降低 `--batch-size` 并在报告中注明。

ONNX 端侧演示只导出 ResNet12 特征编码器；分类原型和无标签 query 校准由 FastAPI 通过 NumPy 计算。运行应用后打开左侧「小样本」，上传每个类 1 或 5 张支持图及最多 30 张 query 图。MAML 保留为离线对比方法，不提供 ONNX 演示。RTX 4060/Windows 可用：`python -m pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cu126`；若使用 CPU，PyTorch 用普通 PyPI wheel。

## 核心定义

特征校准将 query 特征逐维映射到 support 的均值和标准差；高于 0.9 置信阈值的 query 以 0.25 更新权重并更新原型。此流程使用整个 query 集，属于 transductive 设置。ONNX benchmark 固定 CPUExecutionProvider、单线程，报告 batch=1 的中位数/P95 延迟及进程 RSS。
