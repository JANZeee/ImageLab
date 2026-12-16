"""Local paired-image catalog and append-only experiment inputs."""

import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageDraw, ImageOps

from . import storage_path
from .images import INPUT_FORMATS, as_png, publish_bytes, read_source
from .workflow import publish_path, write_json

MAX_UPLOAD = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000
SINGLE_FRAME_KINDS = {"screenshot", "generated_scene"}
FRAME_REQUEST = "frame-analysis.pending"


class RevisionConflict(ValueError):
    """The submitted annotation was based on an older revision."""


_IMAGE_FACTS = OrderedDict()
_FACTS_LOCK = threading.Lock()


def _image_fact(raw: bytes, inspect):
    # The key covers the actual bytes, even for files edited in place with their
    # original size and timestamp. Only small derived values stay in memory.
    key = (inspect, digest(raw))
    with _FACTS_LOCK:
        if key in _IMAGE_FACTS:
            _IMAGE_FACTS.move_to_end(key)
            return _IMAGE_FACTS[key]
    value = inspect(BytesIO(raw))
    with _FACTS_LOCK:
        _IMAGE_FACTS[key] = value
        if len(_IMAGE_FACTS) > 512:
            _IMAGE_FACTS.popitem(last=False)
    return value


def default_dataset() -> Path:
    checkout = Path(__file__).resolve().parents[1] / "datasets"
    if (checkout / "pairs.json").is_file():
        return checkout
    return Path(str(files("game_edit_data")))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _display_size(source: BytesIO) -> tuple[int, int]:
    with Image.open(source) as image:
        if image.getexif().get(274, 1) in (5, 6, 7, 8):
            return image.height, image.width
        return image.size


def _visible_pixels(source: BytesIO) -> tuple[tuple[int, int], str]:
    with Image.open(source) as image:
        rgba = ImageOps.exif_transpose(image).convert("RGBA")
    # A fully transparent pixel may encode arbitrary, invisible RGB values.
    transparent = rgba.getchannel("A").point([255] + [0] * 255)
    rgba.paste((0, 0, 0, 0), mask=transparent)
    return rgba.size, digest(rgba.tobytes())


def visible_image_key(source: Path | BytesIO) -> tuple[tuple[int, int], str]:
    raw = source.read_bytes() if isinstance(source, Path) else source.getvalue()
    return _image_fact(raw, _visible_pixels)


def timestamp_title(created_at: str) -> str:
    return datetime.fromisoformat(created_at).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def optional_title(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return clean_text(value, "项目名称", 160)


def case_user_title(case):
    title = case.get("title")
    if "title_source" in case:
        return None if case["title_source"] == "timestamp" else title
    # Older generations stored the first 80 prompt characters as the implicit title.
    prompt = (case.get("generation") or {}).get("prompt")
    if case.get("source_kind") == "generated_scene" and isinstance(prompt, str) and title == prompt.strip()[:80].strip():
        return None
    return title


def clean_text(value, field: str, limit: int = 2000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{field}需要 1–{limit} 个字符。")
    return value.strip()


def upload_png(value: str) -> bytes:
    if not isinstance(value, str):
        raise TypeError("需要图片文件。")
    prefix, _, encoded = value.partition(",")
    if prefix not in {
        "data:image/png;base64",
        "data:image/jpeg;base64",
        "data:image/webp;base64",
    }:
        raise ValueError("支持 PNG、JPEG 和 WebP 图片。")
    if len(encoded) > (MAX_UPLOAD + 2) // 3 * 4:
        raise ValueError("每张图片最多 8 MiB。")
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > MAX_UPLOAD:
        raise ValueError("每张图片最多 8 MiB。")
    try:
        with Image.open(BytesIO(raw), formats=list(INPUT_FORMATS)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("图片最多 1600 万像素。")
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("图片无法解码。") from exc
    return as_png(raw)


@dataclass
class Pair:
    data: dict
    root: Path
    last_revision_on_disk: str | None = None

    def asset(self, role: str) -> Path:
        if role not in {
            "before",
            "after",
            "mask",
            "asset",
            "alpha",
            "shadow",
            "selection",
            "removal_draw",
            "reference",
            "scene_base",
            "people-guide",
        } or not self.data.get(role):
            raise KeyError(role)
        path = (self.root / self.data[role]).resolve()
        if not path.is_relative_to(self.root.resolve()) or not path.is_file():
            raise ValueError("数据清单中有无效的图片路径。")
        return path

    def public(self) -> dict:
        from .removal_restore import restore_target_id

        data = self.data.copy()
        if data.get("source_kind") == "generated_scene" and not case_user_title(data) and data.get("created_at"):
            data["title"] = timestamp_title(data["created_at"])
        _, references = reference_objects(data, "after")
        data["reference_object_ids"] = list(references)
        data.pop("removal_draw", None)
        if target := restore_target_id(data):
            data["restore_target_id"] = target
        w, h = _image_fact(self.asset("before").read_bytes(), _display_size)
        data.update(before_width=w, before_height=h)
        for role in ("before", "after", "mask", "asset", "alpha", "shadow", "reference", "selection"):
            if filename := data.pop(role, None):
                data[f"{role}_url"] = f"/media/{data['id']}/{role}"
                if role in {"before", "after"}:
                    data[f"{role}_extension"] = Path(filename).suffix.lower()
        return data


def reference_objects(parent: dict, frame: str | None) -> tuple[bool, dict]:
    """Eligible saved boxes for this frame. Legacy records may only declare ground_truth."""
    candidates = {"vlm_estimate", "model_detection"}
    if (frame != "after" or parent.get("has_object_reference", parent.get("ground_truth")) is not True
            or parent.get("annotation_source") in candidates):
        return False, {}
    verified = {obj["id"]: obj for obj in parent.get("objects", [])
                if obj.get("source") not in candidates and obj.get("bbox_source") not in candidates}
    return True, _with_visible_owners(verified)


def _with_visible_owners(objects: dict) -> dict:
    while any(obj.get("owner_id") and obj["owner_id"] not in objects for obj in objects.values()):
        objects = {oid: obj for oid, obj in objects.items()
                   if not obj.get("owner_id") or obj["owner_id"] in objects}
    return objects


@dataclass
class EditSource:
    pixels: bytes
    mime: str
    origin: dict
    parent: dict

    def preserved_objects(
        self, mask: Image.Image, required: dict | None = None
    ) -> list[dict]:
        """Carry annotations whose entire box remains visible, including their ownership chain."""
        _, verified = reference_objects(self.parent, self.origin.get("parent_frame"))
        kept = {oid: obj for oid, obj in (required or {}).items() if oid in verified}
        for obj in verified.values():
            if (
                obj["id"] not in kept
                and mask.crop(tuple(obj["bbox_xyxy"])).getbbox() is None
            ):
                kept[obj["id"]] = obj.copy()
        # If an owner is obscured, its old link is no longer verifiable on this frame.
        return list(_with_visible_owners(kept).values())


def _validate_case_id(cid, existing):
    if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", cid) or cid in existing:
        raise ValueError(f"重复或无效的案例 ID：{cid}")


@lru_cache(maxsize=8)
def _manifest_records(raw: bytes) -> dict:
    manifest = json.loads(raw)
    if manifest.get("version") != 1:
        raise ValueError("不支持的数据集版本。")
    rows = {}
    for row in manifest["cases"]:
        cid = row["id"]
        _validate_case_id(cid, rows)
        rows[cid] = row
    return rows


class Catalog:
    def __init__(
        self, dataset: Path, runs: Path, *, root_catalog: "Catalog | None" = None
    ):
        self.dataset = dataset.resolve()
        self.runs = storage_path(runs)
        self.imports = self.runs / "pairs"
        self.labels = self.runs / "labels"
        self.root_catalog = root_catalog
        self._queue = None
        self._queue_lock = threading.Lock()

    @property
    def job_queue(self):
        from .job_queue import JobQueue
        if self.root_catalog is not None:
            return self.root_catalog.job_queue
        with self._queue_lock:
            if self._queue is None:
                self._queue = JobQueue(self.runs)
            return self._queue

    def available_packs(self) -> list[dict]:
        packs = [{"id": "base", "title": "基础配对集"}]
        for manifest in sorted((self.dataset / "packs").glob("*/pairs.json")):
            key = manifest.parent.name
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key) or key == "base":
                continue
            data = json.loads(manifest.read_text(encoding="utf-8"))
            packs.append({"id": key, "title": data.get("title") or key})
        if self.root_catalog is None:
            for manifest in sorted((self.runs / "imported-datasets").glob("data-*/pairs.json")):
                key = manifest.parent.name
                if re.fullmatch(r"data-[0-9a-f]{32}", key) and not (self.dataset/"packs"/key/"pairs.json").exists():
                    packs.append({"id": key, "title": json.loads(manifest.read_bytes())["title"]})
        return packs

    def select_pack(self, key: str) -> "Catalog":
        if key == "base":
            return self
        if not isinstance(key, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9_-]{0,63}", key
        ):
            raise ValueError("无效的数据包 ID。")
        directory = (self.dataset / "packs" / key).resolve()
        if not (directory/"pairs.json").is_file() and re.fullmatch(r"data-[0-9a-f]{32}",key) and self.root_catalog is None:
            imported=self.runs/"imported-datasets"/key
            if (imported/"pairs.json").is_file():
                return Catalog(imported,self.runs/"packs"/key,root_catalog=self)
        if (
            not directory.is_relative_to(self.dataset)
            or not (directory / "pairs.json").is_file()
        ):
            raise ValueError("指定的数据包不存在。")
        return Catalog(directory, self.runs / "packs" / key, root_catalog=self)

    def entries(self, *, include_local: bool = True) -> dict[str, Pair]:
        rows = _manifest_records((self.dataset / "pairs.json").read_bytes())
        result = {cid: Pair(deepcopy(row), self.dataset) for cid, row in rows.items()}
        if include_local:
            for path in sorted(self.imports.glob("local-*/case.json")):
                row = json.loads(path.read_bytes())
                cid = row["id"]
                _validate_case_id(cid, result)
                result[cid] = Pair(row, path.parent)
            for pair in result.values():
                self._apply_label(pair)
        return result

    def _apply_label(self, pair: Pair) -> None:
        latest = max((self.labels / pair.data["id"]).glob("*.json"), default=None)
        if latest is None:
            return
        pair.last_revision_on_disk = latest.stem
        label = json.loads(latest.read_bytes())
        if label["after_sha256"] == digest(pair.asset("after").read_bytes()):
            pair.data.update(
                objects=label["objects"],
                has_object_reference=True,
                target_ids=label.get("target_ids", [obj["id"] for obj in label["objects"]]),
                annotation_source="human_local",
                label_revision=latest.stem,
            )

    def _record(self, cid: str) -> Pair:
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", cid):
            raise KeyError("找不到案例。")
        rows = _manifest_records((self.dataset / "pairs.json").read_bytes())
        if cid.startswith("local-"):
            case_file = self.imports / cid / "case.json"
            if case_file.is_file():
                row = json.loads(case_file.read_bytes())
                if row["id"] == cid:
                    _validate_case_id(cid, rows)
                    return Pair(row, case_file.parent)
        if cid in rows:
            return Pair(deepcopy(rows[cid]), self.dataset)
        # Older or manually organized imports may have a different folder name.
        for path in self.imports.glob("local-*/case.json"):
            row = json.loads(path.read_bytes())
            if row["id"] == cid:
                return Pair(row, path.parent)
        raise KeyError("找不到案例。")

    def media_path(self, cid: str, role: str) -> Path:
        return self._record(cid).asset(role)

    def get(self, cid: str) -> Pair:
        pair = self._record(cid)
        self._apply_label(pair)
        return pair

    def save(
        self,
        before: bytes,
        after: bytes,
        metadata: dict,
        mask: bytes | None = None,
        *,
        allow_resize: bool = False,
        attachments: dict[str, bytes] | None = None,
        case_id: str | None = None,
        annotation_request: dict | None = None,
    ) -> dict:
        with Image.open(BytesIO(before)) as left, Image.open(BytesIO(after)) as right:
            width, height = right.size
            if left.size != right.size and not allow_resize:
                raise ValueError("配对样本需要相同的显示尺寸。")
        cid = case_id if case_id is not None else "local-" + uuid4().hex
        if not re.fullmatch(r"local-[0-9a-f]{32}", cid):
            raise ValueError("无效的本地案例 ID。")
        single_frame = metadata.get("source_kind") in SINGLE_FRAME_KINDS
        if single_frame and before != after:
            raise ValueError("单张来源图片的两份引用须指向相同内容。")
        record = dict(
            metadata,
            id=cid,
            width=width,
            height=height,
            before="before.png",
            after="before.png" if single_frame else "after.png",
            before_sha256=digest(before),
            after_sha256=digest(after),
        )
        record.setdefault("scene_group", cid)
        record.setdefault("created_at", datetime.now(UTC).isoformat())
        if record.get("title_source") == "timestamp":
            record["title"] = timestamp_title(record["created_at"])
        self.imports.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.imports) as staging:
            bundle = Path(staging) / "case"
            bundle.mkdir()
            (bundle / "before.png").write_bytes(before)
            if record["after"] != record["before"]:
                (bundle / record["after"]).write_bytes(after)
            for filename, content in (attachments or {}).items():
                if filename not in {"asset.png", "alpha.png", "shadow.png", "removal_draw.bin", "reference.png", "selection.png", "scene_base.png", "people-guide.png"}:
                    raise ValueError("无法保存未知类型的合成素材。")
                (bundle / filename).write_bytes(content)
                role = Path(filename).stem
                record[role] = filename
                record[role + "_sha256"] = digest(content)
            if mask:
                (bundle / "mask.png").write_bytes(mask)
                record.update(
                    mask="mask.png",
                    mask_sha256=digest(mask),
                    mask_evidence="predeclared_region",
                )
            # A render journal defers model work until the final case is selected.
            # Legacy callers keep their crash-safe markers inside the case bundle.
            from .job_progress import render_journal
            journal = render_journal.get()
            marker = None
            kind = record.get("source_kind")
            if annotation_request is not None:
                from .annotation_policy import stage_initial_policy
                if not single_frame:
                    raise ValueError("编辑会继承来源图的标注规则。")
                stage_initial_policy(bundle, record, annotation_request)
            # A task upload is already the selected image. Generated candidates
            # become eligible only after the workbench selects its final result.
            if journal is None and kind == "screenshot" and record.get("task_input_sha256"):
                (bundle / FRAME_REQUEST).write_text(record["after_sha256"], encoding="ascii")
            if (kind in {"generated_scene", "model_edit"} or record.get("editor_provider") in {"gemini", "openai"}
                    or kind == "local_inpaint"):
                record["hud_digit_audit_scheduled"] = True
                if journal is None:
                    from .hud_digit_audit import MEMORY_PENDING, PENDING, frame_memory
                    marker = MEMORY_PENDING if frame_memory(record) else PENDING
                    (bundle / marker).write_text(record["after_sha256"], encoding="ascii")
            write_json(bundle / "case.json", record)
            if journal is not None:
                journal.publishing(cid, record["after_sha256"])
            publish_path(bundle, self.imports / cid)
        if marker:
            from .job_scheduler import notify
            notify(self, "digits", cid, record["after_sha256"], self.imports / cid / marker)
        return Pair(record, self.imports / cid).public()

    def known_origin(self, images: tuple[bytes, ...], *, allow_unassigned: bool = False) -> dict:
        """Resolve every exact visual match across source and edited frames."""
        keys = {visible_image_key(BytesIO(data)) for data in images}
        if not keys:
            return {}
        matches = []
        root = self.root_catalog or self
        checked = {}
        for pack in root.available_packs():
            catalog = root.select_pack(pack["id"])
            for pair in catalog.entries().values():
                for role in ("before", "after"):
                    path = pair.asset(role)
                    if path not in checked:
                        checked[path] = visible_image_key(path)
                    if checked[path] in keys:
                        matches.append(pair.data)
                        break
        if not matches:
            return {}
        original_matches = [row for row in matches if row.get("source_kind") != "dataset_import"]
        groups = {(row["scene_group"], row["group"], row["split"]) for row in original_matches or matches}
        if len(groups) > 1 and not allow_unassigned:
            raise ValueError("图片与多个场景或数据集合匹配，无法作为同一场景导入。")
        origin = {"source_case_ids": sorted({row["id"] for row in matches})}
        if len(groups) == 1:
            scene_group, group, split = groups.pop()
            origin.update(scene_group=scene_group, group=group, split=split)
        else:
            origin.update(group="local", split="unassigned")
        for field in ("attribution", "license", "source_url"):
            values = {row[field] for row in matches if row.get(field)}
            if len(values) == 1:
                origin[field] = values.pop()
        return origin

    def import_screenshot(self, payload: dict, *, case_id=None, task_input_sha256=None, annotation_request=None) -> dict:
        title = optional_title(payload.get("title"))
        image = upload_png(payload.get("source_image"))
        metadata = {
            "title": title,
            "title_source": "user" if title else "timestamp",
            "instruction": "",
            "source": "本地导入",
            "source_kind": "screenshot",
            "group": "local",
            "split": "dev",
            "has_object_reference": False,
            "objects": [],
            "attribution": "用户提供",
            "license": "用户管理",
            **self.known_origin((image,), allow_unassigned=True),
        }
        if task_input_sha256:
            metadata["task_input_sha256"] = task_input_sha256
        return self.save(image, image, metadata, case_id=case_id, annotation_request=annotation_request)

    def import_pair(self, payload: dict) -> dict:
        title = clean_text(payload.get("title"), "标题", 160)
        instruction = clean_text(payload.get("instruction"), "编辑指令")
        before, after = (
            upload_png(payload.get("before")),
            upload_png(payload.get("after")),
        )
        metadata = {
            "title": title,
            "instruction": instruction,
            "group": "game",
            "split": "dev",
            "source": "本地导入",
            "source_kind": "user_import",
            "has_object_reference": False,
            "objects": [],
            "attribution": "用户提供",
            "license": "用户管理",
            **self.known_origin((before, after)),
        }
        if "hud_registration" in payload:
            from .hud_review import hud_registration

            with Image.open(BytesIO(before)) as original:
                geometry, _ = hud_registration(instruction, payload["hud_registration"], original.size)
            metadata["hud_registration"] = geometry
        return self.save(before, after, metadata)

    def annotate(self, payload: dict) -> dict:
        pair = self.get(payload.get("case_id"))
        parent = pair.data.get("label_revision")
        conflict = "标注已更新，请重新打开案例，核对后保存。"
        if (
            "annotation_revision" in payload
            and payload["annotation_revision"] != parent
        ):
            raise RevisionConflict(conflict)
        items = payload.get("objects")
        if not isinstance(items, list) or len(items) > 256:
            raise ValueError("标注必须是数组，每图最多 256 项。")
        width, height = pair.data["width"], pair.data["height"]
        existing = {obj["id"]: obj for obj in pair.data.get("objects", [])}
        targets = set(pair.data.get("target_ids", existing))
        retained = set()
        objects = []
        for item in items:
            if not isinstance(item, dict):
                raise TypeError("对象标注格式无效。")
            category = clean_text(item.get("category"), "类别", 80)
            box = item.get("bbox_xyxy")
            if (
                not isinstance(box, list)
                or len(box) != 4
                or any(type(n) is not int for n in box)
            ):
                raise ValueError("边界框需要四个整数。")
            if not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height):
                raise ValueError("边界框越界或面积为零。")
            oid = item.get("id")
            if "id" in item and (not isinstance(oid, str) or oid not in existing):
                raise ValueError("对象 ID 不属于该案例。")
            if oid is None and "annotation_revision" not in payload:
                # Older clients sent only the geometry and category.
                matches = [
                    key
                    for key, obj in existing.items()
                    if key not in retained
                    and obj.get("category") == category
                    and obj.get("bbox_xyxy") == box
                ]
                if len(matches) == 1:
                    oid = matches[0]
            if oid is None:
                oid = "target-" + uuid4().hex
                targets.add(oid)
            if oid in retained:
                raise ValueError("同一对象 ID 只能出现一次。")
            retained.add(oid)
            obj = existing.get(oid, {"attributes": {}}).copy()
            if obj.get("attributes") and "attributes_source" not in obj:
                obj["attributes_source"] = (
                    obj.get("source")
                    or pair.data.get("annotation_source")
                    or pair.data.get("source_kind", "reference")
                )
            obj.update(
                id=oid,
                category=category,
                bbox_xyxy=box,
                bbox_source="human_local",
                source="human_local",
            )
            objects.append(obj)
        for obj in objects:
            if obj.get("owner_id") and obj["owner_id"] not in retained:
                raise ValueError("请保留此标注关联的所属对象，或同时删除这两项。")
        label_dir = self.labels / pair.data["id"]
        label_dir.mkdir(parents=True, exist_ok=True)
        last = pair.last_revision_on_disk
        number = int(last[1:]) + 1 if last and re.fullmatch(r"v\d+", last) else 1
        revision = f"v{number:012d}"
        label = {
            "after_sha256": digest(pair.asset("after").read_bytes()),
            "created_at": datetime.now(UTC).isoformat(),
            "parent_revision": parent,
            "target_ids": [obj["id"] for obj in objects if obj["id"] in targets],
            "objects": objects,
        }
        try:
            publish_bytes(
                json.dumps(label, ensure_ascii=False, indent=2).encode("utf-8"),
                label_dir / f"{revision}.json",
            )
        except FileExistsError as exc:
            raise RevisionConflict(conflict) from exc
        pair.data.update(
            objects=objects,
            target_ids=label["target_ids"],
            has_object_reference=True,
            annotation_source="human_local",
            label_revision=revision,
        )
        return pair.public()

    def generation_origin(self, pair: Pair) -> dict:
        """Capture the originating draw, including when continuing a pre-lineage edit."""
        seen = set()
        while pair.data["id"] not in seen:
            row = pair.data
            seen.add(row["id"])
            if row.get("source_kind") == "generated_scene" and isinstance(row.get("generation"), dict):
                recipe = row["generation"]
                return {
                    "case_id": row["id"],
                    "image_sha256": row.get("after_sha256") or digest(pair.asset("after").read_bytes()),
                    **{k: recipe[k] for k in ("provider", "model", "prompt", "aspect_ratio", "reference", "game_memory",
                                              "page_plan", "page_plan_override", "effective_brief") if k in recipe},
                }
            if row.get("generation_origin"):
                return row["generation_origin"]
            if not row.get("parent_case_id") or row.get("parent_frame") not in {"before", "after"}:
                break
            try:
                pair = self._record(row["parent_case_id"])
            except KeyError:
                break
        return {}

    def edit_source(self, payload: dict) -> EditSource:
        frame = payload.get("frame", "before")
        if frame == "upload":
            pixels = upload_png(payload.get("source_image"))
            origin = {
                "group": "game",
                "split": "dev",
                "attribution": "用户提供",
                "license": "用户管理",
                **self.known_origin((pixels,)),
            }
            return EditSource(pixels, "image/png", origin, {})
        if frame not in {"before", "after"}:
            raise ValueError("请选择原图、成图或上传的截图。")
        pair = self.get(payload.get("case_id"))
        pixels, mime = read_source(pair.asset(frame))
        origin = {
            key: pair.data[key]
            for key in (
                "group",
                "split",
                "scene_group",
                "source_url",
                "attribution",
                "license",
            )
            if key in pair.data
        }
        origin.update(parent_case_id=pair.data["id"], parent_frame=frame)
        if generation := self.generation_origin(pair):
            origin["generation_origin"] = generation
        return EditSource(pixels, mime, origin, pair.data)

    def hud_edit(self, payload: dict) -> dict:
        edit_source = self.edit_source(payload)
        before = as_png(edit_source.pixels)
        with Image.open(BytesIO(before)) as source:
            canvas = ImageOps.exif_transpose(source).convert("RGBA")
        x, y, width, hp = (payload.get(k) for k in ("x", "y", "width", "hp"))
        if any(type(v) is not int for v in (x, y, width, hp)):
            raise ValueError("血量和坐标须为整数。")
        height = max(6, round(width / 9))
        if not (
            0 <= hp <= 100
            and 8 <= width <= canvas.width
            and 0 <= x <= canvas.width - width
            and 0 <= y <= canvas.height - height
        ):
            raise ValueError("血条必须位于图像内，血量范围是 0–100。")
        rect = (x, y, x + width - 1, y + height - 1)
        draw = ImageDraw.Draw(canvas)
        draw.rectangle(rect, fill="#101918")
        draw.rectangle((x + 2, y + 2, x + width - 3, y + height - 3), fill="#45504c")
        length = round((width - 4) * hp / 100)
        if length:
            draw.rectangle(
                (x + 2, y + 2, x + 1 + length, y + height - 3), fill="#a3ff49"
            )
        mask = Image.new("L", canvas.size)
        ImageDraw.Draw(mask).rectangle(rect, fill=255)
        result, region = BytesIO(), BytesIO()
        canvas.save(result, format="PNG")
        mask.save(region, format="PNG")
        _, source_objects = reference_objects(edit_source.parent, edit_source.origin.get("parent_frame"))
        owner_id = payload.get("owner_id")
        context = {}
        if owner_id is not None:
            if (
                edit_source.origin.get("parent_frame") != "after"
                or not isinstance(owner_id, str)
                or owner_id not in source_objects
            ):
                raise ValueError("请选择当前成图中已经标注的所属对象。")
            current = owner_id
            while current:
                if current in context or current not in source_objects:
                    raise ValueError("所属对象的关联记录无效。")
                owner = source_objects[current].copy()
                left, top, right, bottom = owner["bbox_xyxy"]
                if (
                    x <= left
                    and y <= top
                    and x + width >= right
                    and y + height >= bottom
                ):
                    raise ValueError("血条完全遮挡了关联对象，请调整位置。")
                owner.setdefault(
                    "source",
                    edit_source.parent.get("annotation_source", "parent_reference"),
                )
                context[current] = owner
                current = owner.get("owner_id")
        existing_ids = {obj["id"] for obj in edit_source.parent.get("objects", [])}
        hud_id = "hud-1" if "hud-1" not in existing_ids else "hud-" + uuid4().hex
        hud = {
            "id": hud_id,
            "category": "health_bar",
            "bbox_xyxy": [x, y, x + width, y + height],
            "attributes": {"hp": hp, "max_hp": 100, "filled_pixels": length},
            "source": "deterministic_pixels",
        }
        if owner_id is not None:
            hud["owner_id"] = owner_id
        return self.save(
            before,
            result.getvalue(),
            {
                **edit_source.origin,
                "title": f"{edit_source.parent.get('title', '上传截图')} · {hp}% HUD",
                "instruction": f"在 ({x}, {y}) 添加 {hp}% 血条。",
                "source": "本地 HUD 编辑器",
                "source_kind": "local_hud",
                "has_object_reference": True,
                "annotation_source": "deterministic_pixels",
                "target_ids": [hud_id],
                "objects": [hud, *edit_source.preserved_objects(mask, context)],
            },
            region.getvalue(),
        )

    @contextmanager
    def snapshot(self, *, include_local: bool = True):
        """Give offline evaluators a consistent catalog, including local labels and imports."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cases = []
            for pair in self.entries(include_local=include_local).values():
                row = pair.data.copy()
                # A single source has no edit to benchmark. An ambiguous source
                # and its derivatives cannot be assigned to an evaluation split.
                if row.get("source_kind") in SINGLE_FRAME_KINDS or row.get("split") == "unassigned":
                    continue
                folder = root / row["id"]
                folder.mkdir()
                for role in ("before", "after", "mask", "asset", "alpha", "shadow", "removal_draw", "selection", "reference"):
                    if not row.get(role):
                        continue
                    source = pair.asset(role)
                    target = folder / (role + source.suffix)
                    try:
                        os.link(source, target)
                    except OSError:
                        shutil.copyfile(source, target)
                    row[role] = target.relative_to(root).as_posix()
                cases.append(row)
            write_json(root / "pairs.json", {"version": 1, "cases": cases})
            yield root
