import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from game_edit import jobs, training_export
from game_edit import split_registry as registry
from game_edit.catalog import Catalog, RevisionConflict, digest
from game_edit.training_release import assign_splits, json_bytes


def rows(names):
    return [{"case_id": name, "lineage": ["case:" + name], "image_sha256": digest(name.encode()),
             "files": {"annotations.json": digest(("labels:" + name).encode())}} for name in names]


def proposal(catalog, samples, purpose="detection"):
    assignment = registry.plan(catalog, samples)
    pack = catalog.dataset.name if catalog.root_catalog else "base"
    return {"purpose": purpose, "accepted": len(samples), "excluded": 0, "pack": pack,
            "preflight_id": digest(json_bytes([pack, purpose, samples])), "registry": assignment}


def splits(samples):
    return {r["case_id"]: (r["split"], r["lineage_group"]) for r in samples}


class SplitRegistryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.catalog = Catalog(self.root, self.root / "work space" / "runs")
        self.db_path = self.catalog.runs / registry.DATABASE

    def test_read_only_preview_preserves_original_algorithm(self):
        self.assertEqual(registry.history(self.catalog), [])
        self.assertEqual(registry.plan(self.catalog, [])["counts"], dict(train=0, val=0, test=0))
        samples = rows("ABC")
        old = deepcopy(samples)
        assign_splits(old)
        plan = registry.plan(self.catalog, samples)
        self.assertEqual(old, samples)
        self.assertEqual(plan["revision"], 0)
        self.assertEqual(plan["new"], 3)
        self.assertEqual(plan["counts"], dict(train=1, val=1, test=1))
        self.assertFalse(self.catalog.runs.exists())

    def test_incremental_export_across_purposes_and_restarts(self):
        first = rows("ABC")
        registry.publish(self.catalog, first, proposal(self.catalog, first))
        self.assertEqual([r["split"] for r in first], ["train", "val", "test"])
        old = splits(first)
        new_catalog = Catalog(self.root, self.catalog.runs)
        extended = rows("ECDAB")
        report = proposal(new_catalog, extended, "hud_ocr")
        self.assertEqual(report["registry"]["frozen"], 3)
        self.assertEqual(report["registry"]["new"], 2)
        self.assertEqual({k: splits(extended)[k] for k in old}, old)
        receipt = registry.publish(new_catalog, extended, report)
        self.assertEqual(receipt["revision"], 2)
        single = rows("C")
        registry.plan(self.catalog, single)
        self.assertEqual(splits(single)["C"], old["C"])
        self.assertEqual([r["revision"] for r in registry.history(self.catalog)], [2, 1])
        self.assertEqual(registry.history(self.catalog, limit=1), [receipt])
        original = registry.manifest(self.catalog, 1)
        self.assertEqual(original["samples"], first)
        self.assertEqual(digest(json_bytes(original)), registry.history(self.catalog)[1]["manifest_sha256"])
        self.assertNotIn("samples", receipt)

    def test_verified_zip_and_registry_agree_on_incremental_and_single_sample_exports(self):
        cases = []
        for i, name in enumerate("ABCDE"):
            path = self.root / f"{name}.png"
            Image.new("RGB", (16, 16), (i * 45, 11, 99)).save(path)
            cases.append({"id": name, "source_kind": "screenshot", "before": path.name, "after": path.name,
                          "after_sha256": digest(path.read_bytes()), "width": 16, "height": 16,
                          "has_object_reference": True, "objects": []})
        (self.root / "pairs.json").write_text(json.dumps({"version": 1, "cases": cases}))

        def export(names):
            query = {"purpose": "detection", "case_ids": list(names)}
            report = training_export.preflight(self.catalog, query)
            self.assertEqual(report["accepted"], len(names))
            raw, _ = training_export.build(self.catalog, {**query, "preflight_id": report["preflight_id"]})
            self.assertEqual(training_export.verify_archive(raw)["samples"], len(names))
            with ZipFile(BytesIO(raw)) as z:
                exported = json.loads(z.read("manifest.json"))["samples"]
            revision = registry.history(self.catalog, limit=1)[0]["revision"]
            manifest = registry.manifest(self.catalog, revision)
            self.assertEqual(manifest["samples"], exported)
            self.assertEqual(manifest["revision"], revision)
            self.assertEqual(manifest["volume_by_case"], {name: 1 for name in names})
            return splits(exported)

        with patch.object(training_export, "verify_archive", side_effect=ValueError("readback")):
            with self.assertRaisesRegex(ValueError, "readback"):
                export("ABC")
        self.assertEqual(registry.history(self.catalog), [])
        first = export("ABC")
        self.assertEqual(export("ABC"), first)
        self.assertEqual(len(registry.history(self.catalog)), 1)
        expanded = export("ABCDE")
        self.assertEqual(first, {key: expanded[key] for key in first})
        held_out = next(key for key, (split, _) in first.items() if split != "train")
        self.assertEqual(export(held_out), {held_out: first[held_out]})
        self.assertEqual([r["revision"] for r in registry.history(self.catalog)], [3, 2, 1])

    def test_transitive_group_and_bridge_conflict_are_atomic(self):
        initial = rows("ABC")
        registry.publish(self.catalog, initial, proposal(self.catalog, initial))
        children = rows("XY")
        children[0]["lineage"].extend(["case:C", "prompt:abc"])
        children[1]["lineage"].append("prompt:abc")
        report = proposal(self.catalog, children, "depth")
        self.assertEqual(report["registry"]["frozen"], 2)
        self.assertEqual(set(splits(children).values()), {splits(initial)["C"]})
        registry.publish(self.catalog, children, report)
        bridge = rows("Z")
        bridge[0]["lineage"].extend(["case:Y", "case:B"])
        with self.assertRaises(RevisionConflict):
            registry.plan(self.catalog, bridge)
        self.assertEqual(len(registry.history(self.catalog)), 2)
        self.assertEqual(registry.plan(self.catalog, rows("Z"))["frozen"], 0)

    def test_stale_different_release_rejected_but_identical_replay_is_idempotent(self):
        a, b = rows("ABC"), rows("DE")
        report_a, report_b = proposal(self.catalog, a), proposal(self.catalog, b)
        first = registry.publish(self.catalog, a, report_a)
        with self.assertRaises(RevisionConflict):
            registry.publish(self.catalog, b, report_b)
        self.assertEqual(registry.plan(self.catalog, b)["frozen"], 0)
        registry.publish(self.catalog, b, proposal(self.catalog, b))
        self.assertEqual(registry.publish(self.catalog, a, report_a), first)
        self.assertEqual(registry.publish(self.catalog, a, proposal(self.catalog, a)), first)
        a[0]["files"]["annotations.json"] = "0" * 64
        with self.assertRaises(RevisionConflict):
            registry.publish(self.catalog, a, report_a)
        self.assertEqual(len(registry.history(self.catalog)), 2)

    def test_failed_first_publication_does_not_pin_or_poison_registry(self):
        candidates = rows("AB")
        report = proposal(self.catalog, candidates)
        candidates[0]["files"]["annotations.json"] = "1" * 64
        with self.assertRaises(RevisionConflict):
            registry.publish(self.catalog, candidates, report)
        self.assertEqual(registry.history(self.catalog), [])
        report = proposal(self.catalog, candidates)
        self.assertEqual(report["registry"]["frozen"], 0)
        self.assertEqual(registry.publish(self.catalog, candidates, report)["revision"], 1)

    def test_same_token_concurrent_publications_create_one_version(self):
        samples = rows("ABC")
        report = proposal(self.catalog, samples)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: registry.publish(self.catalog, samples, report), range(12)))
        self.assertTrue(all(row == results[0] for row in results))
        self.assertEqual(registry.history(self.catalog), [results[0]])

    def test_root_pack_and_workspace_isolation(self):
        initial = rows("ABC")
        registry.publish(self.catalog, initial, proposal(self.catalog, initial))
        pack_dir = self.root / "packs" / "one"
        pack_dir.mkdir(parents=True)
        (pack_dir / "pairs.json").write_text(json.dumps({"version": 1, "cases": []}))
        second_pack = self.catalog.select_pack("one")
        for catalog in (second_pack, Catalog(self.root, self.root / "other-runs")):
            selected = rows("C")
            report = proposal(catalog, selected)
            self.assertEqual(report["registry"]["revision"], 0)
            self.assertEqual(report["registry"]["frozen"], 0)
            self.assertEqual(selected[0]["split"], "train")
            registry.publish(catalog, selected, report)
            self.assertEqual(registry.history(catalog)[0]["accepted"], 1)
        self.assertEqual(registry.history(self.catalog)[0]["accepted"], 3)

    def test_corrupt_unsupported_or_missing_receipt_fails_closed(self):
        samples = rows("ABC")
        registry.publish(self.catalog, samples, proposal(self.catalog, samples))
        with self.assertRaises(KeyError):
            registry.manifest(self.catalog, 2)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE releases SET manifest=? WHERE revision=1", (b"{}",))
        with self.assertRaises(ValueError):
            registry.manifest(self.catalog, 1)
        self.assertEqual(jobs.inspect(self.catalog.runs)[registry.DATABASE]["status"], "failed")
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("PRAGMA user_version=777")
        with self.assertRaises(ValueError):
            registry.plan(self.catalog, rows("A"))

    def test_database_cli_checks_pack_registries_and_restores_holdouts(self):
        pack_dir = self.root / "packs" / "two"
        pack_dir.mkdir(parents=True)
        (pack_dir / "pairs.json").write_text(json.dumps({"version": 1, "cases": []}))
        secondary = self.catalog.select_pack("two")
        original = rows("ABC")
        registry.publish(self.catalog, original, proposal(self.catalog, original))
        few = rows("XY")
        registry.publish(secondary, few, proposal(secondary, few, "depth"))
        prefix = ["--runs", str(self.catalog.runs)]
        copy = self.root / "database copy"
        with redirect_stdout(StringIO()):
            self.assertEqual(jobs.main(prefix + ["check"]), 0)
            self.assertEqual(jobs.main(prefix + ["backup", str(copy)]), 0)
        report = jobs.inspect(copy)
        self.assertEqual(report[registry.DATABASE]["rows"], {"releases": 1, "assignments": 3})
        self.assertEqual(report["packs/two/" + registry.DATABASE]["rows"], {"releases": 1, "assignments": 2})
        restored = Catalog(self.root, copy)
        self.assertEqual(registry.history(restored), registry.history(self.catalog))
        self.assertEqual(registry.history(restored.select_pack("two")), registry.history(secondary))
        single = rows("C")
        registry.plan(restored, single)
        self.assertEqual(single[0]["split"], "test")

        with closing(sqlite3.connect(secondary.runs / registry.DATABASE)) as db, db:
            db.execute("DELETE FROM assignments WHERE tag='case:X'")
        invalid = self.root / "bad backup"
        with redirect_stdout(StringIO()):
            self.assertEqual(jobs.main(prefix + ["check"]), 1)
            self.assertEqual(jobs.main(prefix + ["backup", str(invalid)]), 1)
        self.assertFalse(invalid.exists())

    def test_transaction_failure_rolls_back_assignments_and_history(self):
        initial = rows("ABC")
        registry.publish(self.catalog, initial, proposal(self.catalog, initial))
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("""CREATE TRIGGER fail_insert BEFORE INSERT ON assignments
                          WHEN NEW.tag='case:E' BEGIN SELECT RAISE(ABORT, 'injected'); END""")
        fresh = rows("DE")
        with self.assertRaises(ValueError):
            registry.publish(self.catalog, fresh, proposal(self.catalog, fresh))
        self.assertEqual(len(registry.history(self.catalog)), 1)
        self.assertEqual(registry.plan(self.catalog, fresh)["new"], 2)
