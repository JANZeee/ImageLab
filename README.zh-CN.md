# ImageLab（RAZERImageLab）

[English](README.md) · 简体中文

ImageLab 是用于编辑游戏截图和准备训练数据的本地工作台。可以导入截图或打开程序绘制的示例，修改 HUD 数值、增删对象，并排检查编辑前后的版本。复核后的 OCR、HUD 数值、玩家框，以及模型生成的深度与分割标注，可按任务导出为 YOLO、COCO、原生 JSON 或感知数据包。

## 快速开始

安装 Python 3.11 或更新版本以及 uv，在仓库根目录运行下列命令。

```powershell
uv sync --locked
uv run --locked RAZERImageLab --runs-dir ./runs
```

打开终端显示的本地地址。仓库提供 14 组原创程序绘制的编辑前后样例，可用于离线复核。云端模型功能需要在「API 与模型设置」中配置本地凭据。

## 代码结构

`game_edit/` 包含本地服务、编辑、标注、评估和导出流程。`frontend/` 提供工作台界面和语言资源。`datasets/` 包含程序绘制样例与图像、掩膜清单。`benchmarks/` 存放保留原评测口径的历史汇总。

生成记录、真实游戏录像、研究数据、模型权重和凭据保存在各自原环境。涉及额外数据集或实验产物的测试需要相应源文件。

在仓库根目录运行以下命令，检查 Python 后端、前端逻辑及前端构建。缺少可选研究数据时，Python 测试会报告跳过依赖该数据的用例。

```powershell
uv run --locked python -m unittest discover -s tests
node --test tests/frontend/*.test.cjs
uv run --locked python scripts/build_ui.py --check
```

[工作流程图](docs/harness-data-workflow.zh-CN.svg) · [标注格式](docs/multimodal-annotations.zh-CN.md)

[20 组虚构游戏实验、提示词与导出核验](experiments/game-coverage-20/README.zh-CN.md)
