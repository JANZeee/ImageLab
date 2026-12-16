# ImageLab 0.18.3 for Windows x64

## Video analysis

- **Text.** With local PP-OCR configured, ImageLab periodically scans the whole frame and reads tracked text regions in between. It checks current glyphs against nearby observations, sends uncertain fragments to review and refreshes detection after a cut.
- **People.** Select both people and segmentation to recover missing person masks. Recovery uses the current frame, motion and optional depth, and fills only unlabeled pixels. Recovered instances include `mask_source`, `anchor_index` and support scores.
- **Export.** Accepted text and review candidates remain separate. The manifest records full scans, local reads and temporal checks. Previously completed exports remain available.

Keep your workspace backup. The Windows ZIP contains the app and illustrated guide. Supply FFmpeg separately for video analysis. Optional model weights and credentials stay outside the package. See the [Windows guide](quickstart.en.md).

## 中文说明

- **视频文字识别**。配置本地 PP-OCR 后，程序定期全图扫描，在其他帧重新读取跟踪到的文字区域。复核会对比当前字形和邻近帧，存疑的残词进入待复核列表。切换镜头时会重新检测。
- **人物分割**。同时勾选人物和分割后，程序结合运动、当前帧像素和可选的深度图补回漏检，只填充空白区域。补回的实例会记录来源、参考帧及支持分数。
- **数据导出**。正式文字与待核对候选分开保存，清单新增全图扫描、局部重读和时序核验统计。已完成的导出保持原样。

请保留工作区备份。Windows 压缩包包含应用和离线图文教程，视频分析需另行配置 FFmpeg。压缩包不含私有模型权重或凭据。参阅[中文图文教程](quickstart.zh-CN.md)。

## SHA-256

`RAZERImageLab-0.18.3-windows-x64.zip` · 99,424,528 bytes

`76b3f18fc0e0396b744cc4a5d7d7ecd862860205f849fbe37282e4d7c8430e4c`
