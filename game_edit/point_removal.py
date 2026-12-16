"""One-click subject and cast-shadow preview, with provenance for the final edited mask."""

import base64
import threading
from collections import OrderedDict
from uuid import uuid4

from PIL import ImageChops

from .cast_shadow import refine_contact_shadow
from .catalog import RevisionConflict, digest
from .gemini_people import displayed_frame, segment_person
from .removal import _png, _verify_source

# A receipt retains hashes and model metadata only. No uploaded frames or masks are cached here.
_receipts = OrderedDict()
_lock = threading.Lock()


def _as_url(mask):
    return "data:image/png;base64," + base64.b64encode(_png(mask)).decode("ascii")


def _checked_point(point, size):
    if (
        not isinstance(point, list)
        or len(point) != 2
        or any(type(n) is not int for n in point)
        or not (0 <= point[0] < size[0] and 0 <= point[1] < size[1])
    ):
        raise ValueError("点选位置必须是原图范围内的整数像素坐标。")
    return tuple(point)


def propose(catalog, payload):
    return _propose(catalog, payload, segment_person)


def _propose(catalog, payload, segment):
    frame = payload.get("frame", "after")
    source = catalog.edit_source({**payload, "frame": frame})
    sha = digest(source.pixels)
    revision = source.parent.get("label_revision") if frame == "after" else None
    _verify_source(source.parent, frame, sha, revision, payload)
    image = displayed_frame(source.pixels)
    point = _checked_point(payload.get("point_xy"), image.size)
    instruction = payload.get("instruction", "")
    if not isinstance(instruction, str) or len(instruction) > 2000:
        raise ValueError("移除指令必须是 2000 字以内的文本。")
    instruction = instruction.strip()
    subject, shadow, model_info = segment(image, point, instruction=instruction) if instruction else segment(image, point)
    if subject.size != image.size or subject.mode != "L" or not subject.getpixel(point):
        raise ValueError("未能定位点选的主体，请在主体内部重新点选。")
    if shadow.size != image.size or shadow.mode != "L":
        raise ValueError("投影掩膜尺寸与截图不匹配。")
    # Make the public layers binary and disjoint, including at antialiased edges.
    subject = subject.point([0] * 128 + [255] * 128)
    shadow = ImageChops.subtract(shadow.point([0] * 128 + [255] * 128), subject)
    # Expand a supported ground shadow only in the optional preview layer.
    # An operator can still decline or repaint it before any image is edited.
    original_pixels = shadow.histogram()[255]
    if original_pixels:
        shadow = refine_contact_shadow(image, subject, shadow)
    union = ImageChops.lighter(subject, shadow)
    if frame != "upload":
        current = catalog.get(source.origin["parent_case_id"])
        if digest(current.asset(frame).read_bytes()) != sha:
            raise RevisionConflict("点选期间底图已更新，请重新载入。")
        _verify_source(current.data, frame, sha, revision, payload)
    shadow_pixels = shadow.histogram()[255]
    left, top, right, bottom = subject.getbbox()
    rid = uuid4().hex
    meta = {
        "proposal_id": rid,
        "source_sha256": sha,
        "size": list(image.size),
        "point_xy": list(point),
        "selection_instruction": instruction,
        **model_info,
        "shadow_status": "proposed" if shadow_pixels else "none",
        "subject_pixels": subject.histogram()[255],
        "shadow_pixels": shadow_pixels,
        "contact_shadow_added_pixels": shadow_pixels - original_pixels,
        "recommended_padding_px": min(
            12, max(2, round(0.025 * max(right - left, bottom - top)))
        ),
        "subject_pixels_sha256": digest(subject.tobytes()),
        "combined_pixels_sha256": digest(union.tobytes()),
    }
    scope = (str(catalog.runs), frame, source.origin.get("parent_case_id"), revision)
    with _lock:
        _receipts[rid] = (scope, meta)
        if len(_receipts) > 256:
            _receipts.popitem(last=False)
    return {**meta, "subject_mask": _as_url(subject), "shadow_mask": _as_url(shadow)}


def confirmed_selection(spec, catalog, source, frame, sha, revision, mask):
    if not isinstance(spec, dict) or type(spec.get("include_shadow")) is not bool:
        raise ValueError("点选确认需要提供预览编号和投影开关。")
    rid = spec.get("proposal_id")
    with _lock:
        receipt = _receipts.get(rid) if isinstance(rid, str) else None
    if receipt is None:
        raise RevisionConflict("点选预览已失效，请重新点选主体。")
    scope, meta = receipt
    if (
        scope
        != (str(catalog.runs), frame, source.origin.get("parent_case_id"), revision)
        or sha != meta["source_sha256"]
        or spec.get("source_sha256") != sha
        or spec.get("point_xy") != meta["point_xy"]
    ):
        raise RevisionConflict("点选预览与当前底图或标注版本不一致，请重新点选。")
    include_shadow = spec["include_shadow"]
    expected = meta[
        "combined_pixels_sha256" if include_shadow else "subject_pixels_sha256"
    ]
    confirmed = digest(mask.tobytes())
    return {
        **meta,
        "include_shadow": include_shadow,
        "adjusted": confirmed != expected,
        "confirmed_pixels_sha256": confirmed,
    }
