# ImageLab 0.18.4 for Windows

This release adds local GPU acceleration and improves the labels attached to each video frame.

- On compatible Windows hardware, the portable app uses DirectML for local person detection, PP-OCR, relative depth and segmentation. Windows OCR still runs on the CPU. Open the exported manifest to check the primary execution providers.
- Video OCR keeps visible separators, removes duplicate fragments and checks the current pixels before filling a missing fraction between matching reads.
- Person boxes use full-frame and cropped views to reduce clipping. Short gaps in instance masks can be recovered with evidence from the current frame and both sides of the gap. Inspect entries flagged `review_recommended`.

Back up your workspace, close the previous app and extract the ZIP to a fresh folder. Keep the previous folder for rollback. To force CPU operation, set `IMAGELAB_DEVICE=cpu` before launch. Video analysis requires a local FFmpeg executable and the relevant model files. The unsigned portable build contains no private workspace or API keys.

[English quick start](quickstart.en.md) · [中文快速入门](quickstart.zh-CN.md)

## 0.18.4 更新说明

便携版支持 DirectML 本地加速，可加速人物检测、PP-OCR、相对深度和分割。Windows 系统 OCR 仍使用 CPU。打开导出包的 `manifest.json` 可查看本次启动进程使用的模型后端。

视频标注保留计时和分数中的分隔符，减少重复读数和切片边缘的人物框截断。短暂遮挡时，程序结合前后帧以及当前画面补回部分实例掩膜。请复核标有 `review_recommended` 的区域。

升级前请备份工作区，关闭旧版，将压缩包解压到新目录并保留原程序。需要切换到 CPU 时，启动前设置 `IMAGELAB_DEVICE=cpu`。视频分析需要本地 FFmpeg 和相应的模型文件。

## SHA-256

`RAZERImageLab-0.18.4-windows-x64.zip` · 107,962,821 bytes

`4fc52b9a60cc5e1a945cf09a238e1a33df11eccad903f0e1d701a237cfced464`
