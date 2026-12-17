# ImageLab

[English](README.md) · 简体中文

**ImageLab 是一款本地工作台，可生成和编辑游戏截图，并将图像和短视频转成带标注的数据集。** 可以导入一张截图，也可以从提示词生成场景。编辑后对照版本，检查最终画面上的标签，再按任务导出。

## 下载 ImageLab

| 系统与芯片 | 下载便携版 | 校验文件 | 安装教程 |
| --- | --- | --- | --- |
| Windows x64 | [下载 x64 · 0.18.6](https://github.com/JANZeee/ImageLab/releases/download/v0.18.6/RAZERImageLab-0.18.6-windows-x64.zip) | [SHA-256](https://github.com/JANZeee/ImageLab/releases/download/v0.18.6/RAZERImageLab-0.18.6-windows-x64.sha256) | [Windows 图文教程](docs/quickstart.zh-CN.md) |
| Mac · Apple 芯片 | [下载 arm64 · 0.18.5](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-arm64.zip) | [SHA-256](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-arm64.zip.sha256) | [Mac 安装教程](docs/macOS.md#在-mac-上使用) |
| Intel Mac | [下载 x86_64 · 0.18.5](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-x86_64.zip) | [SHA-256](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-x86_64.zip.sha256) | [Mac 安装教程](docs/macOS.md#在-mac-上使用) |

**Mac 安装**（macOS 14 及以上）打开苹果菜单的「关于本机」，M 系列选 arm64，Intel 选 x86_64。核对校验值后解压，双击 `Start ImageLab.command`。使用期间保留终端窗口。已包含 Python 和 FFmpeg。

**Windows 安装** 解压整个 ZIP，运行 `RAZERImageLab.exe`。便携版已内置 FFmpeg。首次启动时，向导会检查环境，引导你下载本地模型或导入离线包，再测试并保存 API 配置。想先离线试用，可以跳过 API 配置，按 `START-HERE.html` 的示例导出 YOLO。之后可从 **API 与模型设置** 重新打开向导。

便携版未签名，Mac 版未经 Apple 公证。首次使用请先核对 SHA-256。[Windows 0.18.6 更新说明](docs/release-0.18.6.md) · [Windows 硬件加速](docs/local-video-acceleration.md)

**[模型管理器](docs/model-manager.md)** · 在 **API 与模型设置 → 本地模型** 安装模型，也可单独下载离线包，包含 [人物检测](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/ImageLab-0.18.5-people.zip)、[英文 OCR](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/ImageLab-0.18.5-ocr.zip) 和 [相对深度](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/ImageLab-0.18.5-depth.zip)。

![ImageLab 工作台在风暴生存画面上显示已复核的玩家框、OCR 框和感知预览](docs/images/workbench.webp)

*原创合成场景 Vesper Ash Relay。右侧标注面板显示编辑版的文字、玩家框、估计深度和分割。*

[快速开始](#快速开始) · [视频标注](#视频标注) · [Harness 如何运行](#harness-如何运行) · [原创玩法](#八种原创玩法) · [可以导出什么](#可以导出什么) · [实验结果](#实验结果)

## 快速开始

便携版请参阅 [Mac 安装教程](docs/macOS.md#在-mac-上使用) 或 [Windows 图文教程](docs/quickstart.zh-CN.md)。Mac 源码用户请使用[含本地 OCR 的启动命令](docs/macOS.md#source-checkout)。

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
- macOS 和 Windows 可在工作台录入密钥。也可在启动前设置 `GEMINI_API_KEY`、`OPENAI_API_KEY`、`DEEPSEEK_API_KEY`，或同时设置 `IMAGELAB_BASE_URL` 与 `IMAGELAB_API_KEY`，然后在设置页测试连接。

### 生成前规划人物

在游玩画面描述中写明人数，例如“四名行人”。展开**生成计划**，可调整位置、尺寸和类别，也可以手动添加 1–8 个框。选择“不预设”可关闭规划。默认通过文字传递坐标，勾选**附加人物轮廓图引导位置**会在首次生成时一同发送轮廓图，可能影响姿势。

在**自动标注**中点击**对比预设与成图**。类别相符且框的交并比达到 0.5 才算位置匹配。导出包中的 `people-layout.json` 分别保存预设框和实测框。覆盖不确定时暂停 YOLO 导出。`people_yolo/` 包括行人等已核实人物，`yolo/` 仅用于已核实的玩家。

### 在多次编辑中使用同一套标签

单张图片上传和生成默认使用**自动发现**，根据画面选择目标和文字。选**自定义标注**可填写独立的标注提示词，例如“标注行人、道路车辆和自动售货机，转录清晰的店铺招牌。排除轨道列车和 HUD 文字。”这条指令只用于标注，不传给绘图模型。两种模式都会调用视觉模型进行提议和独立复核，可能产生 API 费用。

后续编辑自动沿用规则，在新图上重新定位。进入**数据标注 → 自动标注 → 任务标注规则**，可以修改范围并重标全部版本。选**沿用预设**可使用 **API 与模型设置**中的固定类别。场景文字框可独立开关，普通 OCR 和 HUD 读数单独保留。

选**下载图片和标注**，在 `discovery.json` 中查看发现模式下的指令、场景文字和复核记录，在 `targets.json` 中查看实测框和跨版本编号。覆盖和关联通过检查后才提供 `targets_yolo/`。不同任务的类别序号可能不同，合并训练集前请核对各自的类别表。

从源码运行时，请在上方两条 uv 命令中加入 `--extra ocr`。从 **本地模型** 安装 PP-OCR 或设置 `RAZERIMAGELAB_OCR_MODELS` 指向兼容目录，再在 **自动标注** 中选用 PP-OCR。HUD 语义分析和复核仍可能调用云端模型。[配置和兼容性](docs/model-manager.md)

### 验收清单和实机参考

默认使用纯文本。选择 **使用参考图 → 自动匹配实机参考**，可预览图片和来源。系统按游戏与页面优先匹配图库和已启用的游戏记忆，再检查缓存与受支持的公开来源。官方商店图只提供色彩与渲染参考，避免照搬构图与数字。页面不匹配时按文字生成。访问商店只发送固定的公开资源请求，不发送用户提示词。

展开生成计划查看验收清单。审查模型逐条给出画面证据，程序再检查可核对的数量、读数、字段与位置。成图的 **数据标注 → 自动标注** 显示结果。导出包中 `manifest.json` 的 `acceptance` 保存详细判定。可以在编辑指令开头写 `限定区域 [左,上,右,下]` 指定原图像素范围。单独修改同位数的车速等读数时，若旧图 HUD 和 OCR 唯一确认同一位置，系统会自动保护框外区域。

命令行可选 `python -m game_edit edit input.png --intent "把车速从 143 改成 128" --compare-two`，最多两次绘图、两次审查。工作台默认不开启双候选实验。需要回到旧流程时，在 PowerShell 里运行 `$env:IMAGELAB_HARNESS="legacy"` 后重新启动服务。清除该环境变量再重启即可恢复增强流程，旧任务无需迁移。

### 用量与费用

打开 **API 与模型设置 → API Usage and Price**，查看已记录的调用、Token 数和预估费用。模型未返回用量或缺少定价时，合计可能不完整，实际费用以服务商账单为准。

### 任务中心

在左侧打开**任务中心**，按图片版本或视频查看后台处理进度、排队原因和已处理帧数。可取消单个步骤或本版本的全部待办。运行中的推理会在检查点停止。重试只处理所选步骤，并复用同一输入下仍有效的结果。图片重试可能产生模型费用。已提交的视频生成只支持恢复查询，不会再次下单。

上传、生成或编辑图片后，可以点**转到任务中心**，让工作台在后台继续处理。成图保存后审查中断，可以从该图继续。绘图结果未知时，请先核对服务商记录，再决定是否重新提交。

各步骤结束后，系统会自动检查新版本。点**检查数据**或检查结论，查看原图、目标框、OCR、HUD、深度、分割和前后图配对。完整性通过仍需核实标签准确性。训练导出会按用途预检，打包后再读回校验。

**自动**模式根据本机负载安排并发，**低占用**模式一次只接纳一个受调度的处理步骤。展开**调度设置**可以分别暂停和恢复图片处理队列，设置对当前工作区的全部数据包生效。[后台任务与数据库维护](docs/backend-operations.zh-CN.md)

[查看桌面工作台离线测试截图](docs/images/task-center.zh-CN.png)

### 批量生产

左侧打开**批量生产**。输入一段描述，选择已有图片，或导入 [CSV 示例](docs/examples/image-batch.csv)、XLSX 或 JSON。每批最多 100 项，每项可连续编辑两次。第二次编辑使用第一次的结果。

先在本机预览提示词、模型和预估费用，确认后才开始。绘图次数和美元预算会限制后续步骤，进行中的请求仍可能产生费用。可以重启后继续、逐个版本复核并按训练用途导出。选择只导出审核通过的编辑对时，前后图都需要通过审核。

升级前请先备份工作区。升级后的队列需要使用 0.17 或更高版本。[查看操作说明](docs/batch-production.zh-CN.md) · [离线回归](docs/smoke-batches.zh-CN.md)

### 发布训练集

在**素材库 → 训练集导出**选择用途，预检可收录的样本数、分区和预计分卷数。点击**后台导出**后可以关闭弹窗，在任务中心取消或重试。**最近发布**中可以下载清单和 ZIP，每卷最多 384 MiB 原始素材。

同一数据包首次发布成功后，同源样本沿用原分区。旧版 ZIP 不会自动登记。换电脑前请备份工作区和数据包。详见[分区登记](docs/split-registry.zh-CN.md)、[备份与恢复](docs/workspace-backup.zh-CN.md)和[磁盘与队列健康](docs/worker-health.zh-CN.md)。

### 视频标注

选择**生成视频**，输入描述，可选上传参考图。视频生成使用 Google Gemini，可能产生 API 费用。成片后可以直接播放或下载，默认不做逐帧分析。

需要数据时，勾选**人物框与轨迹、OCR 文字框、相对深度图、语义与实例分割**中的一项或多项，点击**开始分析**。模型在本机逐帧运行，首次使用可能下载权重。工作台重启后会接续已选的分析任务，复用已完成的帧。同一视频可切回已完成的组合。新组合可能重算重叠的项目。

**导出标注包**含原视频和预览 MP4、清单、逐帧 RGB 与 JSON，以及本次选中的数据。深度为相对值（float32 NPY），分割以 PNG 保存，实例编号按帧分配。人物遮挡后轨迹编号可能变化。框坐标不含右边界和下边界。提取单帧会新建图片任务，其自动标注可能产生 API 费用。

macOS 使用本地 PP-OCR 读取视频文字。Windows 版本使用系统 OCR 逐帧读取文字。配置本地 PP-OCR 后，系统还会定期全图检测，其余帧在跟踪到的区域重新读数。复核时会将当前字形与附近帧对照。正式读数保存在 `ocr`，待核对的候选保存在 `ocr_review`。补读结果的 `temporal` 字段记录了参考帧编号。

**同时选择人物和分割**可补回漏检的人物掩码。系统根据人物运动和当前帧像素判断哪些空白区域可以补齐，勾选深度时还会核对远近。补回的实例带有 `mask_source: "temporal"` 标记和参考帧编号 `anchor_index`，训练时可以按来源筛选。已导出的视频保留原结果。

[图像与视频冒烟测试](experiments/game-coverage-20/media-study.md)

### 复现实测示例

保持工作台运行。在 macOS 或 Windows 上打开「API 与模型设置」，输入自己的 Gemini 密钥，运行冒烟测试并保存模型选择。也可以在启动前设置环境变量 `GEMINI_API_KEY`。本例用 `gemini-nano-banana-3` 生成和编辑，用 `gemini-4-argon` 规划和复查，用 `gemini-3.1-flash-lite` 审查。可用模型取决于账号权限。

在仓库根目录另开一个终端，运行下面的命令。每次运行会新建任务并使用 Gemini 配额。首次运行还会从 Hugging Face 下载并校验 Depth Anything V2 和 MaskFormer 权重，用本地 CPU 推理。

```powershell
uv run --locked python experiments/game-coverage-20/run_demo.py
```

[示例脚本](experiments/game-coverage-20/run_demo.py)会生成场景、修改滤芯读数、等待自动标注，再读回两份导出包。终端打印的 `runs/vesper-…` 目录包含 `dataset.zip`、`readback.json`、提示词及模型 ID。脚本会核对图像哈希、标签坐标范围、感知图文件和版本关系。打开工作台里的 **Vesper Ash Relay** 任务即可对照画面检查数值和玩家覆盖。不同批次的成图和标注可能有差异。

## Harness 如何运行

上传或生成一张图片后，工作台默认**自动发现**画面中的目标和文字。也可以选择**自定义标注**或**沿用预设**。标注提示词不会传给绘图模型。每次编辑都沿用这套规则，在新画面上重新识别并测量坐标。

![ImageLab 工作流程。图像任务按规则逐版标注和复核，视频按需分析，批量任务复用图像流程，训练数据按用途预检。](docs/images/imagelab-architecture.zh-CN.png)

[查看高清原图](docs/images/imagelab-architecture.zh-CN.png) · [图像标注流程（SVG）](docs/harness-data-workflow.zh-CN.svg) · [制图源码](scripts/render_harness_workflow.py)

- **图像。** [页面规划](game_edit/page_plan.py)影响参考图选择，以及深度和分割是否适用。[自动发现](game_edit/annotation_discovery.py)先提出候选，再单独复核。指定识别的场景文字与[普通 OCR 和 HUD 读数](game_edit/frame_annotations.py)分别记录。
- **视频与批量任务。** 原片可直接预览。勾选图层并点击「开始分析」后才会[逐帧处理](game_edit/video_frames.py)。[批量生产](game_edit/batch_jobs.py)复用图像流程，每批最多 100 项，每项最多连续编辑两次。
- **审核与导出。** 标签有误可在原图上修正，修改画面则保存新版本。[人工审核](game_edit/human_review.py)可选。[训练预检](game_edit/training_export.py)按用途分别判断，例如分割缺失时，符合要求的 HUD 读数仍可单独收录。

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

深度和分割来自模型估计。清单会列出可用的图层和可用于训练的像素范围，纯菜单或 HUD 画面则按页型处理。[详细标注说明](docs/multimodal-annotations.zh-CN.md)

## 八种原创玩法

把墙上的阴影揭下来搭桥，或把一个山谷的雨拆下来缝到另一个山谷。ImageLab 用 Nano Banana 3 为每种玩法生成一张图，每张只用一条文字提示，不使用参考图。

[![Impossible Controls 英文合并图，展示八种玩法的画面和操作方式](docs/images/impossible-controls.jpg)](docs/images/impossible-controls-full.jpg)

[高清合并图](docs/images/impossible-controls-full.jpg) · [14 条英文提示词](experiments/game-coverage-20/original-studies/prompts.md) · [两轮实测结果与复跑方法](experiments/game-coverage-20/original-studies/README.zh-CN.md)

八张成图中七张通过画面审查。两张的语义分割只返回背景，工作台拦截了它们的标注导出。另一次[六类游戏画面对照](docs/images/six-scenes-annotations.jpg)抽查了 36 个数字及其位置，OCR 命中 33 个，已复核的 HUD 标签命中 29 个。对照图中的赛车和 MOBA 感知图来自同图复算。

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
uv run --locked python scripts/smoke_image_pipeline.py --out runs/p0-http
uv run --script scripts/smoke_discovery_ui.py --browser msedge
uv run --locked python scripts/smoke_batches.py --out build/check-batches
uv run --script scripts/smoke_batch_ui.py --browser msedge --out build/check-batch-ui
uv run --script scripts/smoke_training_jobs.py --browser msedge --out build/release-check
uv run --locked python scripts/smoke_dataset_releases.py
```

生成记录、真实游戏录像、模型权重和凭据保存在各自原环境。缺少可选研究数据时，测试会跳过依赖该数据的用例。
