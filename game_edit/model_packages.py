"""Pinned public artifacts. Only the application, never a ZIP, chooses paths and hashes."""
import hashlib
import io
import json
import os
import tempfile
import urllib.request
import zipfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from . import model_cache, settings_store

ROLES = ("people", "ocr", "depth", "segmentation")
OCR_FILES = ("onnx/det_medium.onnx", "onnx/ppocr_rec_batch_en.onnx", "en_dict.txt")
OCR_ROOT = "ppocr-en"
# A pre-existing local conversion, accepted only at the external OCR location.
_LOCAL_REC = "23fdb61f7ec8363fc93bdb108044013966b452ad8b86a83a0b1c9b38921d9e77"


@dataclass(frozen=True)
class Artifact:
    name: str
    size: int
    sha: str
    url: str = ""


def catalog():
    from . import people_detector as people, perception_models as perception

    def hf(spec, size):
        repo, ref, remote, name, sha = spec
        url = f"https://huggingface.co/onnx-community/{repo}/resolve/{ref}/{remote}?download=true"
        return Artifact(name, size, sha, url)

    return {
        "people": ("YOLOX-S · COCO", "2022nov", [
            Artifact(people._FILE, 35858002, people._SHA256, people._URL)]),
        "ocr": ("PP-OCR · English", "v6 medium + v5 EN", [
            Artifact(OCR_FILES[0], 62032837, "eb13b44b25bb36f89528b68720af8a61d9cf381176107f465db1757b65d086e1",
                     "https://huggingface.co/PaddlePaddle/PP-OCRv6_medium_det_onnx/resolve/"
                     "61323801669c338b7891481ec7bac61ce31b576a/inference.onnx"),
            Artifact(OCR_FILES[1], 7848423, "b5f833dfc5d0eb71da397b4efa06ebeee9b431b690a47d6af40d77d8eabc557f",
                     "https://huggingface.co/PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx/resolve/"
                     "3fafbc3b5dcf93dd72add9f48368be8a3a2cd33b/inference.onnx"),
            Artifact(OCR_FILES[2], 1416, "e025a66d31f327ba0c232e03f407ae8d105e1e709e7ccb3f408aa778c24e70d6")]),
        "depth": ("Depth Anything V2 Small", perception.DEPTH[1][:10], [hf(perception.DEPTH, 99060839)]),
        "segmentation": ("MaskFormer · COCO", perception.PANOPTIC[1][:10],
                         [hf(perception.PANOPTIC, 171133720), hf(perception.CLASSES, 6965)]),
    }


def external_ocr():
    location = os.getenv("RAZERIMAGELAB_OCR_MODELS", "").strip()
    if not location:
        try:
            location = (settings_store.directory() / "local-ocr-models.txt").read_text("utf-8-sig").strip()
        except FileNotFoundError:
            pass
    return Path(location) if location else None


def managed_ocr():
    return model_cache.cached_file(OCR_ROOT)


def external(role):
    if role == "ocr":
        return external_ocr()
    if role == "people":
        return model_cache.override_path("PEOPLE_MODEL", "GAME_EDIT_PEOPLE_MODEL")
    return None


def path_for(role, name):
    if role == "ocr":
        return (external_ocr() or managed_ocr()) / name
    if role == "people":
        from .people_detector import builtin_path
        return builtin_path()
    return model_cache.cached_file(name)


def defaults(role):
    name, version, artifacts = catalog()[role]
    if role == "ocr" and (folder := external_ocr()):
        if model_cache.verified_identity(folder / OCR_FILES[1], _LOCAL_REC):
            artifacts[1] = Artifact(OCR_FILES[1], 7868187, _LOCAL_REC)
            version += " · local"
    return name, version, artifacts


def _open(item):
    if item.url:
        return urllib.request.urlopen(item.url, timeout=120)
    # Extracted from the public PP-OCRv5 YAML. Normalize a Windows checkout.
    data = (Path(__file__).parent / "static" / "ppocr-en.txt").read_bytes()
    return io.BytesIO(data.replace(b"\r\n", b"\n"))


def _check_archive(pack):
    names = pack.namelist()
    if len(names) != len(set(names)) or len(names) > 16 or "model-pack.json" not in names:
        raise ValueError("Invalid ImageLab model package.")
    if pack.getinfo("model-pack.json").file_size > 16384:
        raise ValueError("Oversized package manifest.")
    meta = json.loads(pack.read("model-pack.json"))
    roles = meta.get("roles") if isinstance(meta, dict) else None
    if (not isinstance(roles, list) or not 1 <= len(roles) <= len(ROLES)
            or any(role not in ROLES for role in roles) or len(set(roles)) != len(roles)
            or meta.get("schema") != 1):
        raise ValueError("Unsupported model package.")
    expected = {f"models/{role}/{f.name}": f.size for role in roles for f in catalog()[role][2]}
    if set(names) - {"model-pack.json", "LICENSE.txt", "NOTICE.txt"} != set(expected):
        raise ValueError("Unexpected or missing package files.")
    if any(pack.getinfo(key).file_size != size for key, size in expected.items()):
        raise ValueError("Unexpected model size.")
    return roles


def install(roles, progress, archive=None, sha=None):
    """Validate the entire requested set before replacing any file. Never extract paths."""
    from .workflow import publish_path
    with ExitStack() as stack:
        pack = None
        if archive:
            stream = stack.enter_context(archive.open("rb"))
            if sha and hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                raise ValueError("Package SHA-256 mismatch.")
            stream.seek(0)
            pack = stack.enter_context(zipfile.ZipFile(stream))
            roles = _check_archive(pack)
        if any(external(role) for role in roles):
            raise ValueError("An external model path is configured. Register a separate profile instead.")
        tasks = [(role, item, path_for(role, item.name)) for role in roles for item in catalog()[role][2]]
        total = sum(item.size for _, item, _ in tasks)
        progress(0, total)
        pending = []
        done = 0
        for role, item, target in tasks:
            if not pack and model_cache.verified_identity(target, item.sha):
                done += item.size
                progress(done, total)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=target.parent)))
            staged = folder / "model"
            digest = hashlib.sha256()
            with (pack.open(f"models/{role}/{item.name}") if pack else _open(item)) as src, staged.open("wb") as dst:
                while block := src.read(1024 * 1024):
                    if dst.tell() + len(block) > item.size:
                        raise ValueError("Model exceeds the expected size.")
                    dst.write(block)
                    digest.update(block)
                    done += len(block)
                    progress(done, total)
            if staged.stat().st_size != item.size or digest.hexdigest() != item.sha:
                raise ValueError(f"SHA-256 mismatch: {item.name}")
            if not model_cache.verified_identity(target, item.sha):
                pending.append((target, staged))
        replaced = []
        try:
            for target, staged in pending:
                old = staged.with_name("old") if target.is_file() else None
                if old:
                    os.link(target, old)
                publish_path(staged, target, replace=True)
                replaced.append((target, old))
        except OSError:
            for target, old in reversed(replaced):
                if old:
                    os.replace(old, target)
                else:
                    target.unlink(missing_ok=True)
            raise
