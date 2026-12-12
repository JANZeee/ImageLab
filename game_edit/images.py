"""File handling for the single-image editing workflow."""

import os
import tempfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

INPUT_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


def read_source(path: Path) -> tuple[bytes, str]:
    data = path.read_bytes()
    try:
        with Image.open(BytesIO(data), formats=list(INPUT_FORMATS)) as image:
            if getattr(image, "is_animated", False):
                raise ValueError("请从动画中导出需要编辑的单帧图片。")
            image.load()
            return data, INPUT_FORMATS[image.format]
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(
            "无法读取输入图片，请使用有效的 PNG、JPEG 或 WebP 截图。"
        ) from exc


def as_png(data: bytes, *, preserve_png=False) -> bytes:
    """Decode the candidate before publishing it, applying its display orientation."""
    try:
        with Image.open(BytesIO(data), formats=list(INPUT_FORMATS)) as image:
            if getattr(image, "is_animated", False):
                raise ValueError("期望单帧图片。")
            image.load()
            if preserve_png and image.format == "PNG" and image.getexif().get(274, 1) == 1:
                return data
            output = ImageOps.exif_transpose(image)
            if output.mode == "CMYK":
                output = output.convert("RGB")
            png = BytesIO()
            output.save(png, format="PNG")
            return png.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("编辑结果无法解码为有效的单帧图片。") from exc


def compare_pixels(before: bytes, after_png: bytes) -> dict:
    """Compare displayed pixels. A change envelope describes all differences."""
    with Image.open(BytesIO(before)) as left, Image.open(BytesIO(after_png)) as right:
        original = ImageOps.exif_transpose(left).convert("RGBA")
        edited = right.convert("RGBA")
        comparable = original.size == edited.size
        bounds = None
        if comparable:
            bounds = ImageChops.difference(original, edited).getbbox(alpha_only=False)
        return {
            "input_size": list(original.size),
            "output_size": list(edited.size),
            "same_dimensions": comparable,
            "pixels_identical": (bounds is None) if comparable else None,
            "changed_bbox_xyxy": list(bounds) if bounds else None,
        }


def publish_png(data: bytes, target: Path) -> None:
    publish_bytes(data, target)


def publish_bytes(data: bytes, target: Path) -> None:
    """Publish complete bytes without replacing a competing writer."""
    with tempfile.TemporaryDirectory(dir=target.parent) as temporary_dir:
        temporary_path = Path(temporary_dir) / "output"
        temporary_path.write_bytes(data)
        # On Windows rename fails when the target exists. On POSIX link provides
        # the same atomic no-overwrite behavior for a completed temporary file.
        if os.name == "nt":
            temporary_path.rename(target)
        else:
            os.link(temporary_path, target)
