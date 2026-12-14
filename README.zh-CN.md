# ImageLab

[English](README.md) · 简体中文

**ImageLab 是一款本地工作台，可生成和编辑游戏截图，并将图像和短视频转成带标注的数据集。** 可以导入一张截图，也可以从提示词生成场景。编辑后对照版本，检查最终画面上的标签，再按任务导出。

![ImageLab 工作台在风暴生存画面上显示已复核的玩家框、OCR 框和感知预览](docs/images/workbench.webp)

*原创合成场景 Vesper Ash Relay。右侧标注面板显示编辑版的文字、玩家框、估计深度和分割。*

[快速开始](#快速开始) · [视频标注](#视频标注) · [Harness 如何运行](#harness-如何运行) · [可以导出什么](#可以导出什么) · [实验结果](#实验结果)

## 快速开始

安装 Python 3.11 或更新版本和 uv，打开终端，克隆仓库并启动工作台。

```powershell
git clone https://github.com/JANZeee/ImageLab.git
cd ImageLab
uv sync --locked
uv run --locked RAZERImageLab --runs-dir ./runs
```

打开终端显示的本地地址。仓库的[内置样例](datasets/pairs.json)提供 14 组原创程序绘制的前后图，支持离线查看。使用云端生成、模型辅助编辑或文字复核时，可在「API 与模型设置」中连接模型服务。

1. 点「新任务」，导入截图或输入提示词生成一张画面。
2. 修改 HUD 数值、放置对象，或用点选、框选和蒙版移除对象。通过对比滑块或差异视图检查改动。
3. 在「数据标注」里查看 OCR、HUD、玩家框和可用的感知图层，在「质量复核」里保存人工决定。
4. 下载单帧图像与标签，或按检测、OCR 等用途预检并导出训练样本。

### 模型与服务商

- Google Gemini、OpenAI 可用于绘图和读图。DeepSeek 账号有支持视觉的 Flash 模型时，可用于读图和复核。
- 选择 OpenAI Compatible 时，填写包含 API 路径的基础地址、视觉模型 ID 和可选的图像模型 ID。服务须支持 `/chat/completions` 内联图片和 JSON 输出。绘图需支持 `/images/generations`、`/images/edits` 和 Base64 PNG 返回。请用 HTTPS 或本机回环 HTTP 地址。
- 分别连接各服务后，为生成、编辑、去除、规划、审查、复查选择模型，保存后对新任务生效。所选服务会收到对应任务的画面。
- Windows 可在工作台录入密钥。也可在启动前设置 `GEMINI_API_KEY`、`OPENAI_API_KEY`、`DEEPSEEK_API_KEY`，或同时设置 `IMAGELAB_BASE_URL` 与 `IMAGELAB_API_KEY`，然后在设置页测试连接。

### 视频标注

选择**生成视频**，输入描述，可选上传参考图。生成调用 Google Gemini，可能产生 API 费用。视频保存后，工作台在本地逐帧分析，首次使用会下载模型。请保持本地服务开启。旧视频可点击**标注整段视频**。

在**原视频**和**四宫格**之间切换时会保留播放进度。**导出标注包**含两段 MP4、清单和逐帧目录。每帧包含原图、相对深度数组、语义与实例掩膜，以及记录时间、人物轨迹和文字框的 JSON。像素框不含右边界和下边界。深度没有米制单位，人物遮挡后轨迹编号可能变化。文字读取依赖 Windows OCR，待复核读数单独保存，缺少 OCR 引擎的帧会标明不可用。

### 复现实测示例

保持工作台运行。在 Windows 上打开「API 与模型设置」，输入自己的 Gemini 密钥，运行冒烟测试并保存模型选择。也可以在启动前设置环境变量 `GEMINI_API_KEY`。本例用 `gemini-nano-banana-3` 生成和编辑，用 `gemini-4-argon` 规划和复查，用 `gemini-3.1-flash-lite` 审查。可用模型取决于账号权限。

在仓库根目录另开一个终端，运行下面的命令。每次运行会新建任务并使用 Gemini 配额。首次运行还会从 Hugging Face 下载并校验 Depth Anything V2 和 MaskFormer 权重，用本地 CPU 推理。

```powershell
uv run --locked python experiments/game-coverage-20/run_demo.py
```

[示例脚本](experiments/game-coverage-20/run_demo.py)会生成场景、修改滤芯读数、等待自动标注，再读回两份导出包。终端打印的 `runs/vesper-…` 目录包含 `dataset.zip`、`readback.json`、提示词及模型 ID。脚本会核对图像哈希、标签坐标范围、感知图文件和版本关系。打开工作台里的 **Vesper Ash Relay** 任务即可对照画面检查数值和玩家覆盖。不同批次的成图和标注可能有差异。

## Harness 如何运行

- **规划和生成。** 系统从提示词判断页面类型，例如对战、商城、设置和结算。用户可以用纯文本生成，也可以提供参考图。页面类型影响需要检查哪些字段，以及深度和分割是否适用。[页面规划](game_edit/page_plan.py) · [参考图库](game_edit/reference_library.py)
- **编辑和标注。** 每次编辑保存为一个新的图像版本。后台任务读取新帧里的文字、HUD 数值和玩家。适用的画面还会生成估计深度和分割。成图按原样预览和导出，框与掩膜可以单独查看。[帧标注流程](game_edit/frame_annotations.py) · [感知流程](game_edit/perception.py)
- **复核和导出。** 模型复核保留证据和待确认项，审核者可以纠正标签或决定是否收录。训练导出会按选定用途预检样本。[人工审核](game_edit/human_review.py) · [训练导出预检](game_edit/training_export.py)

## 同一场景的两个版本

![同一画面编辑前后，FILTER 从 64% 改为 48%，WATER 保持 82%](docs/images/hud-edit.webp)

这组图用 ImageLab 0.13.0 和 Nano Banana 3 重新实测得到。生成版和编辑版均为 1344 × 756，导出后逐帧回读，校验了图像哈希、版本关系和感知图尺寸。

| 标注项 | 生成版 | 编辑版 |
| --- | --- | --- |
| 滤芯 `FILTER` OCR 读数 | `64%` | `48%` |
| 水量 `WATER` OCR 读数 | `82%` | `82%` |
| 通过复核的玩家候选 | 1 / 2 | 1 / 2 |
| 相对深度、语义及实例分割 | 已导出 | 已导出 |

两份标签包都保留了玩家复核记录。第二个候选缺少充分证据，玩家覆盖未达到 YOLO 导出门槛。

![编辑后的原图，以及同一帧的相对深度、语义分割和实例分割](docs/images/perception.webp)

深度和分割来自模型估计。清单会列出可用的图层和可用于训练的像素范围，纯菜单或 HUD 画面则按页型处理。[工作流程图](docs/harness-data-workflow.zh-CN.svg) · [详细标注说明](docs/multimodal-annotations.zh-CN.md)

## 可以导出什么

| 导出方式 | 内容 |
| --- | --- |
| **单帧图像与标注** | 最终成图、OCR 框、HUD 字段、玩家记录和复核证据。玩家覆盖满足导出条件时附带 YOLO 标签。 |
| **感知数据包** | 对应同一分辨率的相对深度、语义类别和实例 ID，以及有效像素掩膜、预览和清单。 |
| **人工审核数据集** | 将单帧或整个包里审核通过的标注导出为 YOLO、COCO 或原生 JSON。 |
| **训练导出** | 按检测、HUD OCR、深度、分割或前后编辑对预检并打包。同一张图衍生的版本留在同一数据切分。 |

[导出文件与坐标约定](docs/data-exports.md)

## 实验结果

虚构游戏实验用 Nano Banana 2.1 和 3 分别运行同样的 20 组提示词。两个模型各自生成起始画面。表中的 RGB 差异在独立定位的目标控件以外计算，像素量程为 0–255。

| 指标 | Nano Banana 2.1 | Nano Banana 3 |
| --- | ---: | ---: |
| 通过读回校验的导出帧 | 40/40 | 40/40 |
| 自动定位到目标文字 | 39/40 | 40/40 |
| 核验通过的 HUD 字段 | 120 | 170 |
| 目标区域外平均 RGB 像素差的中位数 | 3.24 | 1.12 |

实验衡量这批提示词下局部编辑的保留效果和导出一致性。画面质量及标注精度会随输入变化。[实验方法和运行命令](experiments/game-coverage-20/README.zh-CN.md) · [汇总数据](benchmarks/fictional-game-coverage.json)

## 代码结构

| 路径 | 内容 |
| --- | --- |
| [`game_edit/`](game_edit/) | 本地服务、生成与编辑、标注队列、复核和导出 |
| [`frontend/`](frontend/) | 工作台交互及中英文资源 |
| [`datasets/`](datasets/) | 原创离线样例、编辑掩膜与清单 |
| [`experiments/`](experiments/) 和 [`benchmarks/`](benchmarks/) | 复现实验脚本与评测汇总 |
| [`tests/`](tests/) | Python 后端和前端检查 |

```powershell
uv run --locked python -m unittest discover -s tests
node --test tests/frontend/*.test.cjs
uv run --locked python scripts/build_ui.py --check
```

生成记录、真实游戏录像、模型权重和凭据保存在各自原环境。缺少可选研究数据时，测试会跳过依赖该数据的用例。
