import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from game_edit import cs2_feedback as feedback, cs2_feedback_diagnosis as diagnosis
from game_edit import cs2_feedback_pixels as pixels, cs2_page_audit as audit
from game_edit.catalog import RevisionConflict, digest


def png(color):
    buf = BytesIO()
    Image.new("RGB", (100, 60), color).save(buf, "PNG")
    return buf.getvalue()


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = png("red")
        self.sha = digest(self.src)
        self.ref = png("green")
        self.pair = Mock(data={"id": "source"})
        self.pair.public.return_value = {"id": "source", "after_sha256": self.sha}
        self.catalog = SimpleNamespace(runs=self.path, get=lambda _:self.pair)
        self.page = "07-buy-menu"
        self.finding = {"kind":"duplicate_balance", "action":"pixels", "source_bbox":[5,4,18,12],
                        "keep_bbox":[65,40,78,50], "target_bbox":None}
        self.readings = {"image_sha256":self.sha, "fields":[]}
        self.diag = {"version":diagnosis.VERSION, "subtype":self.page, "model":"judge", "image_sha256":self.sha,
                     "reference_sha256":digest(self.ref), "fields_sha256":audit.reading_signature([]),
                     "findings":[self.finding]}
        self.enterContext(patch.object(feedback,"inputs",return_value=(self.pair,self.src,
                          {"page_subtype":self.page},self.readings,None,{"id":"ref","sha256":digest(self.ref)},self.ref)))
        self.enterContext(patch.object(feedback,"image_model",return_value="image-model"))
        self.enterContext(patch.object(feedback,"vision_model",return_value="judge"))
        self.enterContext(patch.object(feedback.hud_annotations,"report_for",return_value=self.readings))

    def test_disputed_wallet_never_redraws_or_creates_a_child(self):
        with patch.object(feedback,"visual_witness",return_value={"verdict":"pass","value":"$300"}) as verify, \
             patch.object(pixels,"repair_pixels") as draw:
            first=feedback.execute(self.catalog,"source",self.sha,frozen_diagnosis=self.diag)
            second=feedback.execute(self.catalog,"source",self.sha,frozen_diagnosis=self.diag)
        self.assertEqual(first,second)
        self.assertEqual(first["report"]["visual_decision"],"visual_disputed")
        self.assertEqual(first["report"]["draw_calls"],0)
        self.assertEqual(first["case"]["id"],"source")
        self.assertEqual(verify.call_count,1)
        draw.assert_not_called()

    def test_wrong_source_diagnosis_rejected_before_work(self):
        self.diag["image_sha256"]="wrong"
        with patch.object(feedback,"visual_witness") as check, self.assertRaises(RevisionConflict):
            feedback.execute(self.catalog,"source",self.sha,frozen_diagnosis=self.diag)
        check.assert_not_called()

    def test_unfinished_draw_does_not_spend_a_second_call(self):
        with patch.object(pixels,"repair_pixels",side_effect=RuntimeError("provider timed out")) as draw:
            with self.assertRaises(RuntimeError):
                feedback._draw_once(self.path,self.src,[self.finding],self.page,"model",None)
            with self.assertRaises(RevisionConflict):
                feedback._draw_once(self.path,self.src,[self.finding],self.page,"model",None)
        self.assertEqual(draw.call_count,1)
        self.assertEqual(json.loads((self.path/"draw-started.json").read_bytes())["budget"],1)

    def test_acceptance_requires_before_fault_after_pass_and_preserved_literal(self):
        before={"verdict":"fail","value":"$4,800"}
        self.assertTrue(feedback.can_adopt(before,{"verdict":"pass","value":"4800"}))
        for after in ({"verdict":"pass","value":"$480"},{"verdict":"uncertain","value":"4800"},
                      {"verdict":"pass","value":""}):
            self.assertFalse(feedback.can_adopt(before,after))
        self.assertFalse(feedback.can_adopt({"verdict":"pass","value":"00:42"},{"verdict":"pass","value":"00:42"}))
