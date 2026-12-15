# 原创游戏画面实测

[English](README.md) · 简体中文

如果游戏没有常见的 HUD，工作台还能识别哪些信息？2026 年 12 月 15 日，我们用 ImageLab 0.15.0 做了两轮纯文本测试。Nano Banana 3 每条提示词生成一张图，关闭参考图、游戏记忆和额外 HUD 绘制。14 张原图均为 1344 × 756。

[阅读 14 条英文提示词](prompts.md) · [提示词 JSON](prompts.json) · [实测记录](../../../benchmarks/original-studies.json) · [36 个数字检查点](../../../benchmarks/original-spot-checks.csv)

## 八种原创操作方式

《Sunfold》让玩家揭下墙上的阴影，用它搭桥。《Weather Hem》把雨水织成毛线，让玩家把雨从积水的山谷拆下来，缝到干旱的土地上。每个概念用一帧展示操作、反馈和控件。

[![八种原创玩法的英文合并图，点击查看高清版](../../../docs/images/impossible-controls.jpg)](../../../docs/images/impossible-controls-full.jpg)

| 游戏 | 画面审查 | 标注完整性 | 导出读回 |
| --- | --- | --- | --- |
| Sunfold | 通过 | 待复核 | 通过 |
| Hush Glass | 未通过 | 通过 | 通过 |
| Weather Hem | 通过 | 待复核 | 通过 |
| Breathshare | 通过 | 待复核 | 通过 |
| The White Between | 通过 | 未通过 | 已拦截 |
| Ringwinter | 通过 | 待复核 | 通过 |
| Moiré Brood | 通过 | 未通过 | 已拦截 |
| Undertide | 通过 | 待复核 | 通过 |

《Hush Glass》要求五只碗，最左边只剩碎片，自动审查对数量有疑问。《The White Between》和《Moiré Brood》的语义分割只返回背景，工作台拦截了这两包。其余六包能读回，其中一包通过全部标注检查。静帧可用来观察画面和标签，无法验证玩法是否可运行或全球独有。

## 六类常见游戏界面

[六款成图](../../../docs/images/six-scenes.jpg) · [原图、标注框、深度与分割对照](../../../docs/images/six-scenes-annotations.jpg)

| 游戏 | OCR 命中 | 已复核 HUD 命中 | 目标框 | 首轮深度和分割 |
| --- | ---: | ---: | ---: | --- |
| Iron Meridian | 6/6 | 5/6 | 2 | 有 |
| Echoes of Veyra | 6/6 | 3/6 | 1 | 有 |
| Apex Velocity | 6/6 | 5/6 | 0 | 缺失 |
| Riftbound Dominion | 6/6 | 5/6 | 8 | 缺失 |
| The Last Biosphere | 3/6 | 5/6 | 0 | 有 |
| Helix Frontiers | 6/6 | 6/6 | 0 | 有 |
| **合计** | **33/36** | **29/36** | **11** | **4/6** |

提示词要求 1920 × 1080。六张成图都保持了宽高比，但没达到要求的分辨率。画面初审五张通过，另一张出现对象关联错误，原图复查后通过。六份导出包都能读回，标注均需复核。

生成后从每张原图挑选六个清晰可辨的数字。读数完整且框覆盖指定位置才算命中，边缘允许 3 像素误差。匹配时忽略空格和千位逗号，统一全角、半角冒号。命中率仅反映这些位置的覆盖情况，未统计其他区域的误检。例如《Apex Velocity》同时出现两处 247，方向盘上的数值框无法替代右下角速度表的框。

**同图复算。** 标注对照图的第三、四行使用单独复算的感知图。首轮把全屏分组 `full_hud` 和 `game_world_main` 当成 HUD 面板，遮掉了全部场景像素。仅把这两个分组改为游戏视口 `game_screen`，保留原图和子框后，深度与分割恢复输出。但赛车画面只分出一个类别，MOBA 的语义覆盖也只有 15.6%。首轮统计不计入复算结果。深度和分割均为模型估计。

## 离线核验

在仓库根目录执行。第一条命令列出提示词，第二条根据记录还原模型输入并校验摘要，再用保存的文字和框重新计算 36 个检查点。两者均无需 API 密钥。

```sh
python experiments/game-coverage-20/original-studies/replay.py
python -m unittest discover -s tests -p test_original_studies.py
```

## 重新生成

请先在工作台配置服务商。原测试使用 `gemini-nano-banana-3`。以下命令会调用已配置的模型，可能产生费用，输出目录需为新目录。

```sh
uv run --locked python experiments/game-coverage-20/original-studies/replay.py --only 01-sunfold --live --output runs/sunfold
```

将 `--only 01-sunfold` 换成 `--suite six` 或 `--suite eight` 可运行整组。复跑脚本按顺序执行生成、标注和导出，原测试由后台任务调度。脚本跳过配对编辑、独立数字审查和诊断重试。新图可能不同，需重新选择检查点。仓库保存合并图和必要的核验记录，完整训练包和本地任务历史单独保留。
