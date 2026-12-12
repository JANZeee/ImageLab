import hashlib
import importlib.util
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from PIL import Image

FILE = Path(__file__).resolve().parents[1] / "experiments/multigame-edits/judge.py"
SPEC = importlib.util.spec_from_file_location("multigame_edit_judge", FILE)
judge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(judge)


class EditVerdictTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"id":"demo", "operation":"add", "label":"traffic_cone", "source_sha256":"",
                     "target_xyxy":[12,12,18,18], "roi_xyxy":[10,10,20,20], "protected":[],
                     "expected_count_delta":1, "prompt":"private-sentinel"}
        self.delta = {"inside_changed_px": 30, "outside_changed_px": 0, "protected":[]}
        self.row = {"before": {"certainty":"readable", "objects":[], "evidence":"空"},
                    "after": {"certainty":"readable", "objects":[{"box":[200,200,800,800],"description":"锥桶"}],
                              "evidence":"锥桶在中央"},
                    "blend":"natural","remnants":"none","surroundings":"plausible","evidence":"没有接缝"}

    def test_wrong_box_distinguished_from_image_failure(self):
        ok = judge.evaluate(self.plan, self.row, self.delta)
        self.assertEqual((ok["status"],ok["target_iou"],ok["observed_target_bbox_xyxy"]), ("pass",1,[12,12,18,18]))
        self.plan["target_xyxy"] = [10,10,12,12]
        r = judge.evaluate(self.plan, self.row, self.delta)
        self.assertTrue(r["image_pass"])
        self.assertFalse(r["annotation_pass"])
        self.assertEqual(r["status"],"fail")

    def test_deleted_object_observation_bound_to_before_and_checks_remnants(self):
        self.row["after"],self.row["before"] = self.row["before"],self.row["after"]
        self.plan.update(operation="remove",expected_count_delta=-1)
        r = judge.evaluate(self.plan,self.row,self.delta)
        self.assertEqual((r["status"],r["target_box_frame"],r["observed_count_delta"]),("pass","before",-1))
        self.row["remnants"]="visible"
        self.assertFalse(judge.evaluate(self.plan,self.row,self.delta)["image_pass"])

    def test_hud_needs_both_reads_and_exact_display_separately(self):
        self.plan.update(operation="hud",before_value=1200,after_value=9,display_before="$1,200",display_after="$9")
        for k,t in (("before","$1,200"),("after","9")):
            self.row[k]={"certainty":"readable","evidence":"清晰","display_text":t,"box":[200,200,800,800]}
        r=judge.evaluate(self.plan,self.row,self.delta)
        self.assertTrue(r["image_pass"])
        self.assertFalse(r["annotation_pass"])
        self.row["before"].update(certainty="uncertain",box=[],display_text="")
        self.row["after"]["display_text"]="$9"
        self.assertEqual(judge.evaluate(self.plan,self.row,self.delta)["status"],"inconclusive")

    def test_outside_changes_block_acceptance_and_call_is_cached(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            image_dir=d/"cases"/"demo"
            image_dir.mkdir(parents=True)
            (d/"plans").mkdir()
            source=Image.new("RGB",(30,30),"black")
            source.save(image_dir/"before.png")
            source.putpixel((28,10),(255,0,0))
            source.putpixel((14,16),(255,0,0))
            source.save(image_dir/"after.png")
            self.plan["source_sha256"]=hashlib.sha256((image_dir/"before.png").read_bytes()).hexdigest()
            (d/"plans"/"demo.json").write_text(json.dumps(self.plan))
            with (patch.object(judge,"runtime_snapshot",return_value=nullcontext()),
                  patch.object(judge,"vision_model",return_value="unit"),
                  patch.object(judge,"gemini_key",return_value="unit"),
                  patch.object(judge.gemini,"interact",return_value=[{"type":"text","text":json.dumps(self.row)}]) as call):
                first=judge.run(d,"demo"); second=judge.run(d,"demo")
                self.assertEqual(first, second)
                self.assertEqual(first["region_delta"]["outside_changed_px"],1)
                self.assertFalse(first["image_pass"])
                self.assertEqual(call.call_count,1)
                text_parts=" ".join(p["text"] for p in call.call_args.kwargs["parts"] if p["type"]=="text")
                self.assertNotIn("private-sentinel",text_parts)
                self.assertNotIn("12,12",text_parts)


if __name__ == "__main__":
    unittest.main()
