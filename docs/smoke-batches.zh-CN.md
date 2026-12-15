# 批量生成离线回归

在仓库根目录使用已安装项目依赖的 Python 运行。以下 PowerShell 命令将日志、报告和编辑配对 ZIP 留在构建目录。

```powershell
$out = "build/release-017/load"
New-Item -ItemType Directory -Force -Path $out | Out-Null
.\.venv\Scripts\python.exe -B -X utf8 -u scripts/smoke_batches.py --out $out *> "$out/run.log"
if ($LASTEXITCODE -ne 0) { throw "批次回归失败，请查看 $out/run.log" }
Get-Content "$out/report.json" -Encoding utf8
```

默认提交 100 项，前 5 项各编辑两次，共 110 个版本。用 `--count 5` 可先验证 15 个版本。每次等待目标批次状态的时限默认为 600 秒，可用 `--timeout` 调整。省略 `--out` 时仅在终端显示结果。脚本依赖断言，请保留 Python 默认运行模式。

## 验证过程

1. 在临时目录启动本地 HTTP 服务。通过预览取得单次生成的估价，以此作为首轮金额上限。用同一个请求 ID 提交两次，检查只创建一个批次。
2. 第一次绘图后应因金额限制暂停。取消金额限制并恢复，到第三次绘图时应因次数限制暂停。关闭并重新启动本地服务，验证暂停状态仍在。将次数上限调至全部版本数并恢复。
3. 每个版本产生一张不同的测试图和两条模拟回执，分别代表绘图与 OCR 视觉推理。核对批次统计与临时用量账本中的次数、Token 和金额。
4. 从 HTTP 逐份下载标注包并实际解压，核对原图摘要、OCR 文字框、HUD 读数、人物框、YOLO 类别、深度数组、语义与实例掩膜。编辑版还需与父图摘要、人物匹配结果及任务版本顺序一致。
5. 用所有版本做编辑配对预检，仅 10 个编辑版应入选。等待后台导出完成，读回每个 ZIP 分卷，验证摘要、父子关系及编辑前后图与标签的绑定。

## 如何解读结果

成功时 `report.json` 的 `state` 为 `completed`，`verified_image_exports` 和 `integrity_passed` 都等于版本总数，`pair_export.accepted` 为 10，`external_connections` 为 0。运行失败时请以当前进程退出码和日志为准，输出目录可能保留上一次成功的报告。

脚本复用 `smoke_image_pipeline.py` 的离线环境，以固定文字、矩形和可控的深度数组代替模型输出。HTTP、调度、落盘、重启、标注绑定和导出读回都实际执行。测试不会连接供应商服务，`simulated_*` 是模拟数据。结果只能验证工程链路，不能推断真实模型画质、识别准确率或实际账单。
