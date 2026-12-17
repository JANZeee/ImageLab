# ImageLab for Windows · 0.18.6

Extract the entire ZIP and run `RAZERImageLab.exe`. The first-run wizard checks your environment, including the bundled FFmpeg. Download local models or import offline model ZIPs, then test and save an API connection or skip it for offline examples. Connection tests may incur charges. Finish setup to open the workbench. You can reopen the wizard in **API & Model Settings**.

解压整个 ZIP，运行 `RAZERImageLab.exe`。首次启动时，向导会检查环境和内置的 FFmpeg。按需下载本地模型或导入离线模型 ZIP，再测试并保存 API 配置，完成后进入工作台。连接测试可能计费，离线试用可跳过 API 配置。之后可从 **API 与模型设置** 重新打开向导。

The portable build tries DirectML for local analysis. If GPU inference is unavailable, it can run on the CPU. Set `IMAGELAB_DEVICE=cpu` before launch to force CPU mode.

Open **API & Model Settings → Local models** to install or verify weights, import an offline model ZIP or register a compatible ONNX model. Choose PP-OCR under **Automatic annotations** for local English OCR.

打开 **API 与模型设置 → 本地模型**，可安装或校验权重、导入离线模型包、接入兼容的 ONNX 模型。需要本地英文 OCR 时，在 **自动标注** 中选择 PP-OCR。

Open `START-HERE.html` in the extracted folder for an illustrated guide in English and Chinese. The bundled FFmpeg handles frame extraction and preview encoding.

解压后双击 `START-HERE.html` 阅读中英文图文教程。视频抽帧和预览合成会使用内置的 FFmpeg。

Extract the entire ZIP and launch **RAZERImageLab.exe**. The workbench opens in your default browser. Keep the terminal open during use and press Ctrl+C to stop it. The portable edition includes a Python runtime, the web interface and a small set of original image pairs.

To test the new version separately, run `Try-ImageLab.cmd` from the extracted folder. This opens the bundled examples and keeps settings and work history under `%LOCALAPPDATA%\RAZERImageLab\preview-0.18`. Before opening your usual workspace, back it up with your previous build. Version 0.17 upgrades the queue database. Use the prior snapshot if you need to return to 0.16.

## Choose what to annotate

When you upload or generate an image, **Auto-discover** finds objects and text in the scene. Choose **Custom prompt** to narrow the scope. For example, write “Label pedestrians, road vehicles and vending machines. Transcribe legible storefront signs. Exclude trains and HUD text.” The annotation prompt never goes to the drawing model. Both modes use a vision model and an independent review request, which may incur API charges.

Each edit inherits the rules and measures the new image again. To change the rules for every version, open **Data labels → Automatic annotations → Task labels**. **Use preset** keeps the fixed categories from **API & Model Settings**. Regular OCR and HUD readings stay separate from the requested scene text.

The image and annotations ZIP stores the prompt, text and review results in `discovery.json` for discovery tasks. `targets.json` contains measured boxes and cross-version IDs. Check each task’s class list before combining datasets. `targets_yolo/` is included only when coverage and links pass review.

Select **Boxes** to see annotations for the current version. Confirmed boxes stay visible if text review is incomplete. Dashed orange boxes still need review. Choose **Retry annotations** to check missing results without editing the image again.

## Batch studio

Import the [sample CSV](examples/image-batch.csv) and preview three tasks with six planned draws. Preview works offline. Generating images and running model checks may use paid quota. Set a draw limit or a USD cap before confirming the plan. For details, see the [batch guide in Chinese](batch-production.zh-CN.md).

## First offline run

1. Open **Asset library** and choose an example. Try adding a health bar, compare versions and inspect the saved object coordinates.
2. Under **Human review**, check the labels and decide which versions to include. The original model readings remain available for review.
3. Open **Asset library → Export training data**. Choose a purpose and run preflight. Check the eligible samples, split counts and estimated number of ZIPs. Click **Start export**.
4. Close the dialog and open **Task center** to see progress, disk capacity and worker status. Cancel or resume the export there. After verification, download each ZIP and the manifest under **Recent releases**.

Each volume holds up to 384 MiB of source assets. The first successful release pins related images to the same split within the pack. Re-run preflight after changing labels. Older ZIPs are not registered automatically.

## Working with your own images

Create a task and upload a PNG, JPEG or WebP screenshot. To use cloud generation, editing or review, configure a provider and compatible models in **API & model settings**. Connection checks and inference can use paid quota. The basic examples work without an API key. Optional reference collections and model weights must be supplied separately.

## Existing workspaces and backups

You can specify the absolute paths to your working directory and dataset with `--runs-dir` and `--dataset`. The dataset must contain `pairs.json`. Explicit paths bypass the optional saved profile at `%LOCALAPPDATA%\RAZERImageLab\workbench.json`. Keep your working files outside the application directory.

Stop the workbench before taking a backup. In PowerShell, run `.\RAZERImageLab.exe workspace --help` to see the commands. Verify the backup and restore to a new folder before switching to the restored workspace.

## 中文使用说明

解压整个 ZIP 后，双击 **RAZERImageLab.exe**。保留终端窗口，完成工作后按 Ctrl+C 退出。随包附带基础图像对，可离线测试编辑和导出。使用云端生成、编辑或审核前，请在左下角的 API 与模型设置里配置供应商。连接测试和推理可能产生费用。

打开“目标框”可查看当前版本的标注。即使文字复核未完成，已确认的目标框也会保留。橙色虚线框表示待审候选。遇到复核缺项时，可点击“重试自动标注”补查，无需重新编辑图片。

在**素材库 → 训练集导出**选择用途并运行预检。确认可用样本、分区及分卷数量后，点击**后台导出**。关闭弹窗后，可以从**任务中心**查看进度、磁盘容量和工作线程状态，也可以取消或重试导出。所有分卷校验成功后，逐卷下载 ZIP，并在**最近发布**下载清单。

每卷最多包含 384 MiB 原始素材。同一数据包首次成功发布后，同源图片沿用原分区。旧版 ZIP 不会自动登记。修改标签后请重新预检。

要使用已有工作区，请通过 `--runs-dir` 和 `--dataset` 指定绝对路径。退出工作台后再备份，在新目录验证恢复结果。详见[离线备份与恢复](workspace-backup.zh-CN.md)、[分区登记](split-registry.zh-CN.md)和[磁盘与队列健康](worker-health.zh-CN.md)。
