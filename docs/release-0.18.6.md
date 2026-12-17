# ImageLab 0.18.6 for Windows

Download `RAZERImageLab-0.18.6-windows-x64.zip` and its SHA-256 file. Verify the checksum, extract the entire ZIP, then run `RAZERImageLab.exe`. This portable build is unsigned.

- **System check.** The Windows guide checks that the workspace is writable, estimates the space needed for missing models, lists inference providers and tests a real H.264 encode and decode. FFmpeg is included.
- **Local models.** Choose **Download and verify** to install person detection, English OCR, relative depth and segmentation. A fresh install downloads about 359 MiB. You can import a compatible offline model ZIP or install later.
- **API connection.** For cloud features, choose your provider and test the connection. The test sends a small built-in image and may incur a provider charge. A successful test saves the connection. Image generation and video generation depend on your provider and model access.
- **Summary.** Review the results and open the workbench. Reopen the guide from **API & Model Settings → Setup guide**. Existing tasks, model choices and credentials are preserved.

The standalone FFmpeg executable is in `_internal/ffmpeg`. Its licenses, build script and corresponding sources are in `licenses/ffmpeg`. The existing Mac downloads and offline model packs remain at 0.18.5.

[Windows quickstart](quickstart.en.md) · [中文教程](quickstart.zh-CN.md)

## Windows 版更新

下载 Windows x64 压缩包和 SHA-256 校验文件。核对后完整解压，双击 `RAZERImageLab.exe`。便携版未签名。

1. 首次启动会检查目录写入权限、磁盘空间和本地推理环境，并用内置 FFmpeg 实际编码、解码一段 H.264 视频。
2. 选择「下载并校验」安装人物检测、英文 OCR、相对深度和分割模型。全新安装约需下载 359 MiB，也可导入兼容的离线模型包或稍后安装。
3. 使用云端功能时，选择服务商、输入密钥并测试连接。测试只发送内置小图，成功后保存连接，服务商可能收取少量费用。生图和视频生成还需要相应的模型权限。离线试用可跳过。
4. 查看配置概览后进入工作台。已有任务、模型选择和密钥保留。可从「API 与模型设置 → 设置向导」重新打开。

FFmpeg 的许可证、构建脚本和对应源码位于压缩包的 `licenses/ffmpeg` 目录。Mac 版与离线模型包继续使用 0.18.5。
