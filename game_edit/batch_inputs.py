"""Offline batch planning. Uploaded bytes are parsed in memory, never opened as paths."""

import base64
import binascii
import csv
import json
import posixpath
import re
import zlib
from io import BytesIO, StringIO
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

from .page_plan import classify_page

MAX_ITEMS = 100
MAX_FILE_BYTES = 2 * 1024**2
MAX_PROMPT = 8000
MAX_EDIT = 2000
_COLUMNS = {"title", "prompt", "case_id", "edit_1", "edit_2"}
_BAD_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")


def _text(value, name, limit):
    if not isinstance(value, str) or len(value) > limit or _BAD_TEXT.search(value):
        raise ValueError(f"{name}必须是最多 {limit} 个字符的有效文本。")
    return value.strip()


def _item(row):
    if not isinstance(row, dict) or row.keys() - _COLUMNS - {"edits"}:
        raise ValueError("需要任务对象，请检查字段名。")
    title = _text(row.get("title", ""), "任务名称", 80)
    prompt = _text(row.get("prompt", ""), "提示词", MAX_PROMPT)
    cid = _text(row.get("case_id", ""), "图像 ID", 128)
    if bool(prompt) == bool(cid):
        raise ValueError("prompt 和 case_id 必须且只能填写一个。")
    if cid and not re.fullmatch(r"[a-zA-Z0-9_-]+", cid):
        raise ValueError("图像 ID 只允许英文字母、数字、下划线和短横线。")
    if "edits" in row:
        edits = row["edits"]
        if {"edit_1", "edit_2"} & row.keys() or not isinstance(edits, list) or len(edits) > 2:
            raise ValueError("edits 应为最多两次编辑的数组，不可与 edit_1、edit_2 同时使用。")
        edits = [_text(e, "编辑指令", MAX_EDIT) for e in edits]
    else:
        edits = [_text(row.get(key, ""), "编辑指令", MAX_EDIT) for key in ("edit_1", "edit_2")]
        while edits and not edits[-1]:
            edits.pop()
    if not all(edits):
        raise ValueError("编辑指令不可留空，请从第一步开始填写。")
    if cid and not edits:
        raise ValueError("编辑已有图像需要提供编辑指令。")
    return {"title": title, "prompt": prompt, "case_id": cid, "edits": edits}


# The combinations vary only unspecified properties. No invented player counts,
# interface fields, scores or ordinal numbers that could confuse the planner.
_WORLD = (
    ("远景的轮廓", "distant silhouettes"), ("地表纹理", "ground textures"),
    ("近处材质的细节", "nearby surface details"), ("背景的疏密", "background density"),
    ("远近层次", "depth layering"), ("场景边缘细节", "peripheral scenery"),
    ("视野内的留白", "open space in the frame"), ("环境色的分布", "ambient color distribution"),
    ("场景纵深", "scene depth"), ("远处的色彩过渡", "distant color transitions"),
)
_INTERFACE = (
    ("背景纹理", "background texture"), ("背景的明暗层次", "background shading"),
    ("背景的留白", "background negative space"), ("背景图案的细节", "background pattern details"),
    ("装饰边缘的高光", "decorative edge highlights"), ("背景渐变", "background gradients"),
    ("面板底纹", "panel texture"), ("边缘的装饰细节", "peripheral ornament"),
    ("背景色的分布", "background color distribution"), ("背景的视觉重心", "background emphasis"),
)
_LIGHT = (
    ("阴影边缘", "shadow edges"), ("反光强度", "reflection intensity"),
    ("局部对比度", "local contrast"), ("高光位置", "highlight placement"),
    ("光照方向", "lighting direction"), ("光线柔和度", "light softness"),
    ("色温", "color temperature"), ("暗部细节", "shadow detail"),
    ("间接光照", "indirect illumination"), ("色彩饱和度", "color saturation"),
)


def _derive(payload):
    count = payload.get("count")
    if type(count) is not int or not 1 <= count <= MAX_ITEMS:
        raise ValueError("生成数量必须是 1 至 100 的整数。")
    first = _item({"prompt": payload["prompt"], "edits": payload.get("edits", [])})
    brief = first["prompt"]
    yield 1, first
    if count > 1:
        language = 0 if re.search(r"[\u3400-\u9fff]", brief) else 1
        pool = _WORLD if classify_page(brief) in ("gameplay", "unknown") else _INTERFACE
        for i in range(count - 1):
            detail = pool[i % len(pool)][language]
            light = _LIGHT[(i + i // len(pool)) % len(_LIGHT)][language]
            if language:
                hint = (f"Only where unspecified, subtly vary {detail} and {light}. "
                        "Preserve all requested content, values, style and layout.")
            else:
                hint = f"仅在上文未限定的范围内，轻微变化{detail}和{light}。保持指定内容、数值、风格和布局。"
            yield i + 2, {**first, "prompt": f"{brief}\n{hint}"}


def _table(rows):
    header = None
    for line, cells in rows:
        if any(len(v) > MAX_PROMPT for v in cells):
            raise ValueError(f"第 {line} 行：单个字段最多 {MAX_PROMPT} 个字符。")
        if not any(v.strip() for v in cells):
            continue
        if header is None:
            header = [v.strip().lower() for v in cells]
            if (len(header) != len(set(header)) or set(header) - _COLUMNS
                    or not {"prompt", "case_id"} & set(header)):
                raise ValueError("请检查表头。允许 title、prompt、case_id、edit_1、edit_2，每列只能出现一次。")
            continue
        if len(cells) > len(header):
            raise ValueError(f"第 {line} 行超出表头范围。含逗号的 CSV 字段请使用双引号。")
        yield line, dict(zip(header, cells))


def _xml(archive, path):
    # Decode before checking declarations. Reject NULs to block alternate XML
    # encodings, and DTDs before passing a single byte to the XML parser.
    text = archive.read(path).decode("utf-8-sig")
    if "\x00" in text or "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("XLSX 不允许 DTD 或 XML 实体声明。")
    if text.count("<") > 50_000:
        raise ValueError("工作表结构过于复杂，请另存为 CSV。")
    return ET.fromstring(text)


def _sheet_path(archive):
    book = _xml(archive, "xl/workbook.xml")
    sheets = book.findall("{*}sheets/{*}sheet")
    if len(sheets) != 1 or sheets[0].get("state", "visible") != "visible":
        raise ValueError("请只保留一个可见的任务工作表。")
    relation = next((value for k, value in sheets[0].attrib.items() if k.endswith("}id")), None)
    links = _xml(archive, "xl/_rels/workbook.xml.rels")
    for link in links.findall("{*}Relationship"):
        if not relation or link.get("Id") != relation or link.get("TargetMode", "Internal") != "Internal":
            continue
        path = posixpath.join("xl", link.get("Target", "")).removeprefix("/")
        if re.fullmatch(r"xl/worksheets/[a-zA-Z0-9_-]+\.xml", path):
            return path
    raise ValueError("找不到 XLSX 内部的任务工作表。")


def _string(element):
    # Exclude phonetic guides and other metadata from rich text.
    return "".join(e.text or "" for e in element.findall("{*}t") + element.findall("{*}r/{*}t"))


def _cell(cell, shared):
    if cell.find("{*}f") is not None:
        raise ValueError("不接受 Excel 公式，请先将单元格粘贴为文本值。")
    kind = cell.get("t", "n")
    value = cell.findtext("{*}v") or ""
    if kind == "inlineStr":
        inline = cell.find("{*}is")
        return _string(inline) if inline is not None else ""
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,6}", value) or int(value) >= len(shared):
            raise ValueError("Excel 共享文本编号无效。")
        return shared[int(value)]
    if kind not in ("str", "n"):
        raise ValueError("请将 Excel 单元格转换为文本。")
    return value


def _xlsx(raw):
    with ZipFile(BytesIO(raw)) as archive:
        parts = archive.infolist()
        names = {part.filename for part in parts}
        if (len(parts) > 128 or len(names) != len(parts)
                or sum(p.file_size for p in parts) > 8 * 1024**2
                or any(p.file_size > 4 * 1024**2 or p.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                       or p.flag_bits & 1 or p.filename.lower().endswith(".bin") for p in parts)):
            raise ValueError("工作簿过大或含有不支持的组件，请另存为纯文本 CSV。")
        sheet = _xml(archive, _sheet_path(archive))
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [_string(item) for item in _xml(archive, "xl/sharedStrings.xml").findall("{*}si")]
        previous = 0
        rows = sheet.findall("{*}sheetData/{*}row")
        if len(rows) > 1024:
            raise ValueError("请移除多余的空白行或另存为 CSV，每批最多 100 项任务。")
        for row in rows:
            number = row.get("r", str(previous + 1))
            if not re.fullmatch(r"[1-9][0-9]{0,6}", number) or not previous < int(number) <= 1048576:
                raise ValueError("工作表行号无效。")
            line = int(number)
            previous = line
            cells = []
            for cell in row.findall("{*}c"):
                ref = re.fullmatch(r"([A-E])([1-9][0-9]{0,6})", cell.get("r", ""))
                if not ref or int(ref[2]) != line or ord(ref[1]) - ord("A") < len(cells):
                    raise ValueError(f"第 {line} 行单元格位置无效，最多支持 A 至 E 列。")
                cells.extend([""] * (ord(ref[1]) - ord("A") - len(cells)))
                try:
                    cells.append(_cell(cell, shared))
                except ValueError as exc:
                    raise ValueError(f"第 {line} 行：{exc}") from None
            if any(cells) and row.get("hidden", "0") not in ("0", "false"):
                raise ValueError(f"第 {line} 行已隐藏，请确认后取消隐藏或移除。")
            yield line, cells


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 包含重复字段。")
        result[key] = value
    return result


def _file(payload):
    filename = _text(payload["filename"], "文件名", 255)
    if re.search(r"[/\\:]", filename) or not re.fullmatch(r".+\.(csv|json|xlsx)", filename, re.I):
        raise ValueError("请上传 CSV、JSON 或 XLSX 文件。")
    encoded = payload["content_base64"]
    if not isinstance(encoded, str) or len(encoded) > (MAX_FILE_BYTES + 2) // 3 * 4:
        raise ValueError("文件最多 2 MiB。")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("上传数据不是有效的 Base64。") from None
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError("请上传非空文件，最多 2 MiB。")
    try:
        if filename.lower().endswith(".xlsx"):
            yield from _table(_xlsx(raw))
        elif filename.lower().endswith(".csv"):
            csv_rows = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
            yield from _table(enumerate(csv_rows, 1))
        else:
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_duplicates)
            yield from _items(data["items"] if isinstance(data, dict) and data.keys() == {"items"} else data)
    except UnicodeError:
        raise ValueError("请将文件另存为 UTF-8 编码。") from None
    except (json.JSONDecodeError, RecursionError, csv.Error):
        raise ValueError("批量文件格式无效，请检查 CSV 引号或 JSON 结构。") from None
    except (ET.ParseError, BadZipFile, KeyError, zlib.error, OSError, RuntimeError, EOFError):
        raise ValueError("无法读取 XLSX，请检查文件是否完整。") from None


def _items(items):
    if not isinstance(items, list):
        raise ValueError("items 必须为任务数组。")
    yield from enumerate(items, 1)


def parse(payload: dict) -> list[dict]:
    """Return normalized rows, or reject the entire batch before any job is created."""
    if not isinstance(payload, dict):
        raise ValueError("需要一个批量任务对象。")
    if "prompt" in payload and not payload.keys() - {"prompt", "count", "edits"}:
        rows = _derive(payload)
    elif payload.keys() == {"items"}:
        rows = _items(payload["items"])
    elif payload.keys() == {"filename", "content_base64"}:
        rows = _file(payload)
    else:
        raise ValueError("请选择单条需求、任务列表或批量文件中的一种。")
    result = []
    for line, row in rows:
        if len(result) >= MAX_ITEMS:
            raise ValueError("每批最多 100 项任务。")
        try:
            result.append(_item(row))
        except ValueError as exc:
            raise ValueError(f"第 {line} 行：{exc}") from None
    if not result:
        raise ValueError("每批至少需要一项任务。")
    return result
