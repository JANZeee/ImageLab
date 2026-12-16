# Local GPU inference · 本地视频分析加速

The 0.18.4 Windows download includes the DirectML runtime. It uses the same model files as the CPU version. Check `providers` in the exported `manifest.json` after analyzing a fresh video. When all four analysis options are enabled and PP-OCR is installed, look for `DmlExecutionProvider` on people, depth, segmentation, OCR detection and OCR reading. Some operations may still run on the CPU. Windows OCR runs separately.

For CPU mode, set `$env:IMAGELAB_DEVICE="cpu"` in PowerShell and start the executable from that window after closing the previous instance. The default Python installation uses CPU inference. For a separate GPU build, use the commands below in a clean environment. Avoid installing multiple ONNX Runtime variants in one environment.

视频生成和视频分析分别计费与计时。已有片段的本地分析不会重新调用绘图或视频模型。人物、OCR、深度、分割仍按用户勾选的项目处理。

## Windows 环境

0.18.4 Windows 便携版包含 DirectML，源码默认安装仍使用 CPU。要在 Windows x64 上从源码测试 DirectML，可在独立环境中安装推理依赖。避免把多个发行版的 ONNX Runtime 安装到同一个环境，它们共用 Python 模块名称。

```powershell
uv venv .venv-dml --python 3.14
$python = ".venv-dml/Scripts/python.exe"
uv pip install --python $python "onnxruntime-directml==1.24.4" "numpy>=1.26,<3" "opencv-python-headless>=4.11,<5" "Pillow>=10.1" "imageio-ffmpeg>=0.6,<1"
& $python -c "import onnxruntime as ort; print(ort.get_available_providers())"
& $python -m game_edit.desktop --runs-dir D:/ImageLab-DML/runs --port 8798
```

示例创建独立工作区。已有工作区如需改用新版，先备份并关闭原服务，避免同时打开同一工作区。Windows OCR 使用系统已安装的识别语言，PP-OCR 沿用工作台本地模型设置。模型权重的首次安装可能需要联网。图像和视频都共用本地推理后端。

使用独立 DirectML 环境打包时，安装项目构建依赖并在仓库根目录执行以下命令。输出目录与默认的 CPU 构建分开。

```powershell
uv pip install --python $python "pyinstaller==6.22.3"
$env:IMAGELAB_BUILD_DIRECTML = "1"
$env:IMAGELAB_BUILD_ROOT = "D:/ImageLab-DML/build-output"
& $python scripts/build_windows.py
```

## 运行与回退

| 环境变量 | 行为 |
|---|---|
| `IMAGELAB_DEVICE` | 默认 `auto`，在当前运行时可用的后端中依次选择 CUDA、DirectML、CPU。设为 `cpu` 强制禁用加速。 |
| `IMAGELAB_DEVICE_DEPTH`、`IMAGELAB_DEVICE_SEGMENTATION`、`IMAGELAB_DEVICE_PEOPLE` | 单独指定对应本地模型的后端，取值同上，也可指定 `directml` 或 `cuda`。 |
| `IMAGELAB_DEVICE_OCR_DETECT`、`IMAGELAB_DEVICE_OCR_READ` | 分别控制 PP-OCR 检测和识别。Windows 系统 OCR 单独运行。 |
| `IMAGELAB_OCR_WORKER=0` | 禁用视频内的 Windows OCR 进程复用，恢复原来的逐帧调用方式。 |

修改变量后重启应用。没有 GPU 运行库时沿用 CPU。可捕获的初始化或推理异常会触发 CPU 回退。如果显卡驱动导致进程退出，请强制使用 CPU 重启并重试原任务。DirectML 的模型初始化和执行共用一把锁，避免并发访问设备。固定分辨率仅用于当前实际输入尺寸，切换尺寸会使用对应的会话，不缩小原图。

## 怎么核对结果

导出 ZIP 的 `manifest.json` 包含 `providers`，列出本次进程中对应模型的主执行后端。个别算子仍可能回到 CPU。复用已缓存的帧时，不把后端名称视为这些帧已重新推理的凭据。做冷启动对比时，使用独立工作区、同一视频哈希、同一组分析选项，从提交计时到导出就绪。

视频 OCR 把同一行有像素支持的分数、计时和复合读数一起复核。有歧义的计时图标进入待审。人物检测优先考虑有完整上下文的候选。短时遮挡只允许在两端实例和当前帧可见区域相互支持时补充空白像素。导出时检查 `review_recommended`、`mask_source`、`anchor_index` 和 `next_anchor_index`。训练集可先排除需要复查的推断区域。相对深度不能作为米制距离使用。
