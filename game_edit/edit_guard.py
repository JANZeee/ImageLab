"""Lock ordinary image edits to a user ROI or a uniquely corroborated HUD number."""
import hashlib
import re
from io import BytesIO

from PIL import Image, ImageChops, ImageOps

from . import harness_policy
from .images import as_png

# A box literal is a constraint only when explicitly introduced as the edit region.
_EXPLICIT = re.compile(r"^(?:bbox_xyxy|限定区域(?=\s*[:=：\[])|edit_box)\s*[:=：]?\s*", re.I)
_BOX = re.compile(r"\[\s*(\d+)\s*[,，]\s*(\d+)\s*[,，]\s*(\d+)\s*[,，]\s*(\d+)\s*\]")
_FIELDS = {
    "speed": ("speed", "vehicle speed", "车速", "速度"),
    "gold": ("gold", "gold balance", "金币", "金币数量"),
    "health": ("health", "hp", "血量", "生命值"),
    "stamina": ("stamina", "体力"),
    "score": ("score", "分数", "得分"),
    "combo": ("combo", "连击", "连击数"),
}
_NAMES = {v: k for k, names in _FIELDS.items() for v in names}
_FIELD = "(" + "|".join(_NAMES) + ")"
_CHANGE = (
    re.compile(r"(?:please\s+)?(?:only\s+)?(?:change|set|update)\s+(?:only\s+)?(?:the\s+)?"
               + _FIELD + r"\s+from\s+(\d{1,7})\s+to\s+(\d{1,7})[.]?"),
    re.compile(r"请?\s*只?\s*[把将]?\s*" + _FIELD + r"\s*[从由]?\s*(\d{1,7})\s*(?:改为|改成|调为|调整为|变为|修改为|改到)\s*(\d{1,7})[。.]?"),
)


def _valid(box, size):
    return (isinstance(box, (list, tuple)) and len(box) == 4 and all(type(v) is int for v in box)
            and 0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])


def _matches(box, other):
    l, t, r, b = box
    x, y, u, v = other
    shared = max(0, min(r,u)-max(l,x)) * max(0, min(b,v)-max(t,y))
    return shared >= .45 * max((r-l)*(b-t), (u-x)*(v-y))


def _region(report, field, old, sha):
    """Both branches have to agree on the physical box. Never infer from value alone."""
    size, ocr = report['image_size'], report['ocr']
    rows = [f for f in ocr['verified_hud_numbers'] if str(f.get('raw_text','')).strip() == old
            and field in str(f.get('key','')).lower().split('_')]
    if len(rows) != 1:
        return None
    box = rows[0].get('bbox_xyxy')
    if not _valid(box, size):
        return None
    words = [w['bbox_xyxy'] for w in ocr['words'] if str(w.get('text','')).strip() == old
             and (w.get('cross_view') or {}).get('status')!='conflict'
             and _valid(w.get('bbox_xyxy'), size) and _matches(box, w['bbox_xyxy'])]
    if len(words) != 1:
        return None
    l,t,r,b = [fn(x,y) for x,y,fn in zip(box, words[0], (min,min,max,max))]
    if (r-l)*(b-t) > .05*size[0]*size[1]:
        return None
    pad = min(8, max(2, (b-t)//8))
    rect = [max(0,l-pad), max(0,t-pad), min(size[0],r+pad), min(size[1],b+pad)]
    # Do not let a large OCR box claim an adjacent readout.
    for other in ocr['verified_hud_numbers']:
        if other is rows[0]:
            continue
        if _valid(other.get('bbox_xyxy'),size):
            x,y,u,v = other['bbox_xyxy']
            if x < rect[2] and u > rect[0] and y < rect[3] and v > rect[1]:
                return None
    return {"kind":"hud_and_ocr", "bbox_xyxy":rect, "source_sha256":sha, "key":rows[0]['key']}


def saved_region(catalog, source, intent):
    """Read already-computed evidence only. Compound edits always retain their full canvas."""
    if not harness_policy.enabled():
        return None
    matches = [p.fullmatch(intent.strip().casefold()) for p in _CHANGE]
    match = next((m for m in matches if m), None)
    if not match:
        return None
    name, old, new = match.groups()
    if old == new or len(old) != len(new):
        return None  # a longer replacement may need to reflow the widget
    sha = hashlib.sha256(source.pixels).hexdigest()
    cid = source.origin.get("parent_case_id")
    if not cid or source.parent.get('after_sha256') != sha:
        return None
    from . import frame_annotations
    try:
        report = frame_annotations.status(catalog, cid, sha)
        if ((report.get('case_id'),report.get('image_sha256')) != (cid,sha)
                or report.get('status') != 'ready'):
            return None
        return _region(report, _NAMES[name], old, sha)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None  # unavailable or older optional annotations


def resolve(source, intent, saved=None):
    if not harness_policy.enabled():
        return None
    marker = _EXPLICIT.match(intent)
    if not marker and not saved:
        return None
    sha = hashlib.sha256(source).hexdigest()
    if marker:
        match = _BOX.match(intent, marker.end())
        if not match or _BOX.search(intent,match.end()):
            raise ValueError("限定区域需要一个 [左,上,右,下] 原图像素矩形。")
        saved = {"kind":"explicit", "bbox_xyxy":list(map(int, match.groups())), "source_sha256":sha}
    with Image.open(BytesIO(source)) as im:
        size = ImageOps.exif_transpose(im).size
    if saved["source_sha256"] != sha or not _valid(saved["bbox_xyxy"], size):
        raise ValueError("限定区域与原图不符或超出画面。")
    return saved


def _count(a,b):
    diff = ImageChops.difference(a,b)
    channels = diff.split()
    changed = channels[0]
    for channel in channels[1:]:
        changed = ImageChops.lighter(changed,channel)
    return a.width*a.height - changed.histogram()[0]


def protect(source, candidate, region):
    """Review the composed frame, never pixels that will be discarded at export."""
    with Image.open(BytesIO(source)) as s, Image.open(BytesIO(candidate)) as c:
        mode = "RGBA" if "A" in s.getbands() or "transparency" in s.info else "RGB"
        base = ImageOps.exif_transpose(s).convert(mode)
        draw = c.convert(mode)
    audit = {**region,"candidate_sha256":hashlib.sha256(candidate).hexdigest(), "outside_changed_pixels":0}

    def rollback(reason):
        return as_png(source, preserve_png=True), {**audit,"status":"rolled_back","reason":reason}

    if base.size != draw.size:
        return rollback("canvas_size_changed")
    box = tuple(region["bbox_xyxy"])
    old, patch = base.crop(box), draw.crop(box)
    inside = _count(old,patch)
    outside = _count(base,draw)-inside
    audit.update(candidate_outside_changed_pixels=outside, candidate_inside_changed_pixels=inside)
    if not inside:
        return rollback("no_change_in_region")
    if region["kind"] == "hud_and_ocr":
        # A previously legible number becoming a flat fill is not a numerical correction.
        lo,hi = old.convert("L").getextrema()
        a,b = patch.convert("L").getextrema()
        if hi-lo >= 40 and b-a < 12:
            return rollback("hud_contrast_lost")
    base.paste(patch,box)
    stream = BytesIO()
    base.save(stream,format="PNG")
    return stream.getvalue(), {**audit,"status":"protected"}
