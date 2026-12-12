"""Render before/after screenshots and their exported annotation overlays."""
import argparse
import json
import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont, ImageOps

from audit_batch import STAGES, require, valid_box
from game_edit.catalog import digest

BACKGROUND, CARD, BORDER, INK, MUTED = "#0e1210", "#191e1b", "#343c37", "#f1f4f2", "#b2bdb8"
OCR, HUD, PLAYER = "#59dfff", "#ffd765", "#78ef61"
EDGE, GAP, PAD, HEADER = 36, 28, 18, 270
TILE_WIDTH, TILE_HEIGHT, CHANNEL, CARD_HEIGHT = 696, 392, 16, 994
CARD_WIDTH = PAD * 2 + CHANNEL + TILE_WIDTH * 2


@lru_cache
def font(size, bold=False):
    fonts = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
    path = fonts / ("msyhbd.ttc" if bold else "msyh.ttc")
    return ImageFont.truetype(str(path), size) if path.is_file() else ImageFont.load_default(size=size)


def outline(draw, box, color, width):
    x, y, right, bottom = box
    draw.rectangle((x, y, right - 1, bottom - 1), outline=color, width=width)


def corners(draw, box):
    x, y, right, bottom = box
    r, b = right - 1, bottom - 1
    horiz, vert = (r-x)//4, (b-y)//3
    for px, py, dx, dy in ((x, y, 1, 1), (r, y, -1, 1), (x, b, 1, -1), (r, b, -1, -1)):
        draw.line((px+dx*horiz, py, px, py, px, py+dy*vert), fill=HUD, width=3)


def render_frame(package, slug, stage, output):
    path = f"games/{slug}/{stage}"
    rgb = package.read(path + ".png")
    with ZipFile(BytesIO(package.read(path + ".zip"))) as frame:
        manifest = json.loads(frame.read("manifest.json"))
        require(digest(rgb) == manifest["image_sha256"] and frame.read("image.png") == rgb,
                f"Annotation pack does not match {path}.")
        ocr = json.loads(frame.read("ocr.json"))
        players = json.loads(frame.read("players.json"))
        require(players["image_sha256"] == manifest["image_sha256"], f"Mismatched player labels for {path}.")

    with Image.open(BytesIO(rgb)) as image:
        original = image.convert("RGB")
    annotated = original.copy()
    draw = ImageDraw.Draw(annotated)
    words, numbers = ocr["words"], ocr["verified_hud_numbers"]
    objects = [row for row in players["objects"] if row["status"] == "supported" and row["category"] == "player"]
    for item in words + numbers + objects:
        require(valid_box(item["bbox_xyxy"], *original.size), f"Invalid label box in {path}.")
    for item in words:
        outline(draw, item["bbox_xyxy"], OCR, 2)
    for item in numbers:
        corners(draw, item["bbox_xyxy"])
    for index, item in enumerate(objects, 1):
        box = item["bbox_xyxy"]
        outline(draw, box, PLAYER, 3)
        tag = f"Player {index}"
        w = int(draw.textlength(tag, font=font(15, True))) + 10
        tx, ty = min(box[0], original.width-w), max(0, box[1]-24)
        draw.rectangle((tx, ty, tx+w, ty+22), fill="#152d18")
        draw.text((tx+5, ty+1), tag, fill=PLAYER, font=font(15, True))
    overlay_path = output / "annotations" / slug / (stage + ".png")
    overlay_path.parent.mkdir(parents=True, exist_ok=True)
    annotated.save(overlay_path)
    counts = f"OCR {len(words)}  ·  HUD {len(numbers)}  ·  Players {len(objects)}"
    return original, annotated, counts


def panel(sheet, draw, image, x, y):
    scaled = ImageOps.contain(image, (TILE_WIDTH, TILE_HEIGHT), Image.Resampling.LANCZOS)
    draw.rectangle((x, y, x+TILE_WIDTH-1, y+TILE_HEIGHT-1), fill=BACKGROUND)
    sheet.paste(scaled, (x+(TILE_WIDTH-scaled.width)//2, y+(TILE_HEIGHT-scaled.height)//2))
    draw.rectangle((x, y, x+TILE_WIDTH-1, y+TILE_HEIGHT-1), outline=BORDER)


def render_card(package, sheet, draw, game, output, x, y):
    draw.rounded_rectangle((x, y, x+CARD_WIDTH-1, y+CARD_HEIGHT-1), radius=23, fill=CARD, outline=BORDER, width=2)
    draw.text((x+PAD, y+12), game["game"], fill=INK, font=font(37, True))
    edit = f"{game['target'][0].upper() + game['target'][1:]}  {game['before']} → {game['after']}"
    draw.text((x+PAD, y+64), edit, fill=PLAYER, font=font(25))
    for index, stage in enumerate(STAGES):
        original, annotated, counts = render_frame(package, game["id"], stage, output)
        sx = x + PAD + index * (TILE_WIDTH+CHANNEL)
        kind = stage.title()
        draw.text((sx, y+106), f"{kind} image", fill=INK, font=font(25, True))
        panel(sheet, draw, original, sx, y+143)
        draw.text((sx, y+550), f"{kind} · Annotations", fill=INK, font=font(25, True))
        x_count = sx+TILE_WIDTH-draw.textlength(counts, font=font(19))
        draw.text((x_count, y+555), counts, fill=MUTED, font=font(19))
        panel(sheet, draw, annotated, sx, y+584)


def render(archive, output):
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as package:
        plan = json.loads(package.read("prompts.json"))
        require(bool(plan), "The batch has no prompt cases.")
        columns = min(len(plan), 3)
        rows = (len(plan)+columns-1)//columns
        width = 2*EDGE + columns*CARD_WIDTH + (columns-1)*GAP
        height = HEADER + rows*CARD_HEIGHT + (rows-1)*GAP + EDGE + 12
        sheet = Image.new("RGB", (width, height), BACKGROUND)
        draw = ImageDraw.Draw(sheet)
        fictional = all(game.get("fictional") for game in plan)
        title = "Fictional Game Generation, Editing & Annotation" if fictional else "Game Scene Generation, Editing & Annotation"
        subtitle = f"{len(plan)} {'fictional ' if fictional else ''}games  ·  {len(plan)*2} images and their annotation overlays"
        model = json.loads(package.read("models.json")).get("generation") if "models.json" in package.namelist() else None
        brand = "RAZERImageLab"
        if model and model.startswith("gemini-nano-banana-"):
            brand += "  /  Nano Banana " + model.removeprefix("gemini-nano-banana-")
        draw.text((EDGE, 32), brand, fill=PLAYER, font=font(31, True))
        draw.text((EDGE, 77), title, fill=INK, font=font(62, True))
        draw.text((EDGE+3, 173), subtitle, fill=MUTED, font=font(32))
        legend_x, legend_y = (width-EDGE-1140, 175) if columns >= 2 else (EDGE, 212)
        for color, label in ((OCR, "OCR text"), (HUD, "Verified HUD"), (PLAYER, "Player")):
            draw.rounded_rectangle((legend_x, legend_y+9, legend_x+39, legend_y+33), radius=5, outline=color, width=4)
            draw.text((legend_x+56, legend_y), label, fill=INK, font=font(29))
            legend_x += 295
        draw.line((EDGE, HEADER-12, width-EDGE, HEADER-12), fill=BORDER, width=2)
        for index, game in enumerate(plan):
            row, column = divmod(index, columns)
            row_count = min(columns, len(plan) - row*columns)
            offset = (columns-row_count)*(CARD_WIDTH+GAP)//2
            x, y = EDGE+offset+column*(CARD_WIDTH+GAP), HEADER+row*(CARD_HEIGHT+GAP)
            render_card(package, sheet, draw, game, output, x, y)

    sheet.save(output / "RAZERImageLab-Final-Results-EN.jpg", quality=94, subsampling=0, optimize=True)
    sheet.thumbnail((1540, 2300), Image.Resampling.LANCZOS)
    sheet.save(output / "RAZERImageLab-Results-Preview-EN.jpg", quality=91, optimize=True)
    print(f"{len(plan)} pairs, {len(plan)*2} annotation overlays, {width} × {height}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.archive, args.output)
