# Local model manager · 本地模型管理器

Open **API & Model Settings → Local models**. Choose **Install missing models** or expand an individual role. **Verify all** rereads installed model files. A missing optional model stays marked missing. **Available runtimes** describes what the app can use. **Current runtime** reports the provider last loaded for that role in this server process. A separate video worker reports its own providers in the exported manifest.

![Local model manager with DirectML loaded](images/manager-en.png)

## Install or change a model

1. For offline use, download a model ZIP and its `.zip.sha256` file from the same release. Compare the first field to `Get-FileHash .\ImageLab-0.18.5-ocr.zip -Algorithm SHA256`. Open **Import offline models**, paste the absolute ZIP path and optionally the hash. The app validates file sizes and pinned hashes before replacing weights. Existing external OCR and detector paths are protected.
2. To use another compatible model, expand **Files and custom models**. Enter a name and a trusted absolute local path. Registration checks the inputs, outputs and a CPU inference before activation. Files stay in place. A changed or missing file needs revalidation. Removing an inactive profile leaves your files intact.
3. Select the desired profile and apply the change. For image OCR, also choose **PP-OCR** under **Automatic annotations**. An existing OCR engine choice remains in effect. Local inference needs no API key. Cloud generation, review and semantic HUD interpretation can still incur usage.
4. Run a new job to test the choice. Existing images retain their annotations. Request analysis again for a video to apply a changed custom profile. Save the previous export first if you want to compare versions. Keep the model files in place during analysis.

For a Python checkout use `uv sync --extra ocr` and launch with `uv run --extra ocr RAZERImageLab`. The Windows and [Mac](macOS.md) portable builds include the runtime. A new Mac profile stores the registry at `~/Library/Application Support/RAZERImageLab/settings/local-models.json`. On Windows the registry lives in `%LOCALAPPDATA%\RAZERImageLab\settings\local-models.json` unless `RAZERIMAGELAB_SETTINGS_DIR` overrides it. It contains local file paths and hashes. Keep it private.

## Model packs for 0.18.5

| Pack | ZIP size | Public source |
| --- | ---: | --- |
| `ImageLab-0.18.5-people.zip` | 31.8 MiB | [OpenCV Zoo YOLOX-S](https://huggingface.co/opencv/object_detection_yolox) |
| `ImageLab-0.18.5-ocr.zip` | 38.8 MiB | [PP-OCRv6 Medium](https://huggingface.co/PaddlePaddle/PP-OCRv6_medium_det_onnx) and [PP-OCRv5 English](https://huggingface.co/PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx) |
| `ImageLab-0.18.5-depth.zip` | 87.5 MiB | [Depth Anything V2 Small ONNX](https://huggingface.co/onnx-community/depth-anything-v2-small) |

Find assets in [GitHub Releases](https://github.com/JANZeee/ImageLab/releases/tag/v0.18.5) or the corresponding repository's Downloads tab. Each ZIP contains its notice, license and source references. The OCR dictionary is extracted from the official recognizer YAML. The ONNX recognizer may differ from a previously configured local conversion. [MaskFormer](https://huggingface.co/facebook/maskformer-swin-tiny-coco) is a separate upstream download of about 163 MiB. Check the applicable terms before use, especially in commercial settings. The project does not mirror these segmentation weights.

## Local integration contract

Use the same origin the desktop app printed. Calls stay on loopback. Read `GET /api/settings/local-models` to obtain the current `revision`, `models`, `providers`, `effective` and `job`. Write JSON to the same route with the current revision and matching Origin header. Poll while `job.state` is `running`. A final state is `succeeded` or `failed`. HTTP 409 means a stale revision or another operation in progress. Refresh before deciding whether to retry.

```powershell
$origin = 'http://127.0.0.1:8795'
$url = "$origin/api/settings/local-models"
$state = Invoke-RestMethod $url
$body = @{ revision = $state.revision; action = 'register'; role = 'depth'
           name = 'Depth candidate'; path = 'D:\Models\depth.onnx' }
$state = Invoke-RestMethod $url -Method Post -Headers @{Origin=$origin} `
  -ContentType 'application/json' -Body ($body | ConvertTo-Json)
while ($state.job.state -eq 'running') {
    Start-Sleep -Seconds 1
    $state = Invoke-RestMethod $url
}
$state.job
```

| Action | Fields in addition to revision |
| --- | --- |
| `install`, `verify` | `role` or `all` |
| `import` | Absolute local ZIP `path`, optional `sha256` |
| `register` | `role`, `name`, `path`, optional `sha256` for single-file models |
| `select` | `role`, `profile` from the role's profiles or `builtin` |
| `remove` | `role`, inactive custom `profile` ID |

Register only trusted ONNX files with embedded tensors. The compatibility test does not assess accuracy, validate class semantics or sandbox untrusted graphs. Custom URLs, Python plugins and arbitrary ONNX layouts are unsupported. [Adapter checks](../game_edit/model_compat.py) describe the preconditions for adding another adapter.

| Role | Required output and input |
| --- | --- |
| `people` | YOLOX COCO, float32 NCHW 640 × 640, undecoded 1 × 8400 × 85, COCO class order |
| `ocr` | Folder with DB detector `onnx/det_medium.onnx`, 48 px dynamic-width CTC recognizer `onnx/ppocr_rec_batch_en.onnx` and UTF-8 `en_dict.txt` with one symbol per line. Blank and space are added by the decoder. |
| `depth` | Depth Anything V2, dynamic `pixel_values` to `predicted_depth`, relative inverse depth |
| `segmentation` | MaskFormer COCO, 133 classes plus null, `class_queries_logits` and `masks_queries_logits`. Requires the matching built-in COCO class configuration. |

## 中文操作说明

打开 **API 与模型设置 → 本地模型**，按需安装缺失模型，或选择 **导入离线模型包**，粘贴下载的 ZIP 在本机的完整路径。无需解压。工作台会先检查文件大小和 SHA-256。**校验全部** 会重新读取已安装的文件。已有的外部 OCR 或人物检测路径不会被覆盖。

![本地模型管理器](images/manager-zh.png)

- **更换模型**。展开对应功能的 **文件与自定义模型**，输入名称和本机绝对路径，点击 **验证并启用**。仅使用可信来源的兼容 ONNX 文件。OCR 需要填写包含上表三个文件的目录。自定义模型保留在原处，移除配置不会删除文件。
- **选择 OCR**。在 **自动标注** 中选择 PP-OCR，并保存。已有的 OCR 引擎设置会保留。四类本地推理无需 API 密钥，云端生图、复核和 HUD 语义分析仍可能计费。
- **核对结果**。可用后端表示环境支持哪些设备，当前后端显示本进程最近加载的模型使用的设备。视频任务请查看导出包中的推理记录。切换模型后，请重新运行需要更新的分析。旧图片不会自动改写。
- **离线包范围**。本次提供人物检测、英文 OCR 和相对深度三个独立包。分割权重较大，上游未明确授予该转换版本的再分发权限，需从原始来源获取并核对使用条款。
- **程序接入**。上方示例通过本机工作台接口注册模型。每次写入都需要最新的配置版本号。模型必须符合对应的输入、输出和类别顺序。验证通过表示模型可以运行，标注精度仍需用自己的数据检查。
