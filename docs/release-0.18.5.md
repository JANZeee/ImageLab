# ImageLab 0.18.5 for Windows and macOS

**Mac** · [Apple silicon](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-arm64.zip) · [Intel](https://github.com/JANZeee/ImageLab/releases/download/v0.18.5/RAZERImageLab-0.18.5-macos-x86_64.zip) · [Setup and verification](macOS.md)

On macOS 14 or later, extract the unsigned portable ZIP and open `Start ImageLab.command`. Keep Terminal open. Python, OpenCV, ONNX Runtime and FFmpeg are included. Local inference defaults to CPU. API keys are stored in macOS Keychain.

The original `v0.18.5` source tag predates Mac support. The Mac builds use [commit bb9e28b](https://github.com/JANZeee/ImageLab/tree/bb9e28b603f2ae0ab02e5d294234b6e8b01a3974). Use [main](https://github.com/JANZeee/ImageLab/tree/main) for current cross-platform source.

Open **API & Model Settings → Local models**. Check model versions, sizes, SHA-256 and the inference providers available to the app. Install a missing model or import a release ZIP without extracting it. Under **Files and custom models**, register a trusted, compatible ONNX model and switch back to the default at any time. Choose the OCR engine separately under **Automatic annotations**.

The Windows ZIP includes the DirectML runtime. Download the optional people, English OCR and relative depth packs separately. MaskFormer remains an upstream download. Review the upstream terms for your use. These downloads contain no private settings or workspaces. Verify the checksums, close the previous app and extract the unsigned Windows build into a fresh folder. Keep the old version for rollback. Install FFmpeg separately for Windows video processing.

[English quick start](quickstart.en.md) · [中文快速入门](quickstart.zh-CN.md)

## 0.18.5 更新说明

[Mac 安装教程](macOS.md#在-mac-上使用) · M 系列芯片选 arm64，Intel 处理器选 x86_64。Mac 便携版内含 FFmpeg，本地推理默认使用 CPU，API 密钥保存在系统钥匙串中。 使用源码时请下载 main 分支，原 v0.18.5 源码标签早于 Mac 适配。

打开 **API 与模型设置 → 本地模型**，可以查看模型版本、大小、校验状态和推理后端，安装缺失的模型或直接导入离线 ZIP。展开 **文件与自定义模型** 即可验证并启用兼容模型。OCR 引擎仍在 **自动标注** 中选择。

人物检测、英文 OCR、相对深度三个模型包可单独下载。分割模型从上游获取，使用前请核对授权范围。Windows 版保留 DirectML 加速和 CPU 回退。请先备份数据，将新版解压到独立目录，保留旧版用于回退。Windows 视频处理需另装 FFmpeg。

## SHA-256

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `RAZERImageLab-0.18.5-macos-arm64.zip` | 150,781,161 | `4c58c8465ae704cb43a79803348fbdbfb6339c01d985aaae6092a8d08bc6184a` |
| `RAZERImageLab-0.18.5-macos-x86_64.zip` | 148,261,507 | `55fe7f5d6d4d54d9d288dbb0b987a486c6fd20e6321f65b9f1a45384cb40b22d` |
| `RAZERImageLab-0.18.5-windows-x64.zip` | 108,002,975 | `26235e7313d220c8737708423395771f1ab1a9b286db73a8282bc0693c15228b` |
| `ImageLab-0.18.5-depth.zip` | 91,768,700 | `3e09cf5a222d2aeebd089993ad609e3510be4245b33ab260f3567213b8a58d49` |
| `ImageLab-0.18.5-ocr.zip` | 40,716,106 | `0c0654c01541bb52c70cc566ac583f2249e1e20fd3913246e6ca70f632f436a0` |
| `ImageLab-0.18.5-people.zip` | 33,345,907 | `3f41c9bbd4bdacf3e39f6187cc4caa55ce91d34576c7dcac08f9188bc650fb01` |
