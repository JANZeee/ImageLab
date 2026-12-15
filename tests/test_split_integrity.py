"""Exercise display-pixel lineage and registry protection with real ZIPs and SQLite."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import split_registry as registry, training_export as export
from game_edit.catalog import Catalog, RevisionConflict, digest


class SplitIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.catalog = Catalog(self.root, self.root / "runs")
        self.db = self.catalog.runs / registry.DATABASE
        self.cases = {}
        for name, color in zip("ABC", ("red", "green", "blue")):
            self.add(name, color)

    def add(self, name, color, compression=0, before=None):
        path = self.root / f"{name}.png"
        Image.new("RGB", (16, 16), color).save(path, compress_level=compression)
        self.cases[name] = {
            "id": name, "source_kind": "model_edit" if before else "screenshot",
            "before": before or path.name, "after": path.name, "instruction": "change scene color",
            "after_sha256": digest(path.read_bytes()), "width": 16, "height": 16,
            "has_object_reference": True, "objects": [],
        }
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": list(self.cases.values())}))

    def build(self, names, purpose="detection"):
        query = {"purpose": purpose, "case_ids": list(names)}
        plan = export.preflight(self.catalog, query)
        self.assertEqual(plan["accepted"], len(names))
        raw, _ = export.build(self.catalog, dict(query, preflight_id=plan["preflight_id"]))
        self.assertEqual(export.verify_archive(raw)["samples"], len(names))
        return plan, raw

    def test_different_png_encodings_share_one_split_and_original_byte_checks(self):
        self.add("D", "red", 1)
        self.add("E", "red", 9)
        plan, _ = self.build("ADE")
        self.assertEqual(len({r["image_sha256"] for r in plan["rows"]}), 3)
        self.assertEqual(len({r["lineage_group"] for r in plan["rows"]}), 1)
        self.assertEqual(len({r["split"] for r in plan["rows"]}), 1)

    def test_edit_input_and_output_inherit_even_reencoded_holdouts(self):
        first, _ = self.build("ABC")
        colors = dict(A="red", B="green", C="blue")
        source = next(r for r in first["rows"] if r["split"] == "test")
        self.add("D", colors[source["case_id"]], 9)
        self.add("E", "purple", before="D.png")
        edited, _ = self.build("E", "edit_pairs")
        self.assertEqual(edited["rows"][0]["split"], "test")
        self.assertEqual(edited["registry"]["frozen"], 1)
        self.add("F", "purple", 9)
        after, _ = self.build("F")
        self.assertEqual(after["rows"][0]["split"], "test")
        other = next(r for r in first["rows"] if r["split"] == "train")
        self.add("G", colors[other["case_id"]], 1, before="D.png")
        with self.assertRaises(RevisionConflict):
            export.preflight(self.catalog, {"case_ids": ["G"], "purpose": "edit_pairs"})

    def test_readback_checks_actual_pixels_even_without_new_lineage_tags(self):
        self.add("D", "red", 9)
        _, raw = self.build("AD")
        with ZipFile(BytesIO(raw)) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(files.pop("manifest.json"))

        def archive_bytes():
            out = BytesIO()
            with ZipFile(out, "w") as archive:
                for name, payload in files.items():
                    archive.writestr(name, payload)
                archive.writestr("manifest.json", json.dumps(manifest))
            return out.getvalue()

        for item in manifest["samples"]:
            item["lineage"] = [t for t in item["lineage"] if not t.startswith("pixels:")]
        self.assertEqual(export.verify_archive(archive_bytes())["samples"], 2)
        second = manifest["samples"][1]
        second.update(split="test", lineage_group="other")
        with self.assertRaisesRegex(ValueError, "相同显示像素"):
            export.verify_archive(archive_bytes())
        second["lineage"].append("pixels:16x16:wrong")
        with self.assertRaisesRegex(ValueError, "来源指纹"):
            export.verify_archive(archive_bytes())

    def test_lost_pins_block_preview_publish_and_identical_replay(self):
        query = {"case_ids": list("ABC"), "purpose": "detection"}
        report, samples = export._evaluate(self.catalog, query)
        registry.publish(self.catalog, samples, report)
        new_report, new = export._evaluate(self.catalog, dict(query, case_ids=["B"]))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM assignments WHERE split='test'")
        with self.assertRaisesRegex(ValueError, "历史训练分区缺失"):
            export.preflight(self.catalog, query)
        for items, plan in ((samples, report), (new, new_report)):
            with self.assertRaisesRegex(ValueError, "历史训练分区缺失"):
                registry.publish(self.catalog, items, plan)
        self.assertEqual(len(registry.history(self.catalog)), 1)

    def test_changed_receipt_invalidates_guard_before_next_publication(self):
        self.build("ABC")
        report, samples = export._evaluate(self.catalog, {"case_ids": ["B"], "purpose": "detection"})
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE releases SET manifest=? WHERE revision=1", (b"{}",))
        with self.assertRaisesRegex(ValueError, "摘要不一致"):
            registry.publish(self.catalog, samples, report)
        self.assertEqual(len(registry.history(self.catalog)), 1)

    def test_legacy_registry_checked_once_then_previews_and_writes_use_guard(self):
        self.build("ABC")
        with closing(sqlite3.connect(self.db)) as db, db:
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
                db.execute(f"DROP TRIGGER {name}")
            db.execute("DROP TABLE publication_guard")
        with patch.object(registry, "audit", wraps=registry.audit) as audit:
            self.build("A")
            self.build("B")
            self.build("AB")
            self.build("ABC")
            self.assertEqual(audit.call_count, 1)
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("DROP TRIGGER invalidate_assignments_UPDATE")
                db.execute("UPDATE assignments SET split='train' WHERE split='test'")
            with self.assertRaisesRegex(ValueError, "训练分区与发布历史不一致"):
                export.preflight(self.catalog, {"case_ids": ["C"], "purpose": "detection"})
            self.assertEqual(audit.call_count, 2)
