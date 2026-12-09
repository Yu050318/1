# 台式机故障诊断专家系统

基于**产生式规则**与**概率推理**的台式机整机故障诊断系统。前端 Vue 3 + Vite，后端 FastAPI，
知识库含 **283 条规则 / 630 个现象**，采用三值逻辑（true / false / unknown）与 Noisy-OR 贝叶斯网络。

## 版本进度

| 版本 | 内容 | 状态 |
|---|---|---|
| v1 | 产生式规则 + 贝叶斯网络（双知识表示） | ✅ 已完成 |
| **v2** | **产生式推理搜索剪枝优化** | ✅ 已完成 → [`docs/版本2-推理剪枝优化.md`](docs/版本2-推理剪枝优化.md) |
| **v3** | **内存诊断 D-S 证据融合、可靠度折扣、Yager 冲突修正、混合判定与仿真实验** | **已完成** |
| 实验扩展 | mini-ImageNet 小样本分类：ResNet12 / MAML / 特征校准与 ONNX 演示 | 见 [`experiments/fewshot/README.md`](experiments/fewshot/README.md) |
| v4 | 知识库基础管理（规则增删改查页面） | 待做 |
| v5 | RAG 模块：远程 PostgreSQL + pgvector、文档上传、向量检索、LLM 自动抽规则入库 | 待做 |

## 功能

- **D-S 融合实验台**：左栏「融合」进入。对内存条异常 F59，比较标准 Dempster、仅可靠度折扣、折扣＋Yager 三种方案，显示冲突 K、Bel/Pl 与未知量。支持一致/冲突示例、手动修改、导入工作台证据。参数尚未经实机数据标定，示例明确标注为仿真。
- **混合推理**：保留严格规则结论和 Noisy-OR 置信度，并以 D-S 冲突/未知量给出复测建议。原始结论始终可追溯，不直接平均不同语义的数值。

- **问答式诊断** —— 选一个故障类别 → 思考流里一次问一项（成立 / 不成立）→ 自动重新推理 → 收敛给判断
- **双推理引擎（并发取回）**
  - 规则引擎：三值正向链式推理，要求前提**全部满足**才触发结论
  - 概率引擎：Noisy-OR 贝叶斯网络，允许规则**部分满足**，输出各可能原因的置信度
  - 两套口径不同，界面上分别展示、互不冒充；概率条可点开看推导（哪几条规则、各差哪些前提、如何合并）
- **语义式展示** —— 规则以命题逻辑原形给出：`R45: IF E1 ∧ E91 ∧ E93 ⇒ F43`
- **收敛判据** —— 把握 ≥ 70%（判断已定），或连续 3 轮无实质提升（平台期，先到这里）；也可手动「先看结论」
- **模糊搜索** —— 630 个现象支持乱序、错字、直接输编码（如 `E91`）
- **反向问询** —— 给定目标结论，返回「要确认它还需观测哪些现象」
- **三值语义** —— 「没标注」≠「观察到不成立」，界面上不产生这个歧义

## 目录结构

```
frontend/          Vue 3 + Vite + Element Plus
  src/components/  界面组件（诊断工作台 / 思考流 / 反向问询）
  src/composables/ useNextQuestion —— 「下一问问什么」的模块级单例
  src/utils/       nextStep（问题排序）/ convergence（收敛判定）/ fuzzy（模糊搜索）
  scripts/         自检脚本（纯函数回测）
backend/           FastAPI
  main.py          接口入口
  kb_v2/           知识库与推理引擎（engine_v2 规则 / bayes_v2 概率 / prune_index 剪枝索引）
  legacy_v1/       v1.0 旧版（已下线，保留以备对照）
docs/              文档与界面截图
```

## 快速启动

### 后端（默认 8000）

在项目根目录执行：

```bash
python -m pip install -r backend/requirements.txt
python run.py backend
```

也可进入 `backend/` 后运行 `python -m uvicorn main:app --reload --port 8000`。

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端（默认 5180）

```bash
cd frontend
npm install
npm run dev
```

打开 <http://localhost:5180/>。前端通过 Vite 代理访问后端 `/api`。

## 测试

小样本图像实验（需单独安装 PyTorch/ONNX 环境与 mini-ImageNet 数据）：

```bash
python -m pip install -r experiments/fewshot/requirements.txt
python experiments/fewshot/prepare_data.py
python experiments/fewshot/train.py --seeds 42
python experiments/fewshot/evaluate.py --seeds 42 --episodes 600
python experiments/fewshot/export_onnx.py
python experiments/fewshot/benchmark_onnx.py
python experiments/fewshot/generate_report.py
```

纯函数自检（无需服务）：

```bash
cd frontend
node scripts/check-next-step.mjs    # 问题排序 67 项
node scripts/check-convergence.mjs  # 收敛判定 / 概率推导 41 项
node scripts/check-fuzzy.mjs        # 模糊搜索 21 项
```

后端测试：

```bash
python -m pip install httpx  # D-S HTTP 契约测试所需；不影响正常运行
cd backend
python -m kb_v2.test_kb       # 知识库 + 引擎回归 56 项
python -m kb_v2.test_bayes    # 贝叶斯概率 46 项
python kb_v2/test_adapter.py  # 适配器 14 项
python -m kb_v2.test_prune    # 版本 2 剪枝：等价性 + 剪枝断言 40 项
python -m unittest kb_v2.test_ds -v  # D-S 代数、边界、HTTP 契约 15 项
python -m kb_v2.bench_fusion         # v3 仿真数据、消融、敏感性、剪枝实测
python kb_v2/bench_prune.py   # 版本 2 基准：规模增长 / 典型场景 / 索引成本
python kb_v2/bench_charts.py  # 版本 2 图表：4 张 PNG + bench-data.json（报告/PPT 用）
```

> 版本 2 的剪枝实现与版本 1 的全表扫描实现（`infer_naive`）**逐字段等价**，
> `test_prune.py` 拿后者当 oracle 比对 400 组随机观测 + 14 条链式规则。
> 详见 [`docs/版本2-推理剪枝优化.md`](docs/版本2-推理剪枝优化.md)。
>
> 实测数据与插图在 [`docs/charts/`](docs/charts/)：`bench-data.json` 是原始数字，
> `fig1~fig4` 是浅色版（文档/报告），`dark/` 是深色版（PPT）。
> 图、JSON、文档正文三者同源，重跑 `bench_charts.py` 一次全更新。

## 设计说明

若干处取舍都写在代码注释里，附实测数据而非推测，例如：

- `frontend/src/utils/convergence.js` —— 为什么停止判据是「把握 70%」+「平台期」，
  以及为什么**不能**用「问够 N 项就收尾」（附 25 轮实测曲线）
- `frontend/src/utils/nextStep.js` —— 问题排序的五级判据与各自实测表现
- `frontend/src/composables/useNextQuestion.js` —— 为什么候选问题必须是模块级单例

## 界面

![诊断工作台](docs/screenshots/beauty-page.png)

![思考流](docs/screenshots/stream-qa-log.png)
