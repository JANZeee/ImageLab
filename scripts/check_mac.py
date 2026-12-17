"""Offline workbench smoke check. No access to the user's tasks or API credentials."""

import hashlib
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
import urllib.request
import zipfile


def check():
    import cv2
    import imageio_ffmpeg
    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    from game_edit import __version__, annotation_policy, human_review, resource_scheduler
    from game_edit.catalog import Catalog, default_dataset
    from game_edit.desktop import open_server

    if "CPUExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("ONNX Runtime CPU provider unavailable")
    print("ImageLab", __version__, platform.system(), platform.machine(), "Python", platform.python_version())
    print("ONNX", ort.__version__, ort.get_available_providers(), "OpenCV", cv2.__version__)
    if sys.platform == "darwin":
        from game_edit.macos_keychain import _frameworks
        _frameworks()  # Resolve symbols without reading or writing a key.
        if not resource_scheduler._darwin_system()[3]:
            raise RuntimeError("Unable to read system memory")
    with tempfile.TemporaryDirectory(prefix="ImageLab check ") as folder:
        root = Path(folder)
        env = {k: v for k, v in os.environ.items() if k in {
            "PATH", "HOME", "SystemRoot", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP", "IMAGEIO_FFMPEG_EXE"
        }}
        env.update(RAZERIMAGELAB_SETTINGS_DIR=str(root / "settings"), RAZERIMAGELAB_DATA_DIR=str(root),
                   XDG_CACHE_HOME=str(root / "cache"), LOCALAPPDATA=folder, RAZERIMAGELAB_DEFAULT_OCR="ppocr")
        with patch.dict(os.environ, env, clear=True):
            clip = root / "clip.mp4"
            exe = imageio_ffmpeg.get_ffmpeg_exe()
            subprocess.run([exe, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=c=green:s=64x64:r=2", "-frames:v", "2", "-c:v", "libx264", str(clip)],
                           check=True, timeout=25)
            if imageio_ffmpeg.count_frames_and_secs(str(clip))[0] != 2:
                raise RuntimeError("Video round trip failed")
            pixels = np.asarray(Image.new("RGB", (4, 4), "red"))
            if cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY).shape != (4, 4):
                raise RuntimeError("OpenCV image conversion failed")
            catalog = Catalog(default_dataset(), root / "runs")
            catalog.runs.mkdir(exist_ok=True)
            server, port = open_server(catalog, 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

                def get(path):
                    with client.open(f"http://127.0.0.1:{port}" + path, timeout=25) as response:
                        return response.read()

                health = json.loads(get("/api/health"))
                config = json.loads(get("/api/config"))
                cases = json.loads(get("/api/cases"))["cases"]
                local = json.loads(get("/api/settings/local-models"))
                if (health["version"] != __version__ or not get("/") or not cases or not config["training_export_available"]
                        or not config["video_generation"]["annotations"] or not config["frame_annotations_available"]
                        or {m["id"] for m in local["models"]} != {"people", "ocr", "depth", "segmentation"}):
                    raise RuntimeError("Workbench startup or feature check failed")
                if sys.platform == "darwin" and "windows" in annotation_policy.available():
                    raise RuntimeError("Windows OCR exposed on macOS")
                cid = "game-apex-01"
                review = human_review.get_review(catalog, cid)
                human_review.save_review(catalog, {
                    "case_id": cid, "base_revision": review["revision"], "status": "approved",
                    "source_digest": review["source_digest"], "after_sha256": review["after_sha256"],
                    "labels": [{"id": row["id"], "action": "keep"} for row in review["labels"]],
                })
                path = "/api/human-review/export.zip?scope=case&format=yolo&case_id=" + cid
                with zipfile.ZipFile(io.BytesIO(get(path))) as archive:
                    sample, = json.loads(archive.read("manifest.json"))["samples"]
                    labels, = [x for x in archive.namelist() if x.startswith("labels/") and x.endswith(".txt")]
                    if (archive.testzip() or not archive.read(labels).strip() or sample["case_id"] != cid
                            or hashlib.sha256(archive.read(sample["image"])).hexdigest() != review["after_sha256"]):
                        raise RuntimeError("Dataset round trip failed")
                print("PASS: video encode/decode, workbench, model registry, dataset ZIP,", len(cases), "examples")
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
    return 0
