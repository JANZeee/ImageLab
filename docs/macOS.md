# ImageLab 0.18.5 for Mac

[简体中文](#在-mac-上使用) · [Local models](model-manager.md) · [Training exports](data-exports.md)

## Open the workbench

1. Check **Apple menu → About This Mac**. Choose `macos-arm64` for Apple silicon or `macos-x86_64` for an Intel processor. The target is macOS 14 or newer. Automated checks run on macOS 15.
2. In [Mac portable workbench](https://github.com/JANZeee/ImageLab/actions/workflows/mac-portable.yml?query=branch%3Acodex%2Fmac-0.18.5), select a successful run and download the artifact for your chip. Sign in to GitHub for Actions downloads. The outer archive contains a ZIP and its SHA-256 file. If you received the portable ZIP directly, use it as is.
3. Verify the inner ZIP in Terminal with `shasum -a 256 -c RAZERImageLab-0.18.5-macos-arm64.zip.sha256` in its folder. For Intel, replace `arm64` with `x86_64`. Extract that ZIP with Archive Utility and keep the folder together.
4. Double-click **Start ImageLab.command**. A Terminal window starts the local server and opens your browser. Keep Terminal open. If the browser does not open, use the address printed there. Press **Control+C** in Terminal to stop it after tasks finish.

The portable ZIP includes Python 3.12, the workbench, FFmpeg, ONNX Runtime and OpenCV. No separate Python or Homebrew installation is required. This is an unsigned developer build without Apple notarization. If macOS refuses to open a download, verify the source and checksum and follow [Apple's guidance](https://support.apple.com/en-us/102445). On managed Macs, follow your organization's software policy.

## First run

- **Check the app offline.** In the extracted directory run `./Start\ ImageLab.command --check`. The check uses temporary data, tests video encoding and decoding, opens the workbench, approves a built-in sample, exports YOLO and checks the image hash. It never submits a paid generation.
- **Install weights.** Go to **API & Model Settings → Local models → Install missing models** and then **Verify all**. You can also import the [people, English OCR and depth packs](https://github.com/JANZeee/ImageLab/releases/tag/v0.18.5) with their checksums. Paste the absolute ZIP path, for example `/Users/me/Downloads/ImageLab-0.18.5-ocr.zip`. MaskFormer segmentation downloads separately from its upstream host. Weights are not inside the Mac app archive.
- **Check OCR.** A new Mac profile selects local PP-OCR. Install the OCR weights before analysis. A missing pack does not switch to cloud OCR. Existing choices remain in effect. Windows OCR and DirectML are Windows-specific.
- **Connect a provider.** Enter your own API key and run the connection test. Saved credentials use macOS Keychain. A Windows credential cannot be copied to a Mac. Image and video generation, image edits, visual discovery and cloud review can incur API charges. Video analysis remains optional. The separate Windows Vulkan image generator is unavailable on macOS.
- **Local acceleration.** CPU is the default. If the runtime lists CoreML, try `IMAGELAB_DEVICE_DEPTH=coreml ./Start\ ImageLab.command` for depth only. Check the active provider after inference. The app can retry on CPU. CoreML performance and label parity vary by model.
- **Data.** New profiles keep runs, settings and weights under `~/Library/Application Support/RAZERImageLab/`. Existing source-install directories and explicit environment overrides take precedence. Moving the application folder does not migrate data from another computer.

## Source checkout

Install [uv](https://docs.astral.sh/uv/) and run the following commands. The first launch downloads Python and locked dependencies.

```bash
git clone --branch codex/mac-0.18.5 --single-branch https://github.com/JANZeee/ImageLab.git
cd ImageLab
./Start\ ImageLab.command --check
./Start\ ImageLab.command
```

To build from a clean Git checkout, run `uv run --no-project --python 3.12 python scripts/build_macos.py --arch arm64` or substitute `x86_64`. The script verifies [standalone CPython](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) and dependency hashes, checks Mach-O architectures and preserves executable modes. Output is written to `dist/`. The CI workflow exercises the extracted package on both architectures. GitHub Actions artifacts expire after 14 days. The source checkout remains available.

## 在 Mac 上使用

1. 打开苹果菜单中的「关于本机」。M 系列芯片选 `arm64`，Intel 处理器选 `x86_64`。目标系统为 macOS 14 及以上，自动化测试在 macOS 15 运行。
2. 拿到便携 ZIP 后先核对 SHA-256，再用系统「归档实用工具」解压。若从 [GitHub Actions](https://github.com/JANZeee/ImageLab/actions/workflows/mac-portable.yml?query=branch%3Acodex%2Fmac-0.18.5) 下载，需要登录 GitHub，选择成功的运行记录，下载对应芯片的产物，再解压里面的便携 ZIP。
3. 保持整个目录完整，双击 **Start ImageLab.command**。终端会启动服务并打开浏览器，使用期间请保留终端窗口。处理完任务后按 **Control+C** 退出。便携版包含 Python、FFmpeg 和推理依赖，尚未通过 Apple 签名和公证。如遇安全提示，先核实来源与校验值，再参考 [Apple 官方说明](https://support.apple.com/zh-cn/102445)。
4. 打开「API 与模型设置 → 本地模型」，选择「安装缺失模型」，然后「全部验证」。人物、英文 OCR、深度可从 [0.18.5 发布页](https://github.com/JANZeee/ImageLab/releases/tag/v0.18.5) 获取离线模型 ZIP，分割权重单独从上游下载。新用户默认使用本地 PP-OCR，未安装时不会自动切换成收费的云端 OCR。
5. 使用云端生成或编辑前，在设置页录入自己的 API 密钥并测试连接。密钥保存在 macOS 钥匙串中，请勿复制 Windows 的凭据文件。图像或视频生成、云端识别和复核可能计费，视频分析仍由用户按需选择。
6. 新工作区保存在 `~/Library/Application Support/RAZERImageLab/`，优先保留旧工作区和显式指定的目录。默认使用 CPU。CoreML 为按模型选用的实验选项，实际速度和精度需另行验证。Windows 专用 Vulkan 生图工具、Windows OCR 和 DirectML 不在 Mac 版中运行。

若从源码启动，先安装 uv，再执行上方 [Source checkout](#source-checkout) 的四条命令。离线自检使用临时目录和内置样例，检查工作台、视频读写、审核、YOLO 导出和原图哈希。不会调用收费模型。
