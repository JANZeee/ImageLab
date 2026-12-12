# ImageLab（RAZERImageLab）

[English](README.md) · 简体中文

ImageLab 是用于编辑游戏截图和准备训练数据的本地工作台。可以导入截图或打开程序绘制的示例，修改 HUD 数值、增删对象，并排检查编辑前后的版本。复核后的 OCR、HUD 数值、玩家框，以及模型生成的深度与分割标注，可按任务导出为 YOLO、COCO、原生 JSON 或感知数据包。

## 从画面编辑到训练数据

| 编辑前 | 编辑后 |
| --- | --- |
| ![程序绘制的赛道原图](datasets/scenes/apex.png) | ![在同一赛道添加橙色车辆后的参考图](datasets/game-apex-01/after.png) |

这是一个随仓库提供的程序绘制样例。在赛道上添加一辆车后，可以对照编辑指令、车辆参考框和允许修改的区域。[样例清单](datasets/pairs.json) · [允许编辑区域掩膜](datasets/game-apex-01/allowed.png)

```mermaid
flowchart LR
    A["导入截图或生成场景"] --> B["编辑 HUD 字段或画面对象"]
    B --> C["对照原图、编辑图与标注"]
    C --> D["选择用于训练或评测的产物"]
    D --> E["导出 YOLO、COCO、JSON 或感知数据包"]
```

| 环节 | 工作台记录 |
| --- | --- |
| 版本化编辑 | 原图、编辑后图像、编辑指令及任务审核结果 |
| 标注复核 | OCR 转写、HUD 字段、玩家框，以及可用的相对深度和分割预测 |
| 训练导出 | 按目标格式组织图像、标签和关联元数据 |

[详细工作流程图](docs/harness-data-workflow.zh-CN.svg) · [标注格式](docs/multimodal-annotations.zh-CN.md)

## 20 组虚构游戏实验

两轮使用相同的冻结提示词，均通过 **20 对、40 帧**的导出核验。下表的背景差异为排除独立定位的目标控件后，对每对图像计算平均绝对 RGB 差，再取 20 对的中位数，像素量程为 0–255。

| 指标 | Nano Banana 2.1 | Nano Banana 3 |
| --- | ---: | ---: |
| 通过读回的导出帧数 | 40 | 40 |
| 自动定位到目标 | 39/40 | 40/40 |
| 核验通过的 HUD 字段数 | 120 | 170 |
| 控件以外的 RGB 差异中位数 | 3.2411 | 1.1226 |

两个模型分别生成各自的原图，像素差同时受编辑保留程度和初始图像差异影响。导出读回用于检查文件与标签的一致性。[实验方法和命令](experiments/game-coverage-20/README.zh-CN.md) · [汇总数据](benchmarks/fictional-game-coverage.json)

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
