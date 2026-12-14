# 跨版本目标标注与本地 OCR

## 先确定要收集的样本

如果目标是训练街景行人检测器，选择「仅行人」。如果要收集可见的人体，包括无法区分是玩家还是 NPC 的人物，选择「所有人物」。如果只想学习载具，只选「仅车辆」。选「不检测目标」会跳过自动标注的人物和车辆分支，仍保留文字与 HUD 流程。选择车辆会额外运行车辆定位和独立复核，有可能产生 API 费用。

1. 在「API 与模型设置 → 自动标注」设置新任务的默认值。上传或生成的首帧进入标注队列时，工作台保存这份规则。
2. 进入「数据标注 → 自动标注 → 任务标注规则」，可以对已有任务更改规则并重标全部版本。会同时更新该任务下的分支。系统按图片和算法版本复用已有结果，缺少的结果可能触发付费调用。打开历史任务本身不会强制重跑。
3. 点击「目标框」查看已核实的目标。橙色表示人物，青色表示车辆，红色提示关联存在歧义。短编号对应 `track_id` 末尾 5 位。编辑候选框另有开关。已有人工参考框与预设框对比仍单独保留。
4. 在自动标注卡片点击「下载图片和标注」。使用 `targets.json` 下的 `objects` 获取当前任务的实测实例。`players.json` 和 `vehicles.json` 是复核记录，可能含被排除的候选，不能直接当训练标签。`ocr.json` 中的 `words` 是原始转录，`verified_hud_numbers` 另有字段归属复核。字段有冲突时不要用转录直接覆盖语义。

| 选择 | 目标类别及固定顺序 | 边界 |
|---|---|---|
| 所有人物 | person | 含玩家、行人和可确认是人但角色不明的对象 |
| 仅玩家 | player | 游戏场景中的操作角色或对局角色。单帧无法判断真人还是机器人 |
| 仅行人 | pedestrian | 能确认身份的场景行人 |
| 仅车辆 | vehicle | 道路车辆，包括停放的汽车及摩托车，排除地图图标、海报、反射、列车和自行车 |
| 人物和车辆 | person, vehicle | 人物角色另存于 `observed_role` |

「目标类别」不控制人工标注、视频管线或感知模型的全部类别。训练预检会检查对应字段和当前审核结果。这一版扩展的是图片自动标注下载包。训练时不要混用不同类别顺序的 YOLO 文件。

## 工作流与依据

- `game_edit/annotation_policy.py` 用根图 ID 和图像摘要保存规则。`game_edit/frame_annotations.py` 调度并缓存各分支。任务修改时的修订号可防止旧窗口误覆盖。标注与当前版本冲突时停止导出。
- `game_edit/annotation_targets.py` 根据画面证据筛选角色，统一为所选类别。编辑指令中的新增或删除目标只用于编辑。预设坐标用于提示和复核。模型会重新观察最终图像。只有已验证图像变化仅限 HUD 字形的本地编辑可以直接复用人物观察结果。
- `game_edit/target_tracking.py` 对直接父帧与新帧做一对一匹配。先核对图像来源，兼容无损重编码。按画幅换算坐标后，类别相同且 IoU 至少 0.5 才可承接编号。两个候选的重合度相差不超过 0.1 时保留歧义。没有把父帧坐标强行复制到新图。`matched` 代表几何关联，不能证明一定是同一人。大幅移动可能重新编号，同一位置替换成相似对象也可能误关联。
- `not_seen` 只表示上版有而本版没可靠匹配，不能推断是已删除。复核发现疑似漏检、同位置角色变化、同框重复或身份冲突时，保留 JSON 和 `review_reasons`，暂缓训练用 YOLO。通过时 `targets_yolo/classes.txt` 定义类别顺序，`targets_yolo/labels/image.txt` 使用归一化中心点和宽高，图像是同一包中的 `image.png`。JSON 使用原图像素坐标，框右边界与下边界不含在内。
- 工作流参考了 [CVAT 的对象轨迹](https://docs.cvat.ai/docs/annotation/manual-annotation/modes/track-mode-basics/) 和 [ByteTrack 的检测关联思路](https://arxiv.org/abs/2110.06864)。编辑版本可以跳跃或分叉，本实现没有使用视频运动预测或直接部署 ByteTrack。

## 本地识别

权重需另行提供。参考 [PP-OCR](https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5.html) 和 [RapidOCR](https://github.com/RapidAI/RapidOCR) 的部署方式，`game_edit/local_ppocr.py` 直接通过 ONNX Runtime 在 CPU 上完成检测、裁剪和识别。使用配套的英文识别字典，文件路径如下。

```text
models/
  en_dict.txt
  onnx/det_medium.onnx
  onnx/ppocr_rec_batch_en.onnx
```

从源码启动，以下路径请换成实际的兼容模型目录。

```powershell
$env:RAZERIMAGELAB_OCR_MODELS = "D:\path\to\models"
uv sync --locked --extra ocr
uv run --locked --extra ocr RAZERImageLab --runs-dir ./runs
```

也可以将绝对路径写入本机设置目录下的 `local-ocr-models.txt`。Windows 默认目录为 `%LOCALAPPDATA%\RAZERImageLab\settings`。环境变量优先。新安装没有配置外部模型时延续云端默认。Windows 还可以手动选 [Windows OCR](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrengine)。若当前任务已经指定本地引擎，失败将标明状态，普通转录不会偷偷切换到付费 API。HUD 归属、独立数字校对和目标复核仍可能发送画面给所选云端模型。选择本地 OCR 不等同于完整离线运行。

整图与重叠切片结合，再局部放大小数字。已知为 CS2 的任务还会检测顶部成对的图标与数字，两个数字都确认后才替换原框。优先使用生成计划中的游戏名称，也使用初始提示或源图标题。上传截图时若无游戏信息，可在新建任务时命名为「CS2 对局」。无法确定游戏时保留通用识别。中文菜单以及地图上的单字母建议选云端 VLM，当前 PP-OCR 是英文版。
