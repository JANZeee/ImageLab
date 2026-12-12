"""Local, token-scoped double annotation of frozen candidate images."""

import argparse
import hashlib
import json
import re
import sqlite3
import tempfile
import unicodedata
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from secrets import token_hex

from PIL import Image, ImageOps

from .catalog import Catalog, RevisionConflict, clean_text, default_dataset, digest
from .experiment import score_boxes

TOKEN = r"[a-f0-9]{32}"
SCHEMA = """
CREATE TABLE IF NOT EXISTS seats (
 token TEXT PRIMARY KEY, batch TEXT NOT NULL, role TEXT NOT NULL, name TEXT NOT NULL,
 UNIQUE(batch, role));
CREATE TABLE IF NOT EXISTS tasks (
 id TEXT PRIMARY KEY, batch TEXT NOT NULL, case_id TEXT NOT NULL, instruction TEXT NOT NULL,
 before_sha256 TEXT NOT NULL, after_sha256 TEXT NOT NULL, width INTEGER NOT NULL,
 height INTEGER NOT NULL, UNIQUE(batch, case_id));
CREATE TABLE IF NOT EXISTS media (sha TEXT PRIMARY KEY, png BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS votes (
 task TEXT NOT NULL REFERENCES tasks(id), role TEXT NOT NULL, value TEXT NOT NULL,
 stamped TEXT NOT NULL, PRIMARY KEY(task,role));
"""


@contextmanager
def _store(catalog):
    folder = catalog.runs / "blind"
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "reviews.sqlite3", timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        with conn:
            yield conn


def _snapshot(conn, pair, role):
    raw = pair.asset(role).read_bytes()
    sha = digest(raw)
    if pair.data.get(role + "_sha256", sha) != sha:
        raise ValueError("图片与清单摘要不一致，请核对数据。")
    with Image.open(BytesIO(raw)) as image:
        image = ImageOps.exif_transpose(image)
        size = image.size
        if not conn.execute("SELECT 1 FROM media WHERE sha=?", (sha,)).fetchone():
            # Strip metadata such as PNG comments and JPEG EXIF/software tags.
            clean = image.convert("RGBA")
            clean.info.clear()
            out = BytesIO()
            clean.save(out, format="PNG", compress_level=3)
            conn.execute("INSERT INTO media VALUES (?,?)", (sha, out.getvalue()))
    return sha, size


def create_batch(catalog, payload):
    ids = payload.get("case_ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 48
        or not all(isinstance(x, str) for x in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("请选择 1 至 48 个不同的案例。")
    names = payload.get("reviewers")
    if not isinstance(names, list) or len(names) != 2:
        raise ValueError("请填写两位评审的代号。")
    names = [clean_text(name, "评审代号", 32) for name in names]
    if len({unicodedata.normalize("NFKC", name).casefold() for name in names}) != 2:
        raise ValueError("两位评审需要使用不同代号。")
    batch = token_hex(16)
    entries = catalog.entries()
    if any(entries[cid].data.get("source_kind") == "generated_scene" for cid in ids):
        raise ValueError("请先编辑生成的场景，再将前后图加入配对盲评。")
    tokens = {role: token_hex(16) for role in ("manager", "A", "B")}
    with _store(catalog) as conn:
        for role, name in zip(tokens, ["协调者", *names], strict=True):
            conn.execute(
                "INSERT INTO seats VALUES (?,?,?,?)", (tokens[role], batch, role, name)
            )
        for cid in ids:
            pair = entries[cid]
            before, _ = _snapshot(conn, pair, "before")
            after, (width, height) = _snapshot(conn, pair, "after")
            conn.execute(
                "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?)",
                (
                    token_hex(16),
                    batch,
                    cid,
                    pair.data["instruction"],
                    before,
                    after,
                    width,
                    height,
                ),
            )
    return {"manager_token": tokens["manager"]}


def _seat(conn, token):
    seat = conn.execute("SELECT * FROM seats WHERE token=?", (token,)).fetchone()
    if seat is None:
        raise KeyError("找不到评审席位。")
    return seat


def _task(conn, seat, tid):
    row = conn.execute(
        "SELECT * FROM tasks WHERE batch=? AND id=?", (seat["batch"], tid)
    ).fetchone()
    if row is None:
        raise KeyError("找不到当前批次的任务。")
    return row


def _clean_vote(payload, task):
    if any(
        payload.get(k) not in ("pass", "fail", "uncertain")
        for k in ("intent", "background")
    ):
        raise ValueError("请分别判断意图达成和背景保持。")
    objs = payload.get("objects")
    if not isinstance(objs, list) or len(objs) > 256:
        raise ValueError("每张图最多提交 256 个目标。")
    checked = []
    for obj in objs:
        if not isinstance(obj, dict):
            raise TypeError("目标标注格式有误。")
        category = clean_text(obj.get("category"), "类别", 80)
        box = obj.get("bbox_xyxy")
        if (
            not isinstance(box, list)
            or len(box) != 4
            or not all(type(n) is int for n in box)
            or not 0 <= box[0] < box[2] <= task["width"]
            or not 0 <= box[1] < box[3] <= task["height"]
        ):
            raise ValueError("目标框应位于成图内，使用半开整数坐标。")
        checked.append({"category": category, "bbox_xyxy": box})
    note = payload.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise ValueError("备注最多 1000 字。")
    return {key: payload[key] for key in ("intent", "background")} | {
        "objects": checked,
        "note": note.strip(),
    }


def agreement(first, second):
    """Class-aware, symmetric agreement; no reviewer is a gold standard."""
    left, right = first["objects"], second["objects"]
    overlaps = []
    for category in {obj["category"] for obj in left + right}:
        lhs = [obj["bbox_xyxy"] for obj in left if obj["category"] == category]
        rhs = [obj["bbox_xyxy"] for obj in right if obj["category"] == category]
        overlaps.extend(score_boxes(lhs, rhs)["matched_ious"])
    total = len(left) + len(right)
    return {
        "intent_agrees": first["intent"] == second["intent"],
        "background_agrees": first["background"] == second["background"],
        "matched": len(overlaps),
        "counts": [len(left), len(right)],
        "box_f1_at_05": (2 * len(overlaps) / total) if total else None,
        "both_empty": total == 0,
        "matched_mean_iou": sum(overlaps) / len(overlaps) if overlaps else None,
    }


def _votes(conn, tid):
    return {
        row["role"]: json.loads(row["value"])
        for row in conn.execute("SELECT role,value FROM votes WHERE task=?", (tid,))
    }


def session(catalog, token):
    with _store(catalog) as conn:
        seat = _seat(conn, token)
        tasks = list(
            conn.execute("SELECT * FROM tasks WHERE batch=?", (seat["batch"],))
        )
        tasks.sort(
            key=lambda row: hashlib.sha256((token + row["id"]).encode()).digest()
        )
        result = {"role": seat["role"], "name": seat["name"], "tasks": []}
        manager = seat["role"] == "manager"
        if manager:
            result["batch_id"] = seat["batch"]
            result["reviewers"] = [
                dict(row)
                for row in conn.execute(
                    "SELECT role,name,token FROM seats WHERE batch=? AND role!='manager' ORDER BY role",
                    (seat["batch"],),
                )
            ]
        for task in tasks:
            tid = task["id"]
            item = {k: task[k] for k in ("id", "instruction", "width", "height")}
            if manager:
                votes = _votes(conn, tid)
                item.update(
                    case_id=task["case_id"],
                    before_sha256=task["before_sha256"],
                    after_sha256=task["after_sha256"],
                    submitted=sum(r in votes for r in ("A", "B")),
                )
                if item["submitted"] == 2:
                    item.update(
                        reviews={r: votes[r] for r in ("A", "B")},
                        agreement=agreement(votes["A"], votes["B"]),
                        decision=votes.get("manager"),
                    )
            else:
                own = conn.execute(
                    "SELECT 1 FROM votes WHERE task=? AND role=?", (tid, seat["role"])
                ).fetchone()
                item["submitted"] = bool(own)
            result["tasks"].append(item)
        return result


def image_bytes(catalog, token, tid, frame):
    if frame not in ("before", "after"):
        raise KeyError(frame)
    with _store(catalog) as conn:
        task = _task(conn, _seat(conn, token), tid)
        return conn.execute(
            "SELECT png FROM media WHERE sha=?", (task[frame + "_sha256"],)
        ).fetchone()[0]


def submit(catalog, token, tid, payload):
    with _store(catalog) as conn:
        seat = _seat(conn, token)
        task = _task(conn, seat, tid)
        vote = _clean_vote(payload, task)
        if seat["role"] == "manager":
            reviews = _votes(conn, tid)
            if not all(r in reviews for r in ("A", "B")):
                raise RevisionConflict("需要两份独立提交后才能裁决。")
            vote["rationale"] = clean_text(payload.get("rationale"), "裁决依据", 1000)
        try:
            conn.execute(
                "INSERT INTO votes VALUES (?,?,?,?)",
                (
                    tid,
                    seat["role"],
                    json.dumps(vote, ensure_ascii=False),
                    datetime.now(UTC).isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise RevisionConflict("该席位已提交，本次提交未覆盖之前的记录。") from exc
    return {"saved": True}


def export_reference(catalog, report, destination):
    """Publish an independent reference dataset from explicitly adjudicated local records."""
    batch = report.get("batch_id")
    requested = report.get("cases")
    if (
        report.get("protocol") != "framelab-blind-v1"
        or not isinstance(batch, str)
        or not re.fullmatch(TOKEN, batch)
        or not isinstance(requested, list)
        or not requested
    ):
        raise ValueError("需要协调页导出的已裁决批次。")
    if destination.exists():
        raise ValueError("请使用新的输出目录。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    entries = catalog.entries()
    with (
        _store(catalog) as conn,
        tempfile.TemporaryDirectory(dir=destination.parent) as tmp,
    ):
        staging = Path(tmp) / "dataset"
        staging.mkdir()
        rows = []
        seen = set()
        for record in requested:
            if not isinstance(record, dict):
                raise TypeError("无效的案例记录。")
            cid = record.get("case_id")
            if not isinstance(cid, str) or cid not in entries or cid in seen:
                raise ValueError("请选择属于当前数据包的不同案例。")
            seen.add(cid)
            pair = entries[cid]
            task = conn.execute(
                "SELECT * FROM tasks WHERE batch=? AND case_id=?", (batch, cid)
            ).fetchone()
            if task is None:
                raise ValueError("本机没有对应的盲评任务。")
            votes = _votes(conn, task["id"])
            decision = votes.get("manager")
            if (
                decision is None
                or decision != record.get("adjudication")
                or record.get("reviews") != {r: votes[r] for r in ("A", "B")}
            ):
                raise ValueError("导出的裁决与本机独立评审记录不一致。")
            row = pair.data.copy()
            folder = staging / cid
            folder.mkdir()
            for role in ("before", "after", "mask"):
                if not row.get(role):
                    continue
                source = pair.asset(role)
                raw = source.read_bytes()
                sha = digest(raw)
                if role != "mask" and (
                    task[role + "_sha256"] != sha or record.get(role + "_sha256") != sha
                ):
                    raise ValueError("源图或成图与已裁决快照的摘要不一致。")
                if row.get(role + "_sha256", sha) != sha:
                    raise ValueError("资产与数据包摘要不一致。")
                target = folder / (role + source.suffix)
                target.write_bytes(raw)
                row[role] = target.relative_to(staging).as_posix()
                row[role + "_sha256"] = sha
            objects = [
                {
                    "id": "target-" + str(i),
                    **obj,
                    "source": "human_adjudicated",
                    "attributes": {},
                }
                for i, obj in enumerate(decision["objects"], 1)
            ]
            row.update(
                objects=objects,
                target_ids=[o["id"] for o in objects],
                instruction=task["instruction"],
                has_object_reference=True,
                annotation_source="human_adjudicated",
                label_revision="blind:" + batch + ":" + task["id"],
                adjudication=decision,
                inter_rater_agreement=agreement(votes["A"], votes["B"]),
            )
            rows.append(row)
        (staging / "pairs.json").write_text(
            json.dumps({"version": 1, "cases": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        staging.rename(destination)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(
        description="将已裁决的盲评记录导出为独立的参考数据包。"
    )
    parser.add_argument(
        "report", type=Path, help="从协调页导出的 blind-adjudications.json"
    )
    parser.add_argument("--output", type=Path, required=True, help="新的输出数据包目录")
    parser.add_argument(
        "--dataset", type=Path, default=default_dataset(), help="工作台根数据集目录"
    )
    parser.add_argument(
        "--runs-dir", type=Path, default=Path("runs"), help="工作台运行根目录"
    )
    opts = parser.parse_args()
    try:
        report = json.loads(opts.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise TypeError("裁决文件应为 JSON 对象。")
        catalog = Catalog(opts.dataset, opts.runs_dir).select_pack(
            report.get("pack", "base")
        )
        count = export_reference(catalog, report, opts.output)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(f"已导出 {count} 项独立参考至 {opts.output}")


def handle(handler, catalog, route, payload=None):
    if route == "/api/blind/batches" and payload is not None:
        return handler.json(create_batch(catalog, payload), 201)
    match = re.fullmatch(
        rf"/api/blind/({TOKEN})(?:/({TOKEN})(?:/(before|after))?)?", route
    )
    if not match:
        return handler.json({"error": "找不到盲评资源。"}, 404)
    token, tid, frame = match.groups()
    if payload is None:
        if tid is None:
            return handler.json(session(catalog, token))
        if frame:
            return handler.send_bytes(
                image_bytes(catalog, token, tid, frame), "image/png"
            )
    elif tid and frame is None:
        return handler.json(submit(catalog, token, tid, payload), 201)
    return handler.json({"error": "不支持这个操作。"}, 405)


if __name__ == "__main__":
    main()
