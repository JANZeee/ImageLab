# 虚构游戏生成与编辑实验

[English](README.md) · 简体中文

目录包含 20 个原创游戏设定。每个设定保存一条生成截图的提示词，以及一条修改指定界面字段的提示词。流程保存前后两张图，复核字段修改，并检查导出的 OCR、玩家框和感知标注。

在仓库根目录运行以下命令，可在离线状态下生成固定提示词清单。

```powershell
uv run --locked python experiments/game-coverage-20/run_batch.py --prompts-only --output runs/fictional-plan
```

按[主页](../../README.zh-CN.md)配置模型后，使用单独的目录运行生成，并读回导出包。

```powershell
uv run --locked python experiments/game-coverage-20/run_batch.py --output runs/fictional-coverage
uv run --locked python experiments/game-coverage-20/audit_annotations.py runs/fictional-coverage/dataset.zip runs/fictional-coverage/annotation-readback.json
```

Nano Banana 2.1 和 3 两轮均通过了 20 组、40 张图的导出读回。排除独立定位的目标控件后，每个图对计算平均绝对 RGB 差，再取 20 组的中位数，两轮分别为 3.2411 和 1.1226，像素量程为 0–255。两轮分别生成初始截图，因此数值受编辑保留程度和初始画面差异影响。[历史对照汇总](../../benchmarks/fictional-game-coverage.json)

汇总记录的是导出检查。逐帧标注精度需结合原像素与标签复核。
