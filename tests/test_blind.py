import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from PIL import Image, PngImagePlugin

from game_edit.blind import (
    agreement,
    create_batch,
    export_reference,
    image_bytes,
    session,
    submit,
)
from game_edit.catalog import Catalog, RevisionConflict
from game_edit.experiment import run_experiment


def image(color):
    out = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("software", "hidden-producer")
    Image.new("RGB", (20, 12), color).save(out, format="PNG", pnginfo=info)
    return out.getvalue()


VOTE = {
    "intent": "pass",
    "background": "pass",
    "objects": [{"category": "vehicle", "bbox_xyxy": [3, 2, 10, 7]}],
    "note": "independent observation",
}


class BlindTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.catalog = Catalog(root, root / "runs")
        self.pair = self.catalog.save(
            image("black"),
            image("gold"),
            {
                "instruction": "Insert one vehicle.",
                "title": "hidden title",
                "source_kind": "hidden-producer",
                "group": "game",
                "split": "dev",
                "has_object_reference": True,
                "target_ids": ["hidden-obj"],
                "objects": [
                    {
                        "id": "hidden-obj",
                        "category": "secret",
                        "bbox_xyxy": [0, 0, 2, 2],
                    }
                ],
            },
        )

    def batch(self):
        key = create_batch(
            self.catalog, {"case_ids": [self.pair["id"]], "reviewers": ["Fox", "Owl"]}
        )["manager_token"]
        data = session(self.catalog, key)
        return key, *(r["token"] for r in data["reviewers"]), data["tasks"][0]["id"]

    def test_roles_snapshots_and_no_implicit_gold(self):
        manager, first, second, tid = self.batch()
        for tok in (first, second):
            visible = json.dumps(session(self.catalog, tok))
            for hidden in (
                manager,
                self.pair["id"],
                "secret",
                "hidden",
                "sha256",
                "bbox",
                "reviews",
                "case_id",
            ):
                self.assertNotIn(hidden, visible)
        snapshot = image_bytes(self.catalog, second, tid, "after")
        with Image.open(BytesIO(snapshot)) as im:
            self.assertNotIn("software", im.info)
            self.assertEqual(im.getpixel((0, 0))[:3], (255, 215, 0))
        submit(self.catalog, first, tid, VOTE)
        self.assertNotIn("reviews", session(self.catalog, manager)["tasks"][0])
        self.assertFalse(session(self.catalog, second)["tasks"][0]["submitted"])
        with self.assertRaises(RevisionConflict):
            submit(self.catalog, manager, tid, VOTE | {"rationale": "checked"})
        with self.assertRaises(RevisionConflict):
            submit(self.catalog, first, tid, VOTE)
        submit(self.catalog, second, tid, VOTE | {"intent": "uncertain"})
        task = session(self.catalog, manager)["tasks"][0]
        self.assertIsNone(task["decision"])
        self.assertFalse(task["agreement"]["intent_agrees"])
        self.assertEqual(task["agreement"]["box_f1_at_05"], 1)
        with self.assertRaises(ValueError):
            submit(self.catalog, manager, tid, VOTE)
        submit(
            self.catalog, manager, tid, VOTE | {"rationale": "mask geometry checked"}
        )
        self.assertEqual(
            session(self.catalog, manager)["tasks"][0]["decision"]["objects"],
            VOTE["objects"],
        )
        self.assertEqual(
            self.catalog.get(self.pair["id"]).data["target_ids"], ["hidden-obj"]
        )
        # Revising source assets outside the catalog cannot change the batch's frozen view.
        self.catalog.get(self.pair["id"]).asset("after").write_bytes(image("red"))
        self.assertEqual(image_bytes(self.catalog, second, tid, "after"), snapshot)
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.batch()

    def test_other_batches_bounds_and_concurrent_submissions(self):
        _, first, _, tid = self.batch()
        _, other, _, _ = self.batch()
        with self.assertRaises(KeyError):
            submit(self.catalog, other, tid, VOTE)
        with self.assertRaises(KeyError):
            image_bytes(self.catalog, other, tid, "before")
        with self.assertRaises(ValueError):
            submit(
                self.catalog,
                first,
                tid,
                VOTE | {"objects": [{"category": "car", "bbox_xyxy": [0, 0, 21, 8]}]},
            )
        with self.assertRaises(ValueError):
            create_batch(
                self.catalog,
                {"case_ids": [self.pair["id"]], "reviewers": ["alice", "Ａlice"]},
            )

        def save(_):
            try:
                submit(self.catalog, first, tid, VOTE)
                return True
            except RevisionConflict:
                return False

        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sum(executor.map(save, range(2))), 1)

    def test_agreement_counts_class_mismatches_and_empty_cases(self):
        other = VOTE | {"objects": [{"category": "person", "bbox_xyxy": [3, 2, 10, 7]}]}
        self.assertEqual(agreement(VOTE, other)["matched"], 0)
        self.assertEqual(agreement(VOTE, other)["box_f1_at_05"], 0)
        self.assertIsNone(
            agreement(VOTE | {"objects": []}, VOTE | {"objects": []})["box_f1_at_05"]
        )

    def test_adjudicated_pack_can_be_benchmarked_and_rejects_modified_records(self):
        manager, first, second, tid = self.batch()
        for tok in (first, second):
            submit(self.catalog, tok, tid, VOTE)
        submit(
            self.catalog, manager, tid, VOTE | {"rationale": "verified against image"}
        )
        state = session(self.catalog, manager)
        task = state["tasks"][0]
        report = {
            "protocol": "framelab-blind-v1",
            "batch_id": state["batch_id"],
            "cases": [
                {
                    k: task[k]
                    for k in ("case_id", "before_sha256", "after_sha256", "reviews")
                }
                | {"adjudication": task["decision"]}
            ],
        }
        dest = self.catalog.runs / "final"
        self.assertEqual(export_reference(self.catalog, report, dest), 1)
        result = run_experiment(dest, self.catalog.runs, "components", "dev")
        self.assertEqual(
            result["per_case"][0]["annotation_source"], "human_adjudicated"
        )
        self.assertEqual(result["per_case"][0]["reference_boxes_xyxy"], [[3, 2, 10, 7]])
        with self.assertRaisesRegex(ValueError, "新的"):
            export_reference(self.catalog, report, dest)
        report["cases"][0]["adjudication"] = VOTE
        with self.assertRaisesRegex(ValueError, "不一致"):
            export_reference(self.catalog, report, dest.parent / "fake")
        self.assertFalse((dest.parent / "fake").exists())
