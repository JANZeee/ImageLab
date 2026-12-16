"""Provider-independent checks for grounded open-vocabulary annotation."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from game_edit import annotation_discovery as ad


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (240, 120))
        self.request = {"mode": "custom", "prompt": "只标注路灯和招牌文字"}
        self.box = [100, 200, 700, 300]
        self.plan = dict(summary="street", categories=["Street Lamp"], text_scope="signs",
                         objects=[dict(label="street_lamp", box_2d=self.box)],
                         texts=[dict(text="PROPOSED", box_2d=[700, 400, 800, 900])], truncated=False)
        self.check = dict(checks=[dict(id="t1", text="PROPOSED", decision="keep"),
                                  dict(id="o1", decision="refine", box_2d=[100, 200, 750, 300])],
                          object_coverage_complete=True, coverage_note="")
        self.ask = self.enterContext(patch.object(ad, "_ask"))
        self.enterContext(patch.object(ad, "vision_model", side_effect=lambda r: r))

    def discover(self, previous=None):
        self.ask.side_effect = [self.plan, self.check]
        return ad.run(self.image, self.request, cid="current", sha="f"*64, previous=previous)

    def test_blind_crops_refinement_and_source_integrity(self):
        original = self.image.tobytes()
        result = self.discover()
        self.assertEqual(result["coverage"], "supported")
        self.assertEqual(result["objects"][0]["bbox_xyxy"], [48, 12, 72, 90])
        self.assertEqual(result["texts"][0]["text"], "PROPOSED")
        self.assertEqual(self.image.tobytes(), original)
        self.assertEqual(self.ask.call_count, 2)
        model, parts, _ = self.ask.call_args.args
        self.assertEqual(model, "recheck")
        self.assertEqual(sum(p["type"] == "image" for p in parts), 2)
        self.assertNotIn("PROPOSED", str([p.get("text") for p in parts]))
        self.assertIn(self.request["prompt"], parts[0]["text"])

    def test_no_unverified_words_no_relocated_instance(self):
        self.check["checks"][0]["text"] = "SOMETHING ELSE"
        self.check["checks"][1]["box_2d"] = [20, 710, 200, 950]
        result = self.discover()
        self.assertEqual(result["texts"][0]["text"], "")
        self.assertEqual(result["texts"][0]["status"], "needs_review")
        self.assertEqual(result["objects"][0]["status"], "needs_review")
        self.assertEqual(result["coverage"], "uncertain")

    def test_nonexistent_and_duplicate_detections(self):
        self.plan["objects"].append(self.plan["objects"][0])
        self.check["checks"][0]["decision"] = "reject"
        self.check["checks"].append(dict(id="o2", decision="keep"))
        result = self.discover()
        self.assertEqual(len(result["objects"]), 1)
        self.assertEqual(result["texts"], [])
        self.assertEqual(set(result["rejected"]), {"o2", "t1"})

    def test_invalid_geometry_truncation_and_bad_response_ids(self):
        self.plan["objects"].append(dict(label="street_lamp", box_2d=[-5, 10, 50, 200]))
        self.assertEqual(self.discover()["coverage"], "uncertain")
        self.plan["objects"].pop()
        self.plan["truncated"] = True
        self.assertEqual(self.discover()["coverage"], "uncertain")
        self.check["checks"][1]["id"] = "t1"
        clash = self.discover()
        self.assertEqual(clash["error_code"], "review_ids")
        self.assertEqual(clash["texts"][0]["text"], "")
        self.assertEqual(clash["objects"][0]["status"], "needs_review")
        self.check["checks"].pop()
        incomplete = self.discover()
        self.assertEqual(incomplete["unresolved_ids"], ["o1"])
        self.assertEqual(incomplete["coverage"], "uncertain")
        self.assertEqual(incomplete["texts"][0]["status"], "supported")

    def test_partial_text_review_keeps_boxes_and_retries_missing_ids_only(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "retry.json"
        for i in range(1, 9):
            self.plan["texts"].append(dict(text=f"LINE{i}", box_2d=[i*70, 1, i*70+50, 250]))
        first = [self.check["checks"][1], self.check["checks"][0]]
        extra = [dict(id=f"t{i+1}", text=f"LINE{i}", decision="keep") for i in range(1, 9)]
        self.ask.side_effect = [self.plan, {**self.check, "checks":first+extra[:2]},
                                {**self.check, "checks":extra[2:]}]
        def run():
            return ad.run(self.image, self.request, cid="v2", sha="f"*64, resume_path=path)
        a = run()
        self.assertTrue(path.is_file())
        self.assertEqual(a["error_code"], "review_ids")
        self.assertEqual(a["objects"][0]["status"], "supported")
        self.assertEqual(len(a["unresolved_ids"]), 6)
        self.assertTrue(all(t["text"] == "" for t in a["texts"][3:]))
        self.assertEqual(self.ask.call_count, 2)
        b = run()
        self.assertNotIn("error", b)
        self.assertFalse(path.exists())
        self.assertEqual(a["objects"], b["objects"])
        self.assertEqual(b["resumed_checks"], 4)
        self.assertEqual(sum(t["status"] == "supported" for t in b["texts"]), 9)
        self.assertEqual(self.ask.call_count, 3)
        parts = self.ask.call_args.args[1]
        self.assertEqual(sum(p["type"]=="image" for p in parts), 7)
        self.assertNotIn("LINE", str(parts))

    def test_review_timeout_preserves_unconfirmed_geometry_and_respects_identity(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "retry.json"
        self.ask.side_effect = [self.plan, TimeoutError("sensitive"), self.plan, self.check]
        failed = ad.run(self.image, self.request, cid="one", sha="a"*64, resume_path=path)
        self.assertEqual(failed["objects"][0]["status"], "needs_review")
        self.assertEqual(failed["texts"][0]["text"], "")
        self.assertNotIn("sensitive", str(failed))
        self.assertNotIn("PROPOSED", str(failed))
        self.assertEqual(failed["error_code"], "review_unavailable")
        self.assertEqual(ad._resume(path, ["one", "a"*64, ad.recipe({"mode":"auto"}, None)]), {})
        result = ad.run(self.image, self.request, cid="two", sha="a"*64, resume_path=path)
        self.assertNotIn("error", result)
        self.assertEqual(self.ask.call_count, 4)

    def test_cancelled_review_is_not_a_partial_success(self):
        self.ask.side_effect = [self.plan, ad.Cancelled()]
        with self.assertRaises(ad.Cancelled):
            ad.run(self.image, self.request, cid="one", sha="a"*64)

    def test_inherit_vocabulary_only_and_invalidate_recipe(self):
        self.request = {"mode": "auto", "prompt": ""}
        old = self.discover()
        self.plan.update(categories=["bus"], objects=[dict(label="bus", box_2d=[100, 1, 200, 44])])
        self.check["checks"][1].update(decision="keep")
        current = self.discover(old)
        self.assertEqual([c["id"] for c in current["classes"]], ["street_lamp", "bus"])
        self.assertEqual([c["label"] for c in current["objects"]], ["bus"])
        self.assertEqual(current["objects"][0]["bbox_xyxy"], [0, 12, 11, 24])
        self.assertNotEqual(ad.recipe(self.request, old), ad.recipe(self.request, None))
        self.request = {"mode": "custom", "prompt": "公交车"}
        self.assertEqual(self.discover(old)["classes"], [{"id": "bus", "label": "bus"}])
        self.assertNotEqual(ad.recipe(self.request, old), ad.recipe({**self.request, "prompt": "人物"}, old))

    def test_text_only_can_return_no_objects_and_no_match_is_not_a_negative(self):
        self.request["prompt"] = "只读字"
        self.plan.update(categories=[], objects=[])
        self.check["checks"].pop()
        result = self.discover()
        self.assertEqual(result["classes"], [])
        self.assertEqual(result["objects"], [])
        self.assertEqual(result["texts"][0]["text"], "PROPOSED")
        unavailable = ad.unavailable(self.image, self.request, "new", "a"*64, result)
        self.assertTrue(unavailable["error"])
        self.assertEqual(unavailable["texts"], [])
        self.assertEqual(unavailable["coverage"], "uncertain")
