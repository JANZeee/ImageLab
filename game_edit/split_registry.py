"""Pack-local split assignments and immutable, verified training release receipts."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import UTC, datetime

from .catalog import RevisionConflict, digest
from .training_dataset import SPLITS
from .training_release import assign_splits, json_bytes


DATABASE = "split-registry.sqlite3"
VERSION = 1
_SUMMARY = "revision, preflight_id, created_at, purpose, accepted, excluded, counts, manifest_sha256"


@contextmanager
def _transaction(catalog, *, write=False):
    # Catalog.runs is already scoped to this workspace and data pack. In particular,
    # no directory, database or split assignment is created by the first preview.
    path = catalog.runs / DATABASE
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(exist_ok=True, parents=True)
    try:
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            if not write:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and write and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                db.execute("""CREATE TABLE releases (
                    revision INTEGER PRIMARY KEY, preflight_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL, purpose TEXT NOT NULL, accepted INTEGER NOT NULL,
                    excluded INTEGER NOT NULL, counts TEXT NOT NULL,
                    manifest_sha256 TEXT NOT NULL, manifest BLOB NOT NULL)""")
                db.execute("""CREATE TABLE assignments (
                    tag TEXT PRIMARY KEY, lineage_group TEXT NOT NULL,
                    split TEXT NOT NULL CHECK(split IN ('train','val','test'))) WITHOUT ROWID""")
                db.execute(f"PRAGMA user_version={VERSION}")
                # Keep a valid empty schema if the first attempted release is
                # rejected. The publication itself is a separate atomic write.
                db.commit()
                db.execute("BEGIN IMMEDIATE")
            elif version != VERSION:
                raise ValueError("训练划分登记库版本不受支持。请检查工作区备份。")
            yield db
    except sqlite3.Error as exc:
        # Resetting a damaged registry would silently leak held-out lineages.
        raise ValueError("训练划分登记库不可用，未重置已有划分。请检查工作区。") from exc


def _known(db, samples):
    if db is None:
        return {}
    tags = list({tag for sample in samples for tag in sample["lineage"]})
    known = {}
    for i in range(0, len(tags), 500):
        keys = tags[i:i + 500]
        sql = "SELECT tag,lineage_group,split FROM assignments WHERE tag IN (" + ",".join("?" * len(keys)) + ")"
        for tag, group, split in db.execute(sql, keys):
            known[tag] = (group, split)
    return known


def _assign(db, samples):
    revision = db.execute("SELECT coalesce(max(revision),0) FROM releases").fetchone()[0] if db else 0
    known = _known(db, samples)
    # The original algorithm discovers transitive components, including shared
    # prompts, identical RGB, parent versions and reference sources.
    assign_splits(samples)
    grouped = defaultdict(list)
    for sample in samples:
        grouped[sample["lineage_group"]].append(sample)

    frozen = 0
    fixed, fresh = set(), []
    for group, rows in sorted(grouped.items()):
        pins = {known[tag] for row in rows for tag in row["lineage"] if tag in known}
        if not pins:
            fresh.append(rows)
            continue
        if len({split for _, split in pins}) > 1:
            raise RevisionConflict("同一来源连接到多个已发布的训练分区，请核对来源或在独立数据包中重新划分。")
        # A new bridge between groups in the same split is safe. Choose a
        # deterministic representative without changing historical receipts.
        stable_group, split = min(pins)
        for row in rows:
            row.update(split=split, lineage_group=stable_group)
        fixed.add(split)
        frozen += len(rows)

    if fixed and fresh:
        # Preserve the old single-batch policy of reserving one independent
        # component for each holdout when possible. Never move a fixed group.
        for split in ("train", "test", "val"):
            if split in fixed or not fresh:
                continue
            chosen = next((g for g in fresh if g[0]["split"] == split), fresh[0])
            fresh.remove(chosen)
            for row in chosen:
                row["split"] = split
        for rows in fresh:
            for row in rows:
                row["split"] = "train"

    counts = Counter(sample["split"] for sample in samples)
    return {"revision": revision, "frozen": frozen, "new": len(samples) - frozen,
            "counts": {split: counts[split] for split in SPLITS}, "snapshot_sha256": digest(json_bytes(samples))}


def plan(catalog, samples):
    """Assign in memory. Only publish() may commit the proposed assignments."""
    with _transaction(catalog) as db:
        if db is not None:
            _check_history(db, write=False)
        return _assign(db, samples)


def _summary(row):
    return {**dict(row), "counts": json.loads(row["counts"])}


def _stored(row):
    raw = row["manifest"]
    if not isinstance(raw, bytes) or digest(raw) != row["manifest_sha256"]:
        raise ValueError("训练发布清单摘要不一致。")
    return raw


def audit(db):
    """Verify all receipts and their pinned assignments inside one SQLite snapshot."""
    expected = {}
    try:
        cursor = db.cursor()
        cursor.row_factory = sqlite3.Row
        for number, row in enumerate(cursor.execute("SELECT * FROM releases ORDER BY revision"), 1):
            release = json.loads(_stored(row))
            samples = release["samples"]
            counts = Counter(sample["split"] for sample in samples)
            if (row["revision"] != number or row["accepted"] != len(samples)
                    or any(row[k] != release[k] for k in ("revision", "created_at", "purpose", "preflight_id", "excluded"))
                    or json.loads(row["counts"]) != {s: counts[s] for s in SPLITS}):
                raise ValueError("训练发布记录与清单不一致。")
            for sample in samples:
                for tag in sample["lineage"]:
                    anchor = expected.setdefault(tag, (sample["lineage_group"], sample["split"]))
                    if anchor[1] != sample["split"]:
                        raise ValueError("历史训练分区冲突。")
        for tag, group, split in db.execute("SELECT tag,lineage_group,split FROM assignments"):
            if expected.pop(tag, None) != (group, split):
                raise ValueError("训练分区与发布历史不一致。")
        if expected:
            raise ValueError("历史训练分区缺失。")
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("训练划分登记库记录格式异常。") from exc


def _seal_history(db):
    schema = db.execute("PRAGMA schema_version").fetchone()[0]
    db.execute("""INSERT OR REPLACE INTO publication_guard(id, schema_version, revision)
                  SELECT 1, ?, coalesce(max(revision),0) FROM releases""", (schema,))


def _check_history(db, *, write):
    """Invalidate the audit on SQL changes, including edits made by a legacy writer.

    The write check and publication share one BEGIN IMMEDIATE transaction. A
    normal preview/release reads one stamp instead of parsing every past BLOB.
    The backup and integrity-check commands always call audit() unconditionally.
    """
    guarded = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication_guard'").fetchone()
    if guarded:
        schema = db.execute("PRAGMA schema_version").fetchone()[0]
        if db.execute("""SELECT 1 FROM publication_guard WHERE id=1 AND schema_version=?
                         AND revision=(SELECT coalesce(max(revision),0) FROM releases)""", (schema,)).fetchone():
            return
    elif not write:
        # Older registries stay read-only during previews. Upgrade only under
        # the writer lock, after comparing the assignments with every receipt.
        return
    audit(db)
    if not write:
        return
    db.execute("""CREATE TABLE IF NOT EXISTS publication_guard (
                  id INTEGER PRIMARY KEY CHECK(id=1), schema_version INTEGER NOT NULL, revision INTEGER NOT NULL)""")
    for table in ("releases", "assignments"):
        for action in ("INSERT", "UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS invalidate_{table}_{action}
                           AFTER {action} ON {table} BEGIN DELETE FROM publication_guard; END""")
    _seal_history(db)


def publish(catalog, samples, report):
    """Call once after every archive for this logical batch passed readback."""
    token = report["preflight_id"]
    pack = catalog.dataset.name if catalog.root_catalog else "base"
    if (not samples or report["accepted"] != len(samples) or report["pack"] != pack
            or not re.fullmatch("[0-9a-f]{64}", token)):
        raise ValueError("训练发布数据与预检记录不匹配。")
    receipt = {"schema": "razerimagelab.split-registry", "schema_version": 1,
               "preflight_id": token, "pack": pack, "purpose": report["purpose"],
               "excluded": report["excluded"], "samples": samples,
               "volumes": report.get("volumes", []),
               "volume_by_case": {r["case_id"]: r["volume"] for r in report.get("rows", []) if r.get("volume")}}
    with _transaction(catalog, write=True) as db:
        _check_history(db, write=True)
        previous = db.execute("SELECT * FROM releases WHERE preflight_id=?", (token,)).fetchone()
        if previous is not None:
            if _stored(previous) != json_bytes(dict(receipt, revision=previous["revision"], created_at=previous["created_at"])):
                raise RevisionConflict("同一预检编号已经登记了不同的发布清单。")
            return _summary({k: previous[k] for k in previous.keys() if k != "manifest"})

        proposal = [row.copy() for row in samples]
        current = _assign(db, proposal)
        if current != report["registry"] or proposal != samples:
            raise RevisionConflict("训练划分或样本已变化，请重新预检。")
        revision = current["revision"] + 1
        created = datetime.now(UTC).isoformat()
        raw = json_bytes(dict(receipt, revision=revision, created_at=created))
        db.execute("""INSERT INTO releases
                      (revision,preflight_id,created_at,purpose,accepted,excluded,counts,manifest_sha256,manifest)
                      VALUES (?,?,?,?,?,?,?,?,?)""",
                   (revision, token, created, report["purpose"], len(samples), report["excluded"],
                    json.dumps(current["counts"]), digest(raw), raw))
        db.executemany("""INSERT INTO assignments(tag,lineage_group,split) VALUES(?,?,?)
                          ON CONFLICT(tag) DO NOTHING""",
                       ((tag, s["lineage_group"], s["split"]) for s in samples for tag in s["lineage"]))
        _seal_history(db)
        return _summary(db.execute(f"SELECT {_SUMMARY} FROM releases WHERE revision=?", (revision,)).fetchone())


def history(catalog, limit=20):
    """Recent successful publications, without private source tags or label contents."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("历史记录数量须在 1 至 100 之间。")
    with _transaction(catalog) as db:
        if db is None:
            return []
        return [_summary(row) for row in db.execute(
            f"SELECT {_SUMMARY} FROM releases ORDER BY revision DESC LIMIT ?", (limit,))]


def manifest(catalog, revision):
    """Read a release receipt and check its digest. Assets remain in the dataset and exported ZIP."""
    if type(revision) is not int or revision < 1:
        raise ValueError("无效的发布版本。")
    with _transaction(catalog) as db:
        row = db and db.execute("SELECT * FROM releases WHERE revision=?", (revision,)).fetchone()
        if row is None:
            raise KeyError(revision)
        return json.loads(_stored(row))
