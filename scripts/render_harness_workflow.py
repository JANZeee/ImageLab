# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.65.3"]
# ///
"""Build both README diagrams and their image-only SVGs from the same workflow.

On Windows run: uv run --script scripts/render_harness_workflow.py --browser msedge
The only input is the checked-out source. No server, API keys or user data are needed.
"""

import argparse
import re
from html import escape
from pathlib import Path
from xml.etree import ElementTree

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
INK, BODY, PAPER = "#102e29", "#36534e", "#f4f8f6"
DARK, GREEN, LIME = "#0c3c32", "#087252", "#a1fa71"
BLUE, NAVY, AMBER = "#215a9d", "#163f68", "#994915"
BORDER, COOL = "#c6d9d2", "#c1d6ee"
WHITE = "#ffffff"
# Small, stroke-only symbols in a 24 unit grid.
ICONS = {
    "image": "M3 4H21V20H3ZM3 16L9 10L14 15L17 12L21 16M17 8h.2",
    "plan": "M8 4H4V21H20V4H16M8 2H16V7H8ZM8 12l2 2 5-4M8 17H16",
    "edit": "M4 16L17 3L21 7L8 20L3 21ZM14 6L18 10M13 21H21",
    "layers": "M2 7L12 2L22 7L12 12ZM2 12L12 17L22 12M2 17L12 22L22 17",
    "target": "M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15M8 8H16V16H8Z",
    "type": "M3 8V3H8M16 3H21V8M21 16V21H16M8 21H3V16M8 9V8H16V9M12 8V16M10 16H14",
    "check": "M3 6L12 2L21 6V11Q21 17 12 22Q3 17 3 11ZM8 12L11 15L16 9",
    "video": "M2 5H16V19H2ZM16 10L22 6V18L16 14M7 9L11 12L7 15Z",
    "clip": "M3 3H21V21H3ZM3 8H21M3 16H21M8 3V8M16 3V8M8 16V21M16 16V21",
    "screen": "M2 4H22V17H2ZM8 21H16M12 17V21M2 8H22",
    "export": "M12 2V15M7 10L12 15L17 10M3 15V21H21V15",
    "rows": "M3 5l1.5 1.5L7 3.5M10 5H21M3 12l1.5 1.5L7 10.5M10 12H21M3 19l1.5 1.5L7 17.5M10 19H21",
    "hub": "M9 4H15V9H9ZM2 16H8V21H2ZM16 16H22V21H16ZM12 9V13M5 16V13H19V16",
}


class Diagram:
    def __init__(self, lang, overview, version):
        self.zh = lang == "zh-CN"
        self.width, self.height = (1200, 2188) if overview else (852, 1586)
        self.parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
                      f'viewBox="0 0 {self.width} {self.height}" lang="{lang}" role="img" '
                      'aria-labelledby="title desc" font-family="Segoe UI, Microsoft YaHei, sans-serif">']
        title = self.l("How the harness works", "Harness 工作流程") if overview else self.l(
            "Image annotation workflow", "图像标注流程")
        self.add(f'<title id="title">ImageLab · {title}</title>')
        self.add('<desc id="desc">' + self.l(
            "Upload or generate an image. Apply annotation rules to each version, review the results and export.",
            "上传或生成图片。每个版本按任务规则重新标注，复核后按用途导出。") + '</desc>')
        self.add('<defs>')
        for color in (GREEN, BLUE, AMBER):
            self.add(f'<marker id="a{color[1:]}" viewBox="0 0 10 10" markerWidth="10" markerHeight="10" '
                     f'markerUnits="userSpaceOnUse" refX="9" refY="5" orient="auto"><path d="M0 0L10 5L0 10L2 5Z" fill="{color}"/></marker>')
        self.add('</defs>')
        self.rect(0, 0, self.width, self.height, PAPER, "none", 0)
        self.rect(0, 0, self.width, 120, "#0b3029", "none", 0)
        self.text(36, 37, "ImageLab", 22, 700, LIME)
        self.text(155, 36, f"v{version}", 17, 600, "#badbce")
        self.text(34, 92, title, 42, 700, WHITE, self.width - 220)
        # Layered frames mark the difference between RGB, boxes and masks.
        self.add(f'<g transform="translate({self.width - 180} 12)">')
        for y, fill in ((42, "#1d667b"), (22, "#51887f"), (2, "#0a5043")):
            self.add(f'<path d="M2 {y+25}l68 -21 70 21 -69 22Z" fill="{fill}" stroke="#a7dfcf" stroke-width="1.5"/>')
        self.add('<path d="M17 29l30 -9 14 7 14 -8 47 10M50 34l20 7 27 -8" fill="none" stroke="#a1fa71" stroke-width="2"/>'
                 '<circle cx="87" cy="15" r="3" fill="white"/></g>')
        self.image()
        if overview:
            self.video()
            self.operations()
        self.add('</svg>')

    def l(self, en, cn):
        return cn if self.zh else en

    def add(self, markup):
        self.parts.append(markup)

    def rect(self, x, y, w, h, fill=WHITE, stroke=BORDER, radius=14):
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>')

    def text(self, x, y, value, size=18, weight=400, color=BODY, limit=0, anchor="start"):
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
                 f'text-anchor="{anchor}" data-limit="{limit}">{escape(value)}</text>')

    def lines(self, x, y, width, value, size=18, step=25, color=BODY):
        for i, line in enumerate(value.split("|")):
            self.text(x, y + i * step, line, size, 400, color, width)

    def head(self, x, y, width, icon, title, color=GREEN, ink=INK, size=22):
        self.add(f'<path transform="translate({x} {y-19})" d="{ICONS[icon]}" stroke="{color}" '
                 'fill="none" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>')
        self.text(x + 33, y, title, size, 700, ink, width - 33)

    def line(self, path, color=BORDER, arrow=False, dashed=False):
        tip = f' marker-end="url(#a{color[1:]})"' if arrow else ""
        dash = ' stroke-dasharray="5 6"' if dashed else ""
        self.add(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{2.2 if arrow else 1.5}" '
                 f'stroke-linecap="round" stroke-linejoin="round"{tip}{dash}/>')

    def section(self, x, y, number, title, color=GREEN):
        self.rect(x, y-24, 39, 31, color, "none", 7)
        self.text(x+19.5, y-1, number, 17, 700, WHITE, anchor="middle")
        self.text(x+51, y, title, 25, 700, INK)

    def image(self):
        l = self.l
        self.section(36, 164, "01", l("Image workflow", "图像工作流"))
        self.line("M520 156h39", GREEN, True)
        self.text(570, 163, l("Main path", "主流程"), 16, 600)
        self.line("M676 156h39", GREEN, True, True)
        self.text(726, 163, l("Optional", "可选步骤"), 16, 600)
        self.rect(36, 190, 290, 154)
        self.head(55, 229, 252, "image", l("Upload a screenshot", "上传截图"))
        self.lines(55, 265, 252, l(
            "Keep the original pixels|and dimensions. No image|generation is needed.",
            "保留原图的像素和尺寸。|直接开始标注，无需调用|绘图模型。"))
        self.text(348, 273, l("OR", "或"), 16, 700, GREEN, anchor="middle")
        self.rect(370, 190, 446, 154)
        self.head(389, 229, 408, "plan", l("Generate from a prompt", "按提示词生成图片"))
        self.lines(389, 265, 408, l(
            "Plan the game page, HUD and acceptance checks.|Optionally place people or find a reference.|Generate from text alone by default.",
            "识别游戏与页面，规划 HUD 和验收清单。|默认纯文本生成，也可预设人物位置，|手选参考图或按游戏和页面自动匹配。"))
        self.line("M181 345V362H593V345", GREEN)
        self.line("M426 362V379", GREEN, True)

        self.rect(36, 382, 780, 180, DARK, DARK)
        self.head(55, 420, 735, "rows", l("Annotation rules for this image task", "为图像任务选择标注规则"), LIME, WHITE, 23)
        modes = [
            (56, 212, l("Auto-discover · Default", "自动发现（默认）"), l("Find objects, controls|and visible text.", "按画面发现物体、|界面控件和场景文字。")),
            (298, 264, l("Custom prompt", "自定义标注"), l("“Mark vehicles and read|the text on shop signs.”", "“标出车辆，并转录店铺|招牌上的文字。”")),
            (587, 210, l("Use preset", "沿用预设"), l("Use the target classes|saved in Settings.", "使用设置中保存的|固定目标类别。")),
        ]
        for x, width, title, desc in modes:
            self.text(x, 457, title, 19, 700, LIME, width)
            self.lines(x, 484, width, desc, 18, 22, "#effff6")
        self.line("M277 441V508M567 441V508M56 521H796", "#407364")
        self.text(56, 547, l("The drawing model never receives the Annotation Prompt. Regular OCR keeps its own settings.",
                            "标注提示词只决定要识别的内容，不会传给绘图模型。普通 OCR 仍按原设置运行。"),
                  17, 500, "#d5f2e6", 740)
        self.line("M614 563V597", GREEN, True)

        self.rect(420, 600, 396, 152, "#e1f6e9", "#8ec8ac")
        self.head(439, 639, 358, "layers", l("Saved version", "保存当前版本"))
        self.text(796, 637, "V1 → V2 → …", 16, 700, GREEN, 116, "end")
        self.lines(439, 674, 358, l(
            "Link labels to each image by hash. After|an edit, apply the same rules to the new|image and measure the boxes again.",
            "用图像哈希绑定该版标签，保留历史版本。|每次编辑沿用标注规则，基于新画面|重新测量目标框和文字位置。"))
        self.rect(36, 600, 270, 152)
        self.head(55, 639, 232, "edit", l("Edit this version", "编辑当前版本"))
        self.lines(55, 674, 232, l("Change a HUD value or|add or remove objects.|Use a point, box or mask.",
                                   "改 HUD 数值或增删对象。|点选、画框或调整掩膜，|限定局部编辑范围。"))
        self.line("M418 654H309", GREEN, True, True)
        self.text(363, 641, l("Edit", "编辑"), 16, 650, GREEN, 104, "middle")
        self.line("M308 720H417", GREEN, True)
        self.text(363, 707, l("New version", "保存新版"), 16, 650, GREEN, 105, "middle")

        self.line("M618 753V771H161", GREEN)
        self.line("M161 771V789", GREEN, True)
        self.line("M426 771V789", GREEN, True)
        self.line("M618 771H691V789", GREEN, True, True)
        stages = [
            (36, "target", l("Objects & signs", "目标与场景文字"), l(
                "A vision model proposes|objects and text. A second|pass checks them. Link|IDs across versions.",
                "自动发现或自定义时，|视觉模型先提出候选，|再独立复核文字与目标框。|跨版本关联目标 ID。")),
            (301, "type", l("OCR & HUD", "OCR 与 HUD"), l(
                "Read text and pixel boxes|with a VLM, PP-OCR or|Windows OCR. Match HUD|values to their controls.",
                "视觉模型、PP-OCR 或|Windows OCR 读取文字框。|另行识别 HUD 字段，|将数值绑定到对应控件。")),
            (566, "layers", l("Depth & masks", "深度与分割"), l(
                "Exclude known HUD areas.|Estimate relative depth,|classes and instances.|Skip unsupported pages.",
                "排除已定位的 HUD 区域。|估计相对深度，生成语义|和实例分割图。纯菜单等|不适用页面可跳过。")),
        ]
        for x, icon, title, desc in stages:
            self.rect(x, 792, 250, 176)
            self.head(x+17, 832, 216, icon, title, size=21)
            self.lines(x+17, 867, 216, desc)
        self.line("M161 969V986H691V969", GREEN)
        self.line("M426 969V1003", GREEN, True)

        self.rect(36, 1006, 780, 158, "#e6f4ee", "#9ac5b5")
        self.head(55, 1046, 740, "check", l("Check the image and its labels", "核对画面和标注"), size=23)
        self.line("M419 1066V1144", "#a7ccbd")
        self.text(56, 1081, l("Visual review", "视觉复核"), 18, 700, GREEN)
        self.lines(56, 1111, 345, l("Check requested changes and HUD digits.|Compare planned and measured boxes.",
                "核对指令完成度，放大复查 HUD 数字。|如有预设人物框，与实测框对照。"), 17.5)
        self.text(440, 1081, l("Local validation", "程序校验"), 18, 700, GREEN)
        self.lines(440, 1111, 355, l("Check file hashes, parent links, coordinates|and map dimensions against this version.",
                                     "对照当前版本，检查图像哈希、父子关系、|坐标边界与深度图和掩膜尺寸。"), 17.5)
        self.line("M426 1165V1183M161 1183H691", GREEN)
        for x, color in ((161, AMBER), (426, AMBER), (691, GREEN)):
            self.line(f"M{x} 1183V1201", color, True)
        outcomes = [
            (36, l("Image issue", "画面有误"), l("Edit the affected area.|Save a new version and|run checks again.", "局部修改有问题的区域，|保存新版本，重新标注|并复查画面。")),
            (301, l("Label issue", "标签有误"), l("Keep the same RGB.|Correct the value, owner|or box, then recheck.", "保留同一张原图，修正|读数、归属或坐标，|再复核对应标签。")),
            (566, l("Review & select", "复核与筛选"), l("Optionally review labels|by hand. Keep, correct|or reject each one.", "可选人工审核，逐条保留、|修改或剔除标签，也可|只导出审核通过的数据。")),
        ]
        for x, title, desc in outcomes:
            good = x == 566
            self.rect(x, 1204, 250, 132, "#e1f6e9" if good else "#fff8ed", "#94c9ac" if good else "#e6ccaa")
            self.text(x+17, 1237, title, 21, 700, GREEN if good else AMBER, 216)
            self.lines(x+17, 1265, 216, desc, 17.5, 24)
        self.line("M34 1270H17V677H33", AMBER, True, True)
        self.line("M366 1183h12", PAPER)
        self.line("M372 1202V1167", AMBER, True, True)
        self.line("M691 1338V1373", GREEN, True)
        self.rect(36, 1376, 780, 176, DARK, DARK)
        self.head(55, 1414, 741, "export", l("Choose the export purpose", "按用途导出"), LIME, WHITE, 23)
        self.line("M411 1435V1531", "#4a776d")
        self.text(56, 1452, l("Image & annotation ZIP", "单图标注包"), 19, 700, LIME)
        self.lines(56, 1482, 339, l(
            "Save RGB, OCR and target records.|Include YOLO boxes only if coverage|and ID checks pass.",
            "保存原图、OCR、目标框及可用的发现记录。|目标覆盖和跨版本关联通过校验后，|才会附加对应的 YOLO 文件。"), 17.5, 23, WHITE)
        self.text(434, 1452, l("Training preflight & ZIP readback", "训练预检与压缩包读回"), 19, 700, LIME, 361)
        self.lines(434, 1482, 362, l(
            "Check detection, HUD OCR, depth, masks|or edit pairs separately. Keep related images|in one split. Reopen and verify each ZIP.",
            "按检测、HUD OCR、深度、分割或编辑对|分别预检。同源版本放入同一分区。|后台打包，再读回核验清单和标签。"), 17.5, 23, WHITE)

    def scene(self, x, y, scale=1.0, kind="rgb"):
        """Draw the same small road scene in four representations."""
        colors = {
            "depth": ("#18212c", "#414b55", "#67717b", "#a9b1b8", "#d3d8db", "#ffffff"),
            "mask": ("#82c7ff", "#8c69d8", "#8c69d8", "#7bc479", "#ebc25c", "#ff5c68"),
        }.get(kind, ("#a2d9e6", "#6596aa", "#315f72", "#51a18b", "#274457", "#ffb45e"))
        sky, back, hill, grass, road, person = colors
        self.add(f'<g transform="translate({x} {y}) scale({scale})">')
        self.rect(0, 0, 280, 150, sky, "none", 8)
        self.add(f'<path d="M0 73L70 16L128 67L196 24L280 61V94H0Z" fill="{back}"/>'
                 f'<path d="M0 43L79 70L111 50L171 82L244 46L280 67V100H0Z" fill="{hill}"/>'
                 f'<path d="M0 91L134 79L280 88V142Q280 150 272 150H8Q0 150 0 142Z" fill="{grass}"/>'
                 f'<path d="M132 81H148L245 150H27Z" fill="{road}"/>')
        if kind in ("rgb", "boxes"):
            self.add('<path d="M140 89v6M140 103v10M140 125v19" stroke="#edfaff" stroke-width="3"/>')
            self.rect(12, 13, 50, 6, WHITE, "none", 2)
            self.rect(12, 22, 36, 4, "#0c7741", "none", 1)
            self.rect(239, 13, 26, 8, WHITE, "none", 2)
            if kind == "boxes":
                self.rect(8, 9, 58, 21, "none", "#075ffe", 1)
                self.rect(235, 9, 34, 16, "none", "#075ffe", 1)
        for u, v, k in ((108, 85, 1), (161, 72, .68)):
            self.add(f'<g transform="translate({u} {v}) scale({k})" fill="{person}">'
                     '<circle r="6"/><path d="M-8 8H8L10 27H-10Z"/>'
                     f'<path d="M-3 25L-6 43M3 25L6 43" stroke="{person}" stroke-width="6"/>')
            if kind == "boxes":
                self.rect(-13, -9, 26, 58, "none", "#acff38", 1)
            self.add('</g>')
        self.add('</g>')

    def video(self):
        l = self.l
        self.section(844, 164, "02", l("Video workflow", "视频工作流"), BLUE)

        def panel(y, height, icon, title):
            self.rect(844, y, 320, height, "#f5faff", COOL)
            self.head(863, y+39, 282, icon, title, BLUE, NAVY)

        panel(190, 154, "video", l("Generate a clip", "生成视频"))
        self.lines(864, 265, 280, l("Gemini Omni 1.2 Flash|Prompt with an optional image|720p · 3, 5, 8 or 10 seconds",
                                      "Gemini Omni 1.2 Flash|输入指令，可附加一张参考帧。|720p，可选 3、5、8 或 10 秒。"))
        self.line("M1004 345V379", BLUE, True)
        panel(382, 370, "clip", l("Preview or download", "预览或下载原片"))
        self.scene(864, 444)
        self.text(864, 625, l("Frame analysis is off by default.", "默认关闭逐帧分析。"), 18, 700, BLUE, 280)
        self.line("M864 643H1144", COOL)
        self.text(864, 674, l("Extract one frame", "抽取单帧"), 19, 700, BLUE, 280)
        self.line("M842 669H819", BLUE, True, True)
        self.lines(864, 703, 280, l("Start a separate image task for|editing and automatic labels.",
                                      "创建独立的图像任务，进入图片|标注流程，可继续编辑。"))
        self.line("M1004 753V789", BLUE, True, True)
        panel(792, 372, "rows", l("Select layers to run", "按需选择分析项"))
        self.lines(864, 867, 280, l("Select any combination, then|choose Start analysis.",
                                      "勾选所需图层后，点击|「开始分析」才逐帧处理。"))
        layers = [
            (l("People & tracks", "人物框与轨迹"), "YOLOX-S"),
            (l("Text boxes", "文字框"), "Windows OCR"),
            (l("Relative depth", "相对深度"), "Depth Anything V2"),
            (l("Masks", "语义与实例掩膜"), "MaskFormer"),
        ]
        for i, (name, model) in enumerate(layers):
            y = 938 + 41 * i
            self.line(f"M864 {y-26}H1144", COOL)
            self.text(864, y, name, 17, 700, NAVY, 126)
            self.text(1144, y, model, 16, 400, BODY, 150, "end")
        self.line("M864 1079H1144", COOL)
        self.lines(864, 1105, 280, l("FFmpeg decodes frames locally.|Reuse saved results for the same|clip and layer selection.",
                                        "FFmpeg 在本地解码，按帧计算。|同一视频和相同图层组合可复用|已完成的结果，支持断点续算。"), 17, 21)
        self.line("M1004 1165V1201", BLUE, True)
        panel(1204, 132, "screen", l("Aligned preview", "同步预览"))
        for i, kind in enumerate(("rgb", "boxes", "depth", "mask")):
            self.scene(864 + (i % 2)*72, 1256 + (i // 2)*39, .24, kind)
        self.lines(1018, 1271, 128, l("RGB, boxes,|depth and|segmentation", "原片、动态框、|深度和分割|按帧对齐。"), 16.5, 22)
        self.line("M1004 1338V1373", BLUE, True)
        self.rect(844, 1376, 320, 176, NAVY, NAVY)
        self.head(863, 1414, 282, "export", l("Video dataset ZIP", "视频数据包 ZIP"), "#92ceff", WHITE)
        self.lines(864, 1452, 280, l("Original and preview MP4s,|a manifest, per-frame RGB and|JSON, plus selected layers only.",
                                        "原片和同步预览 MP4、清单、|每帧的 RGB 和 JSON 标注。|仅打包用户选中的分析结果。"), 18, 25, WHITE)
        self.text(864, 1531, l("Depth · NPY  /  Masks · PNG", "深度 · NPY  /  掩膜 · PNG"), 17, 650, "#b6ddff", 280)

    def operations(self):
        l = self.l
        self.section(36, 1607, "03", l("Batch studio", "批量生产"))
        self.text(1164, 1607, l("Uses the same image workflow", "复用上方图像工作流"), 18, 600, GREEN, anchor="end")
        batch = [
            (36, l("Prepare up to 100 items", "准备最多 100 项任务"),
             l("Start from a brief, existing images|or a CSV, XLSX or JSON list.", "从描述或已有图片开始，也可导入|CSV、XLSX 或 JSON 清单。")),
            (434, l("Preview the plan", "预览计划与成本"),
             l("Check prompts, models and estimates.|Set a draw limit or a USD budget.", "本地核对指令、模型和预计费用。|可设置绘图次数或美元预算上限。")),
            (832, l("Confirm and run", "确认后运行"),
             l("Chain up to two edits per item.|Check each version before export.", "每项最多连续编辑两次。|各版本独立检查，再按用途导出。")),
        ]
        for x, title, desc in batch:
            self.rect(x, 1631, 332, 113)
            self.text(x+18, 1667, title, 21, 700, INK, 296)
            self.lines(x+18, 1699, 296, desc, 17.5, 24)
        self.line("M380 1687H421", GREEN, True)
        self.line("M778 1687H819", GREEN, True)

        self.section(36, 1798, "04", l("Shared services", "共享服务"), NAVY)
        self.text(1164, 1798, l("Windows x64  ·  Python 3.11+  ·  Browser workbench",
                                "Windows x64  ·  Python 3.11+  ·  浏览器工作台"), 17, 600, NAVY, anchor="end")
        services = [
            (36, "hub", l("Model roles & cost", "模型角色与费用"), l(
                "Plan, generate, edit, remove, review|and recheck. Track calls, tokens and|estimated cost by provider and model.",
                "按角色配置规划、生成、编辑、去除、|审查和复查模型。按服务商与模型|记录调用次数、Token 和估算费用。")),
            (418, "rows", l("Task center & queues", "任务中心与调度"), l(
                "Monitor progress. Cancel or retry|eligible steps. Use automatic or Eco|scheduling. Resume video polling.",
                "查看进度，按需取消或重试失败步骤。|支持自动调度和节能模式。|可继续查询已提交的视频任务。")),
            (800, "layers", l("Workspace & releases", "工作区与数据集发布"), l(
                "SQLite indexes local tasks and files.|Back up a workspace, import labeled|ZIPs and revisit past dataset releases.",
                "SQLite 索引任务，文件保存在本地。|支持工作区备份和标注包导入。|可回看已发布的数据集与清单。")),
            (36, "screen", l("Model providers", "模型接入"), l(
                "Connect Gemini, OpenAI or compatible|endpoints. DeepSeek needs a vision|model. Video uses Gemini.",
                "接入 Gemini、OpenAI 或兼容服务。|DeepSeek 需支持视觉输入，|视频生成单独使用 Gemini。")),
            (418, "image", l("References & memory", "参考图库与游戏记忆"), l(
                "Match the game and page in the library,|enabled memory or supported galleries.|Fall back to text if no image fits.",
                "按游戏与页面匹配本地图库、已启用的|游戏记忆和支持的公开图库。|没有合适的参考图时回到纯文本。")),
            (800, "export", l("Reviewed labels", "人工审核与导出"), l(
                "Export approved labels as YOLO, COCO|or JSON. For approved-only edit pairs,|both versions must pass review.",
                "按 YOLO、COCO 或 JSON 导出审核结果。|仅收录已通过的编辑对时，前后两版|都需要通过人工审核。")),
        ]
        for i, (x, icon, title, desc) in enumerate(services):
            y = 1822 + (i // 3) * 164
            self.rect(x, y, 364, 147)
            self.head(x+18, y+39, 328, icon, title, NAVY, INK, 21)
            self.lines(x+18, y+73, 328, desc, 17.5, 25)
        self.text(36, 2168, l(
            "Depth and masks are estimates. File checks confirm alignment. Review the labels for accuracy.",
            "深度和分割均为模型估计。文件校验用于确认图像与标签是否对应，标签准确性仍需复核。"), 16.5, 500, BODY, 1128)


def render(browser, diagram, path):
    """Keep the text selectable in SVG and fail the build if any line needs excessive compression."""
    svg = "\n".join(diagram.parts)
    ElementTree.fromstring(svg)
    page = browser.new_page(viewport={"width": diagram.width, "height": diagram.height}, device_scale_factor=2)
    page.set_content('<!doctype html><meta charset="utf-8"><style>body{margin:0}svg{display:block}</style>'+svg)
    page.evaluate("document.fonts.ready")
    problems = page.evaluate("""() => {
        const issues = [];
        for (const t of document.querySelectorAll('text')) {
            const width = t.getComputedTextLength(), limit = Number(t.dataset.limit);
            if (limit && width > limit) {
                if (width > limit * 1.07) issues.push([t.textContent, Math.ceil(width), limit]);
                t.setAttribute('textLength', limit);
                t.setAttribute('lengthAdjust', 'spacingAndGlyphs');
            }
            t.removeAttribute('data-limit');
        }
        const rects = [...document.querySelectorAll('text')].map(t => [t.textContent, t.getBoundingClientRect()]);
        for (const [i, [value, r]] of rects.entries()) {
            if (r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight) issues.push(value);
            for (const [other, b] of rects.slice(0, i)) {
                if (Math.min(r.bottom,b.bottom)-Math.max(r.top,b.top)>4 &&
                    Math.min(r.right,b.right)-Math.max(r.left,b.left)>2) issues.push([other, value]);
            }
        }
        return issues;
    }""")
    if problems:
        raise ValueError(f"{path.name} contains text outside its bounds: {problems}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".svg":
        result = page.evaluate("new XMLSerializer().serializeToString(document.querySelector('svg'))")
        ElementTree.fromstring(result)
        path.write_text(result + "\n", encoding="utf-8", newline="\n")
    else:
        page.screenshot(path=str(path))
    page.close()
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", default="chromium")
    parser.add_argument("--output", type=Path, default=ROOT / "docs")
    parser.add_argument("--image-png", action="store_true", help="Also export the image-only charts as PNG.")
    args = parser.parse_args()
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "game_edit/__init__.py").read_text("utf-8"))[1]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=None if args.browser == "chromium" else args.browser)
        for lang in ("en", "zh-CN"):
            render(browser, Diagram(lang, True, version), args.output / "images" / f"imagelab-architecture.{lang}.png")
            image = Diagram(lang, False, version)
            render(browser, image, args.output / f"harness-data-workflow.{lang}.svg")
            if args.image_png:
                render(browser, image, args.output / f"harness-data-workflow.{lang}.png")
        browser.close()


if __name__ == "__main__":
    main()
