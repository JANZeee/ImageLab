"""Optional offline text-to-image through pinned Windows stable-diffusion.cpp binaries."""

import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
import threading
import zipfile
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image

from .model_cache import cached_file, verified_identity


MODEL = "stable-diffusion-v1-5-pruned-emaonly-Q4_0"
SIZE = "768x512"
STEPS = 20
SAMPLER = "dpm++2m"
# With this Q4_0 checkpoint an empty negative branch can collapse a detailed
# scene into solid shapes. Keep conditioning separate from the user's prompt.
_SCENE_NEGATIVE = "color blocks, abstract, blurry, low detail, unfinished, empty, blank, flat colors"
_STYLIZED_NEGATIVE = "blurry, unfinished, compression artifacts"
_FLAT_STYLES = (
    "abstract", "minimalist", "flat color", "flat design", "flat art", "flat shading",
    "color block", "pixel art", "empty", "blank", "low detail", "抽象", "极简", "扁平",
    "色块", "纯色", "像素风", "像素画", "空白", "低细节",
)
RUNTIME = "95bb623"
RUNTIME_SHA = "0cd1da6fd75e941f0b7475a626b6dbd194a43f8509fee5faed23fc6faba4c21d"
RUNTIME_URL = ("https://github.com/leejet/stable-diffusion.cpp/releases/download/"
               f"master-1173-{RUNTIME}/sd-master-{RUNTIME}-bin-win-vulkan-x64.zip")
MODEL_SHA = "b8944e9fe0b69b36ae1b5bb0185b3a7b8ef14347fe0fa9af6c64c4829022261f"
MODEL_URL = ("https://huggingface.co/second-state/stable-diffusion-v1-5-GGUF/resolve/"
             f"031b5f5df991f511b3f5fa8fed6d99048ababb69/{MODEL}.gguf?download=true")
_slot = threading.Lock()


class LocalSceneError(RuntimeError):
    """Local text-to-image could not complete."""


def _supported():
    return os.name == "nt" and platform.machine().lower() in {"amd64", "x86_64"}


def model_home():
    override = os.getenv("RAZERIMAGELAB_SCENE_HOME")
    return Path(override).expanduser().resolve() if override else cached_file(f"scene-generation/{MODEL}.gguf").parent


@lru_cache(maxsize=1)
def _runtime_files():
    path = Path(__file__).with_name("static") / "scene-runtime.json"
    return json.loads(path.read_bytes())


def _runtime_ready(directory):
    return all(verified_identity(directory / name, digest) for name, digest in _runtime_files().items())


def available():
    if not _supported():
        return False
    try:
        root = model_home()
    except (RuntimeError, OSError):
        # Windows service accounts may not have a profile directory.
        return False
    return _runtime_ready(root / f"sdcpp-{RUNTIME}") and bool(verified_identity(root / (MODEL + ".gguf"), MODEL_SHA))


def _download(url, target, digest, size):
    request = Request(url, headers={"User-Agent": "RAZERImageLab model installer"})
    hasher = hashlib.sha256()
    count = 0
    with urlopen(request, timeout=120) as response, target.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > size:
                raise LocalSceneError("Downloaded file exceeds the expected size.")
            output.write(chunk)
            hasher.update(chunk)
    if count != size or hasher.hexdigest() != digest:
        raise LocalSceneError("Download failed its size or SHA-256 check. Run the installer again.")


def prepare():
    """Install only after an explicit user request. Verify before publishing each asset."""
    if not _supported():
        raise LocalSceneError("The bundled local scene installer requires Windows x64.")
    root = model_home()
    root.mkdir(parents=True, exist_ok=True)
    engine = root / f"sdcpp-{RUNTIME}"
    weights = root / (MODEL + ".gguf")
    with tempfile.TemporaryDirectory(dir=root) as staging:
        tmp = Path(staging)
        if not _runtime_ready(engine):
            archive = tmp / "engine.zip"
            print("Downloading stable-diffusion.cpp (31 MB) ...", flush=True)
            _download(RUNTIME_URL, archive, RUNTIME_SHA, 31_164_286)
            with zipfile.ZipFile(archive) as z:
                for name, expected in _runtime_files().items():
                    with z.open(name) as src, (tmp / name).open("wb") as dest:
                        shutil.copyfileobj(src, dest)
                    if not verified_identity(tmp / name, expected):
                        raise LocalSceneError("The downloaded runtime failed verification.")
            engine.mkdir(exist_ok=True)
            for name in _runtime_files():
                (tmp / name).replace(engine / name)
        if not verified_identity(weights, MODEL_SHA):
            print("Downloading Stable Diffusion 1.5 Q4_0 (1.57 GB) ...", flush=True)
            candidate = tmp / "weights.gguf"
            _download(MODEL_URL, candidate, MODEL_SHA, 1_566_768_416)
            candidate.replace(weights)
    print(f"Local scene generator ready: {root}", flush=True)


def clean_native_png(path: Path) -> bytes:
    """Return the native pixels without the CLI recipe or workstation file paths."""
    try:
        with Image.open(path, formats=["PNG"]) as source:
            if source.size != (768, 512) or source.is_animated:
                raise LocalSceneError("本地绘图引擎返回了错误的画面尺寸。")
            source.verify()
        with Image.open(path, formats=["PNG"]) as source:
            source.load()
            # PNG color-key transparency is part of the pixels when displayed.
            pixels = source.convert("RGBA") if "transparency" in source.info else source
            pixels.info.clear()
            result = BytesIO()
            pixels.save(result, format="PNG")
            return result.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise LocalSceneError("本地绘图引擎返回了无法解码的 PNG。") from exc


def generate(prompt: str, *, seed: int) -> bytes:
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        raise ValueError("需要 1 至 8000 字符的场景描述。")
    if type(seed) is not int or not 0 <= seed <= 2_147_483_647:
        raise ValueError("种子须为 0 至 2147483647 的整数。")
    if not available():
        raise LocalSceneError("请先运行 RAZERImageLab --install-scene-model 安装本地生成模型。")
    if not _slot.acquire(blocking=False):
        raise LocalSceneError("本地绘图模型正忙，请等待当前任务完成。")
    root = model_home()
    try:
        with tempfile.TemporaryDirectory(prefix="ril-scene-") as directory:
            work = Path(directory)
            (work / "prompt.txt").write_text(prompt, encoding="utf-8")
            intent = prompt.casefold()
            negative = _STYLIZED_NEGATIVE if any(s in intent for s in _FLAT_STYLES) else _SCENE_NEGATIVE
            output = work / "scene.png"
            command = [
                str(root / f"sdcpp-{RUNTIME}" / "sd-cli.exe"), "-m", str(root / (MODEL + ".gguf")),
                "--prompt-file", str(work / "prompt.txt"), "--negative-prompt", negative, "-o", str(output),
                "-W", "768", "-H", "512", "--steps", str(STEPS), "--cfg-scale", "7",
                "--sampling-method", SAMPLER, "-s", str(seed),
            ]
            try:
                result = subprocess.run(command, cwd=work, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired as exc:
                raise LocalSceneError("本地生成超过五分钟，请检查显存和显卡驱动后重试。") from exc
            if result.returncode or not output.is_file():
                raise LocalSceneError("本地绘图引擎未能生成画面，请检查可用内存、显卡驱动和模型安装。")
            return clean_native_png(output)
    except OSError as exc:
        raise LocalSceneError("本地生成文件无法读写，请检查运行时和可用磁盘空间。") from exc
    finally:
        _slot.release()
