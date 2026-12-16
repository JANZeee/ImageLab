# ImageLab 0.18.5 for Windows

Open **API & Model Settings → Local models**. Check model versions, sizes, SHA-256 and the inference providers available to the app. Install a missing model or import a release ZIP without extracting it. Under **Files and custom models**, register a trusted, compatible ONNX model and switch back to the default at any time. Choose the OCR engine separately under **Automatic annotations**.

The Windows ZIP includes the DirectML runtime. Download the optional people, English OCR and relative depth packs separately. MaskFormer remains an upstream download. Review the upstream terms for your use. These downloads contain no private settings or workspaces. Verify the checksums, close the previous app and extract the unsigned Windows build into a fresh folder. Keep the old version for rollback. FFmpeg is required for video processing.

[English quick start](quickstart.en.md) · [中文快速入门](quickstart.zh-CN.md)

## 0.18.5 更新说明

打开 **API 与模型设置 → 本地模型**，可以查看模型版本、大小、校验状态和推理后端，安装缺失的模型或直接导入离线 ZIP。展开 **文件与自定义模型** 即可验证并启用兼容模型。OCR 引擎仍在 **自动标注** 中选择。

人物检测、英文 OCR、相对深度三个模型包可单独下载。分割模型从上游获取，使用前请核对授权范围。桌面程序保留 DirectML 加速和 CPU 回退。请先备份数据，将新版解压到独立目录，保留旧版用于回退。视频处理需要 FFmpeg。

## SHA-256

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `RAZERImageLab-0.18.5-windows-x64.zip` | 108,002,975 | `26235e7313d220c8737708423395771f1ab1a9b286db73a8282bc0693c15228b` |
| `ImageLab-0.18.5-depth.zip` | 91,768,700 | `3e09cf5a222d2aeebd089993ad609e3510be4245b33ab260f3567213b8a58d49` |
| `ImageLab-0.18.5-ocr.zip` | 40,716,106 | `0c0654c01541bb52c70cc566ac583f2249e1e20fd3913246e6ca70f632f436a0` |
| `ImageLab-0.18.5-people.zip` | 33,345,907 | `3f41c9bbd4bdacf3e39f6187cc4caa55ce91d34576c7dcac08f9188bc650fb01` |
