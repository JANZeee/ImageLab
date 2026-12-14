"""No paid requests. Verify bounds, rollback decisions, and the legacy route."""
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from game_edit import edit_guard, gameplay_fidelity, object_diagnostics
from game_edit.catalog import EditSource, digest
from game_edit.workflow import EditTools, RunError, run_edit


def png(color, size=(100, 80)):
    out = BytesIO()
    image = Image.new("RGBA", size, color)
    image.save(out, "PNG")
    return out.getvalue()


class EditGuardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = png((12, 24, 60, 100))
        self.sha = digest(self.base)
        self.source = EditSource(self.base, "image/png", {"parent_case_id":"a"}, {"after_sha256":self.sha})
        self.report = {
            "status":"ready", "case_id":"a", "image_sha256":self.sha, "image_size":[100,80],
            "ocr":{"verified_hud_numbers":[{"key":"vehicle_speed","raw_text":"143","bbox_xyxy":[75,60,90,70]}],
                   "words":[{"text":"143","bbox_xyxy":[74,61,91,70]}]},
        }
        self.enterContext(patch.object(edit_guard.harness_policy,"enabled",return_value=True))

    def edit(self, prompt, draw):
        return run_edit(self.base,"image/png",prompt,tools=EditTools("mock",draw),runs_dir=self.root)[0]

    def test_explicit_pixel_bounds_keep_original_alpha_and_unfiltered_candidate(self):
        draw = Mock(return_value=png("red"))
        folder = self.edit("限定区域 [3,4,12,15] 变红",draw)
        check = json.loads((folder/"run.json").read_bytes())["pixel_checks"]
        self.assertEqual(check["changed_bbox_xyxy"], [3,4,12,15])
        self.assertEqual(check["edit_guard"]["candidate_outside_changed_pixels"],8000-99)
        with Image.open(folder/"edited.png") as im:
            self.assertEqual(im.getpixel((12,14)),(12,24,60,100))
            self.assertEqual(im.getpixel((11,14)),(255,0,0,255))
        self.assertTrue((folder/"unprotected.png").is_file())
        draw.assert_called_once()

    def test_reject_invalid_explicit_bounds_before_drawing(self):
        draw = Mock()
        for box in ("[10,9,7,8]", "[0,0,110,90]", "[1,2,3]", "[1,2,3,4] [2,3,4,5]"):
            with self.assertRaises(RunError):
                self.edit("bbox_xyxy=" + box + " change tint",draw)
        draw.assert_not_called()

    def test_bad_canvas_rolls_back_and_legacy_bypasses_guard(self):
        draw = Mock(return_value=png("red",(101,81)))
        prompt = "edit_box=[10,20,30,40] adjust"
        folder = self.edit(prompt,draw)
        check = json.loads((folder/"run.json").read_bytes())["pixel_checks"]
        self.assertTrue(check["pixels_identical"])
        self.assertEqual(check["edit_guard"]["reason"],"canvas_size_changed")
        with patch.object(edit_guard.harness_policy,"enabled",return_value=False):
            folder = self.edit(prompt,draw)
            check = json.loads((folder/"run.json").read_bytes())["pixel_checks"]
            self.assertFalse(check["same_dimensions"])
            self.assertNotIn("edit_guard",check)

    def test_erased_readout_keeps_original_and_reviewable_receipt(self):
        stream = BytesIO()
        image = Image.new("RGB", (100,80), "black")
        image.paste("white", (78,62,81,70))
        image.save(stream,"PNG")
        source = stream.getvalue()
        blank = png("black")
        region = {"kind":"hud_and_ocr","bbox_xyxy":[72,58,93,72],"source_sha256":digest(source)}
        reviewer = Mock(return_value={"status":"pass","annotations":[],"reasons":[],"source":"mock"})
        tools = EditTools("mock",Mock(return_value=blank),"reviewer",reviewer)
        folder,status = run_edit(source,"image/png","把车速从 143 改成 128",tools=tools,
                                 runs_dir=self.root,protected_edit=region)
        self.assertEqual(status,"needs_review")
        self.assertEqual((folder/"edited.png").read_bytes(),source)
        self.assertEqual(reviewer.call_args.args[2],source)
        receipt = json.loads((folder/"review.json").read_bytes())
        self.assertEqual(receipt["pixel_checks"]["edit_guard"]["reason"],"hud_contrast_lost")

    def test_only_unambiguous_version_bound_single_field_edits(self):
        with patch("game_edit.frame_annotations.status",return_value=self.report) as lookup:
            for prompt in ("保持车速 143 不变", "车速从143变为128，同时车漆改黄", "Change speed from 143 to 88",
                           "Change speed from 143 to 128 and turn the car blue"):
                self.assertIsNone(edit_guard.saved_region(None,self.source,prompt))
            lookup.assert_not_called()
            for prompt in ("把车速从 143 改成 128", "Only change the speed from 143 to 128."):
                guard = edit_guard.saved_region(None,self.source,prompt)
                self.assertEqual(guard["bbox_xyxy"],[72,58,93,72])
            self.report["image_sha256"]="wrong"
            self.assertIsNone(edit_guard.saved_region(None,self.source,prompt))
            self.report["image_sha256"]=self.sha
            self.report["ocr"]["words"][0]["bbox_xyxy"]=[15,20,31,30]
            self.assertIsNone(edit_guard.saved_region(None,self.source,prompt))
            self.report["ocr"]["words"][0]["bbox_xyxy"]=[74,61,91,70]
            rows = self.report["ocr"]["verified_hud_numbers"]
            rows.append(dict(rows[0]))
            self.assertIsNone(edit_guard.saved_region(None,self.source,prompt))

    def test_higher_score_with_new_defect_is_rejected_using_same_review(self):
        problem = {"aspect":"lighting","evidence_ids":["ref-1"]}
        baseline = {"status":"needs_repair","score":50,"issues":[problem],"brief_issues":[]}
        candidate = {**baseline,"score":90,"issues":[{**problem,"aspect":"camera"}]}
        row = {"winner":"A", "intent_a":True, "intent_b":True}
        report = {"candidate_position":"A", "initial_review":baseline}
        with (patch.object(gameplay_fidelity,"_audit_parts",return_value=[]),
              patch.object(gameplay_fidelity,"_visual",return_value=[]),
              patch.object(gameplay_fidelity,"_ask",return_value=row) as ask,
              patch.object(gameplay_fidelity,"_review",side_effect=(candidate,baseline))):
            report["models"] = {"recheck":"mock"}
            result,ok = gameplay_fidelity._paired(report,self.root,b"",b"",None,"mock")
            self.assertFalse(ok)
            self.assertEqual(result["rollback_reasons"],["new_visual_defect"])
            ask.assert_called_once()

    def test_unimproved_repair_preserves_scene_alpha_and_label(self):
        from tests.test_object_diagnostics import PersonDiagnosisTests
        args = PersonDiagnosisTests().fixture(wide=True)
        before = object_diagnostics.diagnose(**args,policy="envelope")
        with patch.object(object_diagnostics,"diagnose",return_value=before):
            result = object_diagnostics.repair_once(**args,policy="envelope")
        self.assertEqual(result[:4],(args["scene"],args["alpha"],args["label"],args["label_image_sha256"]))
        self.assertEqual(result[-1]["rollback_reasons"],["no_visual_defect_resolved"])
