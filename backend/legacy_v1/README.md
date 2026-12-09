# legacy_v1 —— v1.1 知识层归档

这里的文件是 **v1.1 时代**的实现（3 故障 / 5 现象 / 双引擎：产生式 + 贝叶斯）。
v2.0 起项目主线切换到 `backend/kb_v2/`（规则库 v2.0：266 结论 / 630 现象 / 283 规则），
本目录**不再被 `main.py` 引用**，仅作历史保留与对照。

## 文件

| 文件 | 说明 |
|---|---|
| `knowledge.py` | v1.1 内嵌知识库（现象表 / 故障表 / 规则 / 先验 / CPT） |
| `rule_engine.py` | v1.1 产生式正向推理（单跳，三值语义） |
| `bayes_engine.py` | v1.1 贝叶斯精确枚举（互斥假设归一化） |
| `validate_kb.py` | v1.1 知识库自检（10 类硬错误 + 4 类警告 + 规则↔贝叶斯交叉校验） |
| `test_samples.py` | v1.1 推理层回归（9 个用例） |
| `_api_smoke.py` | v1.1 接口层冒烟（28 项断言，用模块桩顶掉 fastapi） |
| `dev_server.py` | v1.1 的零依赖 stdlib 后端（装不上 fastapi 时的兜底） |

## 为什么还留着

1. **规则库协作包**（发给规则补充同学的那个 zip）就是基于这里的代码，需要能对得上。
2. **贝叶斯引擎**将来若要重启，参照的是这份实现（但需要先解决概率标定问题，
   见 `backend/kb_v2/规则库v2.0-评审报告.md` 第 4 条）。
3. `validate_kb.py` 里那套「规则 ↔ 概率模型交叉校验」的思路，在 v2.0 里没有等价物，
   值得保留作参考。

## 仍然可以独立运行

本目录内的文件互相引用，自成闭环，**移动到任何位置都能跑**：

```bash
cd backend/legacy_v1
python validate_kb.py     # 期望：自检通过
python test_samples.py    # 期望：ALL PASSED
python dev_server.py      # 起一个 v1.1 接口的 stdlib 后端（8000）
```

> ⚠️ 注意：`dev_server.py` 提供的是 **v1.1 接口**（`/api/chat/rule` 返回
> `{"conclusions": [...]}` 平铺数组），与 v2.0 的分组结构不同。
> 不要用它去配 v2.0 的前端。
