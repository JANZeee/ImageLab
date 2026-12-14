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


def _layout(count):
    if count == 3:
        return (720, 405), 3, (2224, 482)
    return TILE, 2, SIZE if count == 4 else (SIZE[0], 618)


def size_for(features):
    count = (1 + int("ocr" in features or "people" in features)
             + int("depth" in features) + int("segmentation" in features))
    return _layout(count)[2]


def _marked(rgb, row):
    marked = rgb.copy()
    brush = ImageDraw.Draw(marked)
    for p in row.get("people", ()):
        x, y, r, b = p["bbox_xyxy"]
        brush.rectangle((x, y, r-1, b-1), outline="#082316", width=5)
        brush.rectangle((x, y, r-1, b-1), outline=GREEN, width=3)
        label = f"P{p['track_id']}"
        width = round(brush.textlength(label, font=_font(19)))+12
        left = min(rgb.width-width, r+4) if r+width+4 < rgb.width else x
        top = min(y, rgb.height-27)
        brush.rounded_rectangle((left, top, left+width, top+26), radius=4, fill=GREEN)
        brush.text((left+6, top+13), label, font=_font(19), fill="#05240e", anchor="lm")
    for word in row.get("ocr", ()):
        x, y, r, b = word["bbox_xyxy"]
        brush.rectangle((x-3, y-3, r+2, b+2), outline="#052530", width=4)
        brush.rectangle((x-3, y-3, r+2, b+2), outline=CYAN, width=2)
    return marked


def draw(rgb, row, depth, semantic, scale, colors, count):
    panels = [("Original", rgb, f"{row['time_s']:.2f} s      {row['index']+1:03d} / {count:03d}")]
    if "people" in row or "ocr" in row:
        counts = []
        if "people" in row:
            counts.append(f"People   {len(row['people'])}")
        if "ocr" in row:
            counts.append(f"OCR   {len(row['ocr'])}" if row["ocr_available"] else "OCR unavailable")
        panels.append(("Dynamic labels", _marked(rgb, row), "     ".join(counts)))
    if depth is not None:
        lo, hi = scale
        gray = np.clip((depth-lo)/max(hi-lo, 1e-6), 0, 1)**.75
        panels.append(("Relative depth", Image.fromarray((gray*255).astype(np.uint8)), "Brighter is closer"))
    if semantic is not None:
        panels.append(("Semantic segmentation", Image.fromarray(colors[semantic]), ""))

    tile, columns, size = _layout(len(panels))
    canvas = Image.new("RGB", size, "#0e1416")
    d = ImageDraw.Draw(canvas)
    for i, (label, frame, note) in enumerate(panels):
        x = 16 + (i % columns)*(tile[0]+16)
        y = 30 + (i // columns)*(tile[1]+58)
        d.text((x, y), f"{i+1:02d}", fill=GREEN, font=_font(20), anchor="lm")
        d.text((x+46, y), label, fill=WHITE, font=_font(25), anchor="lm")
        d.text((x+tile[0]-4, y), note, fill="#c4cfcd", font=_font(20), anchor="rm")
        method = Image.Resampling.NEAREST if label == "Semantic segmentation" else Image.Resampling.BILINEAR
        if frame is rgb:
            frame = frame.copy()
        frame.thumbnail(tile, method)
        canvas.paste(frame, (x+(tile[0]-frame.width)//2, y+28+(tile[1]-frame.height)//2))
    w, h = size
    d.rectangle((16,h-12,w-16,h-9), fill="#2c3939")
    d.rectangle((16,h-12,16+round((w-32)*(row["index"]+1)/count),h-9), fill=GREEN)
    return canvas


@contextmanager
def encoder(src, target, fps, size=SIZE):
    import imageio_ffmpeg as ff
    cmd = [ff.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "rgb24",
           "-video_size", f"{size[0]}x{size[1]}", "-framerate", str(fps), "-i", "pipe:0", "-i", str(src),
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
