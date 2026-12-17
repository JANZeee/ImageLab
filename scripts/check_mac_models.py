"""Check the published ImageLab 0.18.5 model packs against a generated test clip.

Run from the checkout with the project dependencies and OCR extra:
python -IB scripts/check_mac_models.py --packs-dir /path/to/release/assets
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import time
from unittest.mock import patch
from zipfile import ZipFile


# Release archives are verified by Model Manager before any model is loaded.
PACKS = {
    "people": "3f41c9bbd4bdacf3e39f6187cc4caa55ce91d34576c7dcac08f9188bc650fb01",
    "ocr": "0c0654c01541bb52c70cc566ac583f2249e1e20fd3913246e6ca70f632f436a0",
    "depth": "3e09cf5a222d2aeebd089993ad609e3510be4245b33ab260f3567213b8a58d49",
}
SIZE = (640, 360)
FRAMES = 3


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def operation(action, **fields):
    from game_edit import model_manager

    state = model_manager.submit(dict(action=action, revision=model_manager.snapshot()["revision"], **fields))
    deadline = time.monotonic() + 300
    while state["job"]["state"] == "running":
        require(time.monotonic() < deadline, f"Model Manager timeout during {action}")
        time.sleep(.2)
        state = model_manager.snapshot()
    return state["job"]


def install(packs, skip_segmentation):
    from game_edit import model_manager

    require(all(m["status"] == "missing" for m in model_manager.snapshot()["models"]),
            "Expected an empty model cache")
    features = list(PACKS)
    for role, checksum in PACKS.items():
        archive = packs / f"ImageLab-0.18.5-{role}.zip"
        require(archive.is_file(), f"Missing {archive.name}")
        job = operation("import", path=str(archive), sha256=checksum)
        require(job["state"] == "succeeded", f"{role} import failed: {job.get('error')}")
        print("Verified archive and imported", archive.name, flush=True)
    if skip_segmentation:
        print("SKIP segmentation (offline check requested)", flush=True)
    else:
        print("Requesting the separate upstream MaskFormer model", flush=True)
        job = operation("install", role="segmentation")
        if job["state"] == "succeeded":
            features.append("segmentation")
        else:
            print("::warning::SKIP segmentation: upstream model unavailable.", job.get("error"), flush=True)
    job = operation("verify", role="all")
    require(job["state"] == "succeeded", f"Model verification failed: {job.get('error')}")
    ready = {m["id"] for m in model_manager.snapshot()["models"] if m["status"] == "ready"}
    require(ready == set(features), f"Unexpected installed roles: {ready}")
    return features


def synthetic_clip(path):
    """A moving marker and a fixed high-contrast counter. No user data or people."""
    import imageio_ffmpeg as ff
    from PIL import Image, ImageDraw, ImageFont

    writer = ff.write_frames(str(path), SIZE, fps=6, codec="libx264", macro_block_size=1)
    font = ImageFont.load_default(size=64)
    writer.send(None)
    try:
        for i in range(FRAMES):
            image = Image.new("RGB", SIZE, "#15263B")
            draw = ImageDraw.Draw(image)
            draw.polygon([(248, 118), (392, 118), (610, 359), (30, 359)], fill="#486680")
            draw.ellipse((68 + 21*i, 252, 108 + 21*i, 292), fill="#E5AB33")
            draw.text((34, 20), "128", font=font, fill="white")
            writer.send(image.tobytes())
    finally:
        writer.close()


def verify_export(bundle, sha, features):
    import numpy as np
    from PIL import Image

    with ZipFile(bundle) as z:
        require(z.testzip() is None, "Corrupt export ZIP")
        manifest = json.loads(z.read("manifest.json"))
        require(manifest["frames"] == FRAMES and manifest["features"] == features, "Wrong frame count or layers")
        require(manifest["video_sha256"] == sha == hashlib.sha256(z.read("clip.mp4")).hexdigest(),
                "Exported video does not match the source")
        require(not manifest["ocr_missing"] and "PP-OCR" in manifest["ocr_engine"], "Missing local OCR")
        if os.name != "nt":
            require(manifest["ocr_engine"] == "PP-OCR", "Unexpected system OCR in this export")
        providers = manifest["providers"]
        expected = (set(features) - {"ocr"}) | {"ocr_detect", "ocr_read"}
        require(all(providers.get(k) == "CPUExecutionProvider" for k in expected),
                f"Missing CPU inference: {providers}")
        hits = 0
        for i in range(FRAMES):
            prefix = f"frames/{i:04d}/"
            row = json.loads(z.read(prefix + "labels.json"))
            with Image.open(io.BytesIO(z.read(prefix + "rgb.png"))) as rgb:
                require(rgb.size == SIZE and row["rgb_sha256"] == hashlib.sha256(rgb.tobytes()).hexdigest(),
                        f"RGB and labels differ at frame {i}")
            depth = np.load(io.BytesIO(z.read(prefix + "depth.npy")), allow_pickle=False)
            require(depth.shape == SIZE[::-1] and np.isfinite(depth).all() and np.ptp(depth) > 0,
                    f"Invalid depth at frame {i}")
            if "segmentation" in features:
                for name in ("semantic.png", "instances.png"):
                    with Image.open(io.BytesIO(z.read(prefix + name))) as mask:
                        require(mask.size == SIZE, f"Wrong {name} dimensions at frame {i}")
                        mask.load()
            for target in row["people"] + row["ocr"]:
                x, y, r, b = target["bbox_xyxy"]
                require(0 <= x < r <= SIZE[0] and 0 <= y < b <= SIZE[1], f"Invalid box at frame {i}")
            hits += any(w["text"] == "128" and w["bbox_xyxy"][0] < 100 and w["bbox_xyxy"][1] < 100
                        for w in row["ocr"])
        require(hits >= 2, f"Expected the 128 counter in at least two frames, found {hits}")
        print(json.dumps(dict(frames=FRAMES, counter_matches=hits, providers=providers, features=features,
                              people=manifest["people"], ocr=manifest["ocr"], export="verified")), flush=True)


def check_people():
    """Spot-check both people in the public workbench screenshot, at different scales."""
    from game_edit.people_detector import detect_people

    fixture = Path(__file__).resolve().parents[1] / "docs/images/workbench.webp"
    if not fixture.is_file():
        print("SKIP positive people test: no workbench screenshot in this checkout")
        return
    boxes = [row["bbox_xyxy"] for row in detect_people(fixture.read_bytes())]

    def iou(a, b):
        dx = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        dy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - dx * dy
        return dx * dy / union

    anchors = [(455, 371, 680, 691), (962, 387, 1022, 482)]
    overlaps = [max((iou(a, b) for b in boxes), default=0) for a in anchors]
    require(min(overlaps) > .65, "Missing or displaced foreground or distant person")
    print("PASS people:", boxes, "approximate IoU:", [round(x, 3) for x in overlaps], flush=True)


def check(root, args):
    import onnxruntime as ort
    from game_edit import __version__, video_annotations, video_frames

    ort.set_default_logger_severity(3)
    print("ImageLab", __version__, platform.system(), platform.machine(), "ONNX Runtime", ort.__version__, flush=True)
    features = install(args.packs_dir, args.skip_segmentation)
    check_people()
    clip = root / "clip.mp4"
    synthetic_clip(clip)
    sha = hashlib.sha256(clip.read_bytes()).hexdigest()
    work, output = root / "frames", root / "export"
    output.mkdir()
    meta = video_frames.analyze(clip, work, lambda *_: None, features)
    video_annotations.export(clip, work, output, sha, meta, lambda *_: None)
    verify_export(output / "annotations.zip", sha, features)


def main():
    # Isolated mode (-I) omits the checkout even if all dependencies are installed.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packs-dir", type=Path, required=True)
    parser.add_argument("--skip-segmentation", action="store_true", help="Do not contact the upstream model host.")
    args = parser.parse_args()
    args.packs_dir = args.packs_dir.expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix="ImageLab models ") as tmp:
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP", "SSL_CERT_FILE", "SSL_CERT_DIR",
        }}
        env.update(HOME=tmp, USERPROFILE=tmp, LOCALAPPDATA=tmp, XDG_CACHE_HOME=tmp,
                   RAZERIMAGELAB_SETTINGS_DIR=str(Path(tmp) / "settings"),
                   RAZERIMAGELAB_DATA_DIR=tmp, RAZERIMAGELAB_DEFAULT_OCR="ppocr", IMAGELAB_DEVICE="cpu")
        if sys.platform == "darwin" and "SSL_CERT_FILE" not in env:
            import certifi
            env["SSL_CERT_FILE"] = certifi.where()
        with patch.dict(os.environ, env, clear=True):
            check(Path(tmp), args)


if __name__ == "__main__":
    main()
