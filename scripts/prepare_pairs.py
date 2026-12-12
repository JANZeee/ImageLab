"""Rebuild the paired corpus; --fetch retrieves the attributed upstream samples."""

import argparse
import hashlib
import itertools
import json
import math
import random
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1] / "datasets"
SIZE = (960, 540)
MAGIC_REV = "6c254560879df7851233ea0fd2ae2a62764d0ef2"
MAGIC = "https://huggingface.co/datasets/osunlp/MagicBrush"
SCREENSHOT = "https://upload.wikimedia.org/wikipedia/commons/f/fc/STK_track_8.png"
SCREENSHOT_PAGE = "https://commons.wikimedia.org/wiki/File:STK_track_8.png"
SCREENSHOT_SHA = "e049cee54b03bd2d68c899762241d36c44524780b99ca6f014c813118b42df43"
LUANTI_REV = "9a1b88c22965b6b286c4b321448a55ec38870de9"
LUANTI_ASSET = "public/media/background-downloads.jpg"
LUANTI_PAGE = f"https://github.com/luanti-org/luanti-org.github.io/blob/{LUANTI_REV}/{LUANTI_ASSET}"
LUANTI_IMAGE = f"https://raw.githubusercontent.com/luanti-org/luanti-org.github.io/{LUANTI_REV}/{LUANTI_ASSET}"
LUANTI_SHA = "f6401372d39b43c1226251aa08aed8c0dccd8f195a29e9096192ead71d62c6a0"
CC = "https://creativecommons.org/licenses/"
PUBLIC_ROWS = {
    "dev": [
        (6, "122896", "海面上的海豚"),
        (12, "483587", "猫与狗"),
        (20, "253975", "海上的游轮"),
        (27, "369969", "街头巴士"),
    ],
    "test": [
        (0, "242679", "座椅上的猫"),
        (4, "385042", "白色消防栓"),
        (10, "141946", "笔记本屏幕"),
        (27, "284725", "巴士前方车辆"),
    ],
}


def fetch(url):
    request = Request(url, headers={"User-Agent": "GameEditHarnessDataset/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def blend(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def color(hex_value):
    return tuple(bytes.fromhex(hex_value))


def gradient(draw, stops):
    for (start, a), (end, b) in itertools.pairwise(stops):
        for y in range(start, end + 1):
            draw.line(
                (0, y, 960, y),
                fill=blend(color(a), color(b), (y - start) / (end - start)),
            )


def draw_ridge(draw, rng, baseline, height, front, side):
    points = [(-60, baseline)]
    for x in range(-20, 1040, 47):
        peak = baseline - height * (
            0.2 + 0.8 * abs(math.sin(x / 136 + rng.uniform(-0.55, 0.55)))
        )
        points.append((x, int(peak)))
    draw.polygon(points + [(1040, 365), (-60, 365)], fill=front)
    for (x, y), (x2, y2) in itertools.pairwise(points):
        if y < y2:
            draw.polygon([(x, y), (x2, y2), (x + 29, y + 102)], fill=side)


def racing_scene(night, seed):
    rng = random.Random(seed)
    im = Image.new("RGB", SIZE)
    d = ImageDraw.Draw(im)
    if night:
        gradient(
            d,
            [
                (0, "192640"),
                (130, "515177"),
                (250, "e58c85"),
                (370, "88788e"),
                (539, "322f46"),
            ],
        )
        palette = ["#807589", "#635d78", "#4d526b", "#3c445b", "#373f52", "#28374a"]
        sun_x = 290
    else:
        gradient(
            d,
            [
                (0, "596ca5"),
                (94, "a38bb1"),
                (180, "f5aa91"),
                (257, "ffcf90"),
                (348, "bd837b"),
                (539, "5f514f"),
            ],
        )
        palette = ["#cf8f96", "#b78192", "#a37888", "#896b7b", "#796978", "#635d6c"]
        sun_x = 644
    for y in range(45, 165):
        chord = math.sqrt(max(0, 60**2 - (y - 105) ** 2))
        if y < 110 or y % 8 < 5:
            d.line(
                (sun_x - chord, y, sun_x + chord, y),
                fill=blend((255, 239, 183), (254, 172, 133), (y - 45) / 120),
            )
    for _ in range(70):
        x, y = rng.randrange(960), rng.randrange(16, 195)
        if night and y < 101:
            d.point((x, y), fill="#c6bed0")
        elif y > 81:
            d.line((x, y, x + rng.randrange(8, 66), y), fill="#e7acaa")
    horizon, vp = 252, (526 if not night else 415)
    for i, (base, height) in enumerate([(200, 82), (229, 83), (270, 93)]):
        draw_ridge(d, rng, base, height, palette[2 * i], palette[2 * i + 1])
    gradient(
        d,
        [
            (horizon, "9c7479" if not night else "62576b"),
            (539, "634c50" if not night else "3c394e"),
        ],
    )

    def rail(y, side, factor=1):
        t = (y - horizon) / (540 - horizon)
        center = vp + math.sin(t * 2.8) * 33
        return int(center + side * (8 + 690 * t**0.92) * factor)

    for y in range(horizon, 540):
        t = (y - horizon) / 288
        left, right = rail(y, -1), rail(y, 1)
        d.line((left, y, right, y), fill=blend((103, 93, 100), (49, 52, 61), t))
        for edge in (left, right):
            width = max(1, int(11 * t))
            tint = "#ffb7a0" if int(26 / (t + 0.07)) % 2 else "#a96665"
            d.line((edge - width, y, edge + width, y), fill=tint)
        for lane in (-1, 1):
            if int(5 / (t + 0.04)) % 2:
                x = rail(y, lane, 0.32)
                d.line((x - max(1, t * 2), y, x + max(1, t * 2), y), fill="#d3c6b2")
    # Reflectors and track structures recede toward the vanishing point.
    for t in (0.014, 0.027, 0.045, 0.070, 0.104, 0.156, 0.238, 0.364, 0.55, 0.85):
        y = int(horizon + t * 288)
        for side in (-1, 1):
            x = rail(y, side, 1.15)
            h = max(2, int(t * 100))
            d.line((x, y, x, y - h), fill="#343644", width=max(1, int(t * 5)))
            d.rectangle(
                (x - 2, y - h, x + 2, y - h + max(1, int(t * 7))), fill="#ffd09d"
            )
    for side in (-1, 1):
        x = vp + side * 82
        d.polygon(
            [(x, 260), (x + side * 8, 260), (x + side * 8, 203), (x, 205)],
            fill="#464752",
        )
    d.polygon(
        [(vp - 90, 202), (vp + 90, 200), (vp + 90, 209), (vp - 90, 211)], fill="#393b47"
    )
    d.line((vp - 72, 206, vp + 63, 205), fill="#fdc687", width=2)
    return im


def terminal_scene(night, seed):
    rng = random.Random(seed)
    im = Image.new("RGB", SIZE)
    d = ImageDraw.Draw(im)
    sky = "112a43" if night else "557a8f"
    gradient(d, [(0, sky), (210, "a7b4a8"), (315, "688b93"), (539, "263645")])
    for depth, (floor, base) in enumerate(
        [(285, (100, 133, 143)), (307, (66, 103, 120))]
    ):
        for x in range(-30, 1000, 37 + depth * 9):
            h = rng.randint(25, 145)
            d.rectangle((x, floor - h, x + 28 + depth * 10, floor), fill=base)
            for yy in range(floor - h + 8, floor - 5, 14):
                d.line((x + 5, yy, x + 17, yy), fill=blend(base, (210, 195, 142), 0.32))
    d.polygon([(0, 305), (960, 295), (960, 540), (0, 540)], fill="#404e58")
    for x in range(-1300, 2400, 145):
        d.line((490, 255, x, 540), fill="#65737b", width=2)
    for y in (319, 340, 372, 422, 491):
        d.line((0, y + 4, 960, y - 5), fill="#283845", width=2)
    for x, y, w, h in [(0, 65, 215, 234), (710, 100, 250, 198)]:
        d.rectangle((x, y, x + w, y + h), fill="#334956")
        d.polygon(
            [(x, y), (x + w, y), (x + w - 19, y + 20), (x, y + 20)], fill="#7d9397"
        )
        d.polygon(
            [
                (x + w - 25, y + 22),
                (x + w, y),
                (x + w, y + h),
                (x + w - 25, y + h + 10),
            ],
            fill="#273a46",
        )
        for yy in range(y + 37, y + h - 7, 15):
            d.line((x + 4, yy, x + w - 30, yy), fill="#4e6972", width=3)
        d.line((x + 10, y + 28, x + w - 35, y + 28), fill="#fcb482", width=4)
    d.rectangle((0, 0, 960, 16), fill="#172e38")
    for x in (45, 320, 635, 895):
        d.polygon([(x, 0), (x + 22, 0), (x + 98, 51), (x + 86, 54)], fill="#25434b")
    for x in range(18, 930, 85):
        d.line((x, 487, x + 29, 486), fill="#f4b982", width=3)
    return im


def car_sprite():
    """Original low-poly rear three-quarter GT, local 300×144 drawing space."""
    im = Image.new("RGBA", (302, 148))
    d = ImageDraw.Draw(im)

    def poly(points, tint):
        d.polygon(points, fill=tint)

    # Wheels remain black and visibly separated from the shadow on the road.
    for x, y, w, h in [(37, 84, 34, 55), (226, 86, 35, 53), (266, 57, 21, 45)]:
        d.ellipse((x, y, x + w, y + h), fill="#171c29")
        d.ellipse((x + 6, y + 5, x + w - 4, y + h - 6), fill="#383742")
        d.ellipse((x + 10, y + 10, x + w - 8, y + h - 12), fill="#171c27")
    poly(
        [
            (18, 82),
            (44, 65),
            (102, 44),
            (200, 37),
            (247, 41),
            (289, 59),
            (278, 105),
            (247, 119),
            (47, 123),
            (18, 110),
        ],
        "#c25339",
    )
    poly(
        [
            (42, 66),
            (93, 32),
            (119, 21),
            (193, 20),
            (230, 37),
            (253, 48),
            (229, 62),
            (86, 74),
        ],
        "#fd9c60",
    )
    poly(
        [(64, 65), (103, 37), (122, 27), (181, 26), (210, 44), (172, 45), (107, 67)],
        "#322f3e",
    )
    poly([(103, 37), (122, 27), (181, 26), (194, 34), (131, 36)], "#938194")
    poly([(112, 68), (143, 42), (198, 41), (220, 49), (195, 59)], "#53404a")
    poly([(204, 30), (232, 44), (251, 50), (231, 58), (218, 49)], "#675261")
    poly(
        [
            (23, 79),
            (85, 67),
            (179, 61),
            (208, 51),
            (270, 50),
            (283, 59),
            (242, 78),
            (169, 91),
            (46, 93),
        ],
        "#f68b57",
    )
    poly([(158, 77), (240, 56), (265, 53), (254, 61), (186, 82)], "#ffc17b")
    poly(
        [
            (18, 85),
            (45, 86),
            (167, 84),
            (241, 70),
            (244, 110),
            (175, 129),
            (47, 121),
            (18, 108),
        ],
        "#85382f",
    )
    poly(
        [(241, 70), (286, 53), (281, 78), (258, 91), (250, 113), (233, 122)], "#aa4c39"
    )
    poly([(24, 91), (158, 94), (227, 78), (225, 90), (157, 106), (32, 102)], "#382d37")
    d.line([(29, 93), (155, 97), (222, 82)], fill="#ff5a46", width=5)
    d.line([(33, 92), (154, 96), (218, 82)], fill="#ffd39a", width=1)
    poly(
        [
            (34, 107),
            (76, 110),
            (83, 105),
            (138, 108),
            (146, 114),
            (222, 96),
            (216, 109),
            (165, 126),
            (53, 120),
        ],
        "#332e37",
    )
    for x in (68, 85, 103, 119, 137):
        d.line((x, 111, x - 4, 121), fill="#171e29", width=3)
    d.rectangle((91, 99, 126, 104), fill="#e8c99c")
    for x in (33, 147):
        d.line((x + 4, 65, x + 7, 79), fill="#292a39", width=4)
    poly([(5, 62), (155, 57), (203, 47), (207, 52), (157, 64), (9, 69)], "#333141")
    d.line([(8, 62), (154, 57), (202, 47)], fill="#b4a3a6", width=2)
    return im


def robot_sprite():
    im = Image.new("RGBA", (112, 163))
    d = ImageDraw.Draw(im)
    for x in (25, 61):
        d.polygon(
            [
                (x, 90),
                (x + 23, 90),
                (x + 18, 130),
                (x + 28, 148),
                (x + 14, 157),
                (x - 1, 145),
                (x + 3, 125),
            ],
            fill="#42545e",
        )
        d.polygon(
            [(x + 1, 147), (x + 23, 145), (x + 31, 159), (x - 3, 159)], fill="#222e3b"
        )
    d.polygon(
        [(23, 45), (83, 43), (93, 63), (73, 106), (36, 105), (16, 68)], fill="#cf8351"
    )
    d.polygon([(32, 54), (76, 51), (69, 75), (41, 79)], fill="#f9ba77")
    d.polygon([(35, 80), (73, 77), (69, 93), (39, 97)], fill="#6b5656")
    for x in (4, 80):
        d.polygon(
            [(x + 4, 52), (x + 21, 50), (x + 26, 71), (x + 14, 95), (x + 1, 92)],
            fill="#e3a065",
        )
        d.polygon([(x + 2, 87), (x + 18, 90), (x + 13, 112), (x, 110)], fill="#384957")
    d.polygon(
        [(32, 17), (46, 5), (72, 6), (83, 17), (80, 40), (63, 50), (36, 42)],
        fill="#f1ac69",
    )
    d.polygon([(33, 23), (77, 17), (80, 29), (39, 36)], fill="#263643")
    d.line((39, 27, 72, 22), fill="#84e7df", width=3)
    return im


def hud_sprite(value):
    im = Image.new("RGBA", (184, 39))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(
        (0, 0, 183, 38), radius=7, fill="#10202d", outline="#819595", width=1
    )
    d.text(
        (11, 5),
        f"ENERGY   {value:02d} / 100",
        font=ImageFont.load_default(),
        fill="#d6f5ea",
    )
    d.rounded_rectangle((12, 23, 171, 29), radius=2, fill="#334953")
    d.rectangle((12, 23, 11 + round(160 * value / 100), 29), fill="#74e4b9")
    return im


def png(path, img):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG")


def save_layer_case(
    base,
    folder,
    case_id,
    title,
    intent,
    split,
    group_name,
    source_path,
    sprite,
    position,
    scale,
    category,
    attrs,
    source_kind,
    credit,
    extra_placements=(),
):
    directory = folder / case_id
    mask = Image.new("L", base.size)
    after = base.convert("RGBA")
    objects = []
    for index, (location, factor) in enumerate(
        [(position, scale), *extra_placements], 1
    ):
        layer = sprite.resize(
            (round(sprite.width * factor), round(sprite.height * factor)),
            Image.Resampling.LANCZOS,
        )
        x, y = location
        alpha_box = layer.getchannel("A").getbbox()
        bbox = [x + alpha_box[0], y + alpha_box[1], x + alpha_box[2], y + alpha_box[3]]
        # The permitted edit window is fixed from requested placement and full sprite canvas.
        ImageDraw.Draw(mask).rectangle(
            (x - 14, y - 10, x + layer.width + 13, y + layer.height + 13), fill=255
        )
        if category in {"vehicle", "robot"}:
            shadow = Image.new("RGBA", base.size)
            ImageDraw.Draw(shadow).ellipse(
                (
                    x + 12,
                    y + layer.height - 11,
                    x + layer.width - 10,
                    y + layer.height + 2,
                ),
                fill=(25, 28, 38, 95),
            )
            after = Image.alpha_composite(after, shadow)
        after.alpha_composite(layer, location)
        objects.append(
            {
                "id": f"{category}-{index}",
                "category": category,
                "bbox_xyxy": bbox,
                "attributes": attrs,
                "source": "renderer_alpha",
            }
        )
    result_path = directory / "after.png"
    mask_path = directory / "allowed.png"
    png(result_path, after.convert("RGB"))
    png(mask_path, mask)
    return {
        "id": case_id,
        "title": title,
        "instruction": intent,
        "group": "game",
        "split": split,
        "scene_group": group_name,
        "operation": "insert",
        "source_kind": source_kind,
        **credit,
        "width": base.width,
        "height": base.height,
        "before": source_path.relative_to(folder).as_posix(),
        "after": result_path.relative_to(folder).as_posix(),
        "mask": mask_path.relative_to(folder).as_posix(),
        "before_sha256": sha(source_path),
        "after_sha256": sha(result_path),
        "mask_sha256": sha(mask_path),
        "mask_evidence": "predeclared_region",
        "has_object_reference": True,
        "target_ids": [obj["id"] for obj in objects],
        "task_scope": "multi_instance_stress"
        if extra_placements
        else ("hud_control" if category == "hud" else "single_instance"),
        "objects": objects,
    }


def game_cases(folder):
    credit = {
        "source": "Harness Studio",
        "license": "Project original",
        "license_url": "",
        "source_url": "",
        "attribution": "Original scenery and sprites drawn by scripts/prepare_pairs.py. No separate external license specified.",
    }
    cases = []
    for i, (group, title, race, night, split) in enumerate(
        [
            ("apex", "霞谷赛道", True, False, "dev"),
            ("meridian", "暮蓝山口", True, True, "test"),
            ("dock", "露天机库", False, False, "dev"),
            ("relay", "夜幕中继站", False, True, "test"),
        ]
    ):
        base = (racing_scene if race else terminal_scene)(night, 1921 + i * 13)
        source = folder / "scenes" / (group + ".png")
        png(source, base)
        for j in range(3):
            if j == 2:
                hp = 65 if not night else 30
                sprite = hud_sprite(hp)
                pos = (53, 52)
                scale = 1
                category = "hud"
                attrs = {"resource": "energy", "value": hp, "maximum": 100}
                label = f"{hp}% 能量表"
                intent = f"在画面左上角添加显示 {hp}% 的薄荷绿色能量表，保留场景。"
            elif race:
                sprite = car_sprite()
                category = "vehicle"
                attrs = {"color": "orange"}
                pos, scale = (
                    ((255 if night else 370, 307), 1.02)
                    if j == 0
                    else ((518 if night else 551, 261), 0.29)
                )
                label = "橙色跑车" if j == 0 else "远处车辆"
                intent = (
                    "在近处赛道上添加一辆橙色跑车，保持天空和路面标线。"
                    if j == 0
                    else "在远处赛道上添加一辆小型橙色跑车。"
                )
            else:
                sprite = robot_sprite()
                category = "robot"
                attrs = {"color": "amber"}
                pos, scale = (
                    ((352 if night else 432, 230), 1.13)
                    if j == 0
                    else ((564, 258), 0.42)
                )
                label = "巡检机器人" if j == 0 else "远处巡检机器人"
                intent = (
                    "在机库地面中央添加一名琥珀色巡检机器人。"
                    if j == 0
                    else "在远处地坪右侧添加一名小型巡检机器人。"
                )
            case = save_layer_case(
                base,
                folder,
                f"game-{group}-{j + 1:02d}",
                f"{title} · {label}",
                intent,
                split,
                group,
                source,
                sprite,
                pos,
                scale,
                category,
                attrs,
                "procedural_game",
                credit,
            )
            if i == 0 and j == 0:
                case["featured"] = True
            cases.append(case)
        if i in (0, 3):
            sprite = car_sprite() if race else robot_sprite()
            category = "vehicle" if race else "robot"
            kind = "橙色跑车" if race else "巡检机器人"
            intent = (
                f"在画面远处左右两侧各添加一辆{kind}。"
                if race
                else "在画面远处左右两侧各添加一名巡检机器人。"
            )
            cases.append(
                save_layer_case(
                    base,
                    folder,
                    f"game-{group}-04",
                    f"{title} · 双目标",
                    intent,
                    split,
                    group,
                    source,
                    sprite,
                    (385, 280),
                    0.34,
                    category,
                    {"color": "orange" if race else "amber"},
                    "procedural_game",
                    credit,
                    extra_placements=[((578, 267), 0.29)],
                )
            )
    return cases


def cached_public(folder, do_fetch):
    metadata = folder / "public-sources.json"
    if not do_fetch:
        if not metadata.is_file():
            raise ValueError(
                "Run --fetch once, or restore the bundled datasets from the repository."
            )
        return json.loads(metadata.read_text(encoding="utf-8"))

    def collect(args):
        split, index, img_id, title = args
        q = urlencode(
            {
                "dataset": "osunlp/MagicBrush",
                "config": "default",
                "split": split,
                "offset": index,
                "length": 1,
            }
        )
        obj = json.loads(fetch("https://datasets-server.huggingface.co/rows?" + q))[
            "rows"
        ][0]["row"]
        if obj["img_id"] != img_id or obj["turn_index"] != 1:
            raise ValueError(f"Unexpected source row {split}/{index}")
        ident = f"mb-{split}-{img_id}"
        directory = folder / ident
        directory.mkdir(exist_ok=True)
        paths = {}
        raw_sizes = {}
        raw_hashes = {}
        source_size = None
        for key, field in [
            ("before", "source_img"),
            ("after", "target_img"),
            ("mask", "mask_img"),
        ]:
            url = obj[field]["src"]
            if MAGIC_REV not in url:
                raise ValueError("MagicBrush revision changed")
            data = fetch(url)
            raw_hashes[key] = hashlib.sha256(data).hexdigest()
            with Image.open(BytesIO(data)) as raw:
                raw_sizes[key] = list(raw.size)
                if key == "before":
                    source_size = raw.size
                if source_size[0] * raw.height != source_size[1] * raw.width:
                    raise ValueError(f"Unexpected aspect ratio {ident} {key}")
                if key == "mask":
                    p = directory / "allowed.png"
                    img = raw.convert("L").point(lambda v: 255 if v >= 128 else 0)
                    png(p, img.resize(source_size, Image.Resampling.NEAREST))
                else:
                    img = raw.convert("RGB")
                    p = directory / (key + ".png")
                    png(p, img.resize(source_size, Image.Resampling.LANCZOS))
            paths[key] = p.relative_to(folder).as_posix()
            paths[key + "_sha256"] = sha(p)
        return {
            "id": ident,
            "title": title,
            "instruction": obj["instruction"],
            "group": "public",
            "split": split,
            "scene_group": "coco-" + img_id,
            "source_kind": "public_reference",
            "source": "MagicBrush",
            "width": source_size[0],
            "height": source_size[1],
            **paths,
            "objects": [],
            "target_ids": [],
            "has_object_reference": False,
            "mask_evidence": "upstream_edit_region",
            "operation": "instruction_edit",
            "source_url": f"{MAGIC}/viewer/default/{split}?row={index}",
            "license": "CC-BY-4.0 (dataset)",
            "license_url": CC + "by/4.0/",
            "attribution": "Kai Zhang and the MagicBrush authors; original MS COCO image "
            + img_id
            + ".",
            "coco_id": img_id,
            "upstream_split": split,
            "upstream_row": index,
            "turn_index": 1,
            "dataset_revision": MAGIC_REV,
            "retrieved_on": date.today().isoformat(),
            "upstream_asset_sizes": raw_sizes,
            "upstream_asset_sha256": raw_hashes,
        }

    requests = [
        (split, n, id_, title)
        for split, rows in PUBLIC_ROWS.items()
        for n, id_, title in rows
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        cases = list(pool.map(collect, requests))
    metadata.write_text(
        json.dumps(cases, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return cases


def make_stk_case(folder, do_fetch):
    original = folder / "sources" / "stk-track-8.png"
    if do_fetch or not original.exists():
        if not do_fetch:
            raise ValueError(
                "Missing bundled STK screenshot. Restore it or run --fetch."
            )
        original.parent.mkdir(exist_ok=True)
        original.write_bytes(fetch(SCREENSHOT))
    if sha(original) != SCREENSHOT_SHA:
        raise ValueError(
            "The upstream screenshot changed; review the new revision before rebuilding."
        )
    base = Image.open(original).convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)
    path = folder / "scenes" / "desert.png"
    png(path, base)
    credit = {
        "source": "SuperTuxKart",
        "license": "CC-BY-SA-4.0",
        "license_url": CC + "by-sa/4.0/",
        "source_url": SCREENSHOT_PAGE,
        "attribution": "SuperTuxKart contributors. Resized to 960×540 and added an energy HUD. Adaptation CC BY-SA 4.0.",
        "original_sha256": SCREENSHOT_SHA,
        "retrieved_on": "2026-12-02",
    }
    return save_layer_case(
        base,
        folder,
        "game-desert-01",
        "沙漠赛道 · 能量表",
        "在画面左上角添加 80% 能量表，保留原有赛道和赛车。",
        "test",
        "stk-desert",
        path,
        hud_sprite(80),
        (48, 38),
        1,
        "hud",
        {"resource": "energy", "value": 80, "maximum": 100},
        "game_screenshot_composite",
        credit,
    )


def make_luanti_case(folder, do_fetch):
    original = folder / "sources" / "luanti-lake.jpg"
    if do_fetch or not original.exists():
        if not do_fetch:
            raise ValueError(
                "Missing bundled Luanti source. Restore it or run --fetch."
            )
        original.parent.mkdir(exist_ok=True)
        original.write_bytes(fetch(LUANTI_IMAGE))
    if sha(original) != LUANTI_SHA:
        raise ValueError("Luanti source checksum mismatch.")
    with Image.open(original) as raw:
        base = raw.convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)
    path = folder / "scenes" / "lake.png"
    png(path, base)
    credit = {
        "source": "Luanti",
        "license": "CC-BY-SA-3.0",
        "license_url": CC + "by-sa/3.0/",
        "source_url": LUANTI_PAGE,
        "attribution": "Luanti website, Hugo Locurcio, rubenwardy and contributors. Resized and composited an energy HUD. Adaptation CC BY-SA 3.0.",
        "original_sha256": LUANTI_SHA,
        "retrieved_on": "2026-12-02",
    }
    return save_layer_case(
        base,
        folder,
        "game-lake-01",
        "像素湖畔 · 能量表",
        "在湖面画面的右上角添加显示 90% 的绿色能量表。",
        "dev",
        "luanti-lake",
        path,
        hud_sprite(90),
        (734, 42),
        1,
        "hud",
        {"resource": "energy", "value": 90, "maximum": 100},
        "game_screenshot_composite",
        credit,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="refresh the 8 public pairs and 2 source screenshots",
    )
    args = parser.parse_args()
    # Stage a complete release before changing the manifest. Bundled media permit offline rebuilds.
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        if not args.fetch and (ROOT / "public-sources.json").exists():
            shutil.copy2(ROOT / "public-sources.json", staging)
            shutil.copytree(ROOT / "sources", staging / "sources")
            for c in json.loads(
                (staging / "public-sources.json").read_text(encoding="utf-8")
            ):
                shutil.copytree(ROOT / c["id"], staging / c["id"])
        public = cached_public(staging, args.fetch)
        cases = (
            game_cases(staging)
            + [
                make_stk_case(staging, args.fetch),
                make_luanti_case(staging, args.fetch),
            ]
            + public
        )
        for case in cases:
            for field in ("before", "after", "mask"):
                if sha(staging / case[field]) != case[field + "_sha256"]:
                    raise ValueError(f"Digest mismatch: {case['id']} {field}")
        shutil.copytree(staging, ROOT, dirs_exist_ok=True)
        manifest = ROOT / "pairs.json"
        tmp_manifest = manifest.with_suffix(".tmp")
        tmp_manifest.write_text(
            json.dumps({"version": 1, "cases": cases}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        tmp_manifest.replace(manifest)
    print(f"Packaged {len(cases)} pairs ({len(public)} public references).")


if __name__ == "__main__":
    main()
