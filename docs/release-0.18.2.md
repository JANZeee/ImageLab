# ImageLab 0.18.2 · Windows x64

- **Segmentation.** When two high-confidence masks for a whole object and one of its parts suppress each other, ImageLab can recover the missing instance without moving accepted masks. Adjacent objects and ambiguous candidates remain separate.
- **Video OCR.** If local English PP-OCR weights are configured, Windows OCR can use a second reading of the same frame. Conflicting numbers go to review. Nearby frames can support a reading but cannot supply missing text. Only selecting OCR enables this step. Local inference can take longer.
- **HUD review.** Choose adaptive, limited or full numeric review in annotation settings. Deferred and disputed values stay out of verified training labels. Reuse is checked against the image and field evidence.
- **Editing.** Preview contact shadows under wide objects before removal. The confirmed mask still defines which pixels may change. Detailed offline scenes now use a separate negative prompt.
- **Workbench.** Picking an image or video source while a new draft is being created now opens that source once. The desktop smoke test also verifies recovery after an interrupted response.

Keep your prior workspace backup. Existing exports stay intact. Use a fresh analysis to evaluate a new model or processing recipe. Optional model files and credentials are not bundled. Video analysis requires FFmpeg. See the [Windows guide](quickstart.en.md).

## 中文说明

- **分割**。当高置信度的整体和局部掩膜互相挤占、导致两者都被过滤时，按类别和覆盖关系恢复缺失实例，保留已通过的像素和实例编号。
- **视频 OCR**。配置本地英文 PP-OCR 后，可与 Windows OCR 共同核对当前帧。数字冲突转待复核，相邻帧只提供证据，不补写当前帧看不到的数字。仅在勾选 OCR 时运行，可能增加本机计算时间。
- **HUD 复核**。标注设置支持自适应、限制复核和完整复核。暂缓或有争议的数字不进入已验证的训练标签。
- **编辑与生成**。点选删除可预览宽物体下方的接地阴影，最终以用户确认的掩膜为准。离线生成详细场景时增加独立的负向提示。
- **工作台**。修复新建任务时快速点击图源无响应的问题，桌面测试新增异步结果恢复验证。

请保留升级前的备份。已有导出保持原样，新流程可用新分析任务验证。安装包不含私有权重和密钥。视频分析需要 FFmpeg。参阅[中文图文教程](quickstart.zh-CN.md)。

## SHA-256

`RAZERImageLab-0.18.2-windows-x64.zip` · 99,405,523 bytes

`9310330976b11957aa8901fb9570bc771517aefda46acbc21a61ee4e262d8913`
