"""Provider-independent checks for grounded open-vocabulary annotation."""
import unittest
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
        with self.assertRaises(ValueError):
            self.discover()
        self.check["checks"].pop()
        with self.assertRaises(ValueError):
            self.discover()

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
