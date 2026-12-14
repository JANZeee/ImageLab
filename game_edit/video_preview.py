"""Render a synchronized RGB / detections / relative depth / segmentation preview."""
import colorsys
import subprocess
from contextlib import contextmanager
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

WHITE, GREEN, CYAN = "#f4f7f5", "#77ff65", "#48e1ff"
TILE = (960, 540)
SIZE = (1968, 1216)


@lru_cache
def _font(size):
    for name in ("segoeuib.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def palette():
    colors = [tuple(round(v*255) for v in colorsys.hsv_to_rgb((i*.618) % 1, .58, .9)) for i in range(256)]
    colors[0] = (12, 18, 23)
    colors[1] = (255, 115, 87)
    return np.array(colors, np.uint8)


def _tile(canvas, image, pos, method=Image.Resampling.BILINEAR):
    frame = image.copy()
    frame.thumbnail(TILE, method)
    canvas.paste(frame, (pos[0]+(TILE[0]-frame.width)//2, pos[1]+(TILE[1]-frame.height)//2))


def draw(rgb, row, depth, semantic, scale, colors, count):
    canvas = Image.new("RGB", SIZE, "#0e1416")
    d = ImageDraw.Draw(canvas)
    for x, y, i, label in [(16, 30, 1, "Original"), (992, 30, 2, "Dynamic labels"),
                            (16, 628, 3, "Relative depth"), (992, 628, 4, "Semantic segmentation")]:
        d.text((x, y), f"{i:02d}", fill=GREEN, font=_font(20), anchor="lm")
        d.text((x+46, y), label, fill=WHITE, font=_font(25), anchor="lm")
    d.text((940, 30), f"{row['time_s']:.2f} s      {row['index']+1:03d} / {count:03d}",
           font=_font(20), fill=WHITE, anchor="rm")
    d.text((1766, 30), f"People   {len(row['people'])}", fill=GREEN, font=_font(20), anchor="rm")
    d.text((1948, 30), f"OCR   {len(row['ocr'])}" if row["ocr_available"] else "OCR offline",
           fill=CYAN, font=_font(20), anchor="rm")
    d.text((972, 628), "Brighter is closer", fill="#c4cfcd", font=_font(19), anchor="rm")
    d.text((1948, 628), "Person", fill=tuple(colors[1]), font=_font(20), anchor="rm")
    marked = rgb.copy()
    brush = ImageDraw.Draw(marked)
    for p in row["people"]:
        x, y, r, b = p["bbox_xyxy"]
        brush.rectangle((x, y, r-1, b-1), outline="#082316", width=5)
        brush.rectangle((x, y, r-1, b-1), outline=GREEN, width=3)
        label = f"P{p['track_id']}"
        width = round(brush.textlength(label, font=_font(19)))+12
        left = min(rgb.width-width, r+4) if r+width+4 < rgb.width else x
        top = min(y, rgb.height-27)
        brush.rounded_rectangle((left, top, left+width, top+26), radius=4, fill=GREEN)
        brush.text((left+6, top+13), label, font=_font(19), fill="#05240e", anchor="lm")
    for word in row["ocr"]:
        x, y, r, b = word["bbox_xyxy"]
        brush.rectangle((x-3, y-3, r+2, b+2), outline="#052530", width=4)
        brush.rectangle((x-3, y-3, r+2, b+2), outline=CYAN, width=2)
    lo, hi = scale
    gray = np.clip((depth-lo)/max(hi-lo, 1e-6), 0, 1)**.75
    _tile(canvas, rgb, (16, 58))
    _tile(canvas, marked, (992, 58))
    _tile(canvas, Image.fromarray((gray*255).astype(np.uint8)), (16, 656))
    _tile(canvas, Image.fromarray(colors[semantic]), (992, 656), Image.Resampling.NEAREST)
    d.rectangle((16,1204,1952,1207), fill="#2c3939")
    d.rectangle((16,1204,16+round(1936*(row["index"]+1)/count),1207), fill=GREEN)
    return canvas


@contextmanager
def encoder(src, target, fps):
    import imageio_ffmpeg as ff
    cmd = [ff.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "rgb24",
           "-video_size", f"{SIZE[0]}x{SIZE[1]}", "-framerate", str(fps), "-i", "pipe:0", "-i", str(src),
           "-map", "0:v:0", "-map", "1:a:0?", "-c:a", "aac", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "17", "-threads", "4", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        try:
            yield proc.stdin
        finally:
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError("Video encoding failed")


@contextmanager
def decode(src, size):
    """Read the second pass in native dimensions and close both pipe ends on EOF."""
    import imageio_ffmpeg as ff
    cmd = [ff.get_ffmpeg_exe(), "-v", "error", "-i", str(src), "-map", "0:v:0",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    nbytes = size[0]*size[1]*3
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        try:
            yield iter(lambda: proc.stdout.read(nbytes), b"")
        finally:
            proc.stdout.close()
        if proc.wait():
            raise RuntimeError("Video decoding failed")
