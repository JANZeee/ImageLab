import tempfile
import threading
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from game_edit import hud_digit_audit as audit
from game_edit.catalog import Catalog, RevisionConflict


class DigitAuditTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (path / "pairs.json").write_text('{"version":1,"cases":[]}')
        self.catalog = Catalog(path, path / "runs")
        stream = BytesIO()
        Image.new("RGB", (120, 80), "black").save(stream, format="PNG")
        self.png = stream.getvalue()

    def publish(self, **meta):
        return self.catalog.save(self.png, self.png, {"title":"test", "objects":[], **meta})

    def test_generated_and_edited_frames_are_queued_but_single_upload_is_not(self):
        for props in ({"source_kind":"generated_scene"}, {"source_kind":"model_edit"},
                      {"source_kind":"layout_edit","editor_provider":"gemini"},
                      {"source_kind":"gemini_inpaint","editor_provider":"gemini"}):
            c = self.publish(**props)
            self.assertEqual(audit.get(self.catalog, c["id"])["status"], "pending")
        c = self.publish(source_kind="screenshot")
        self.assertIsNone(audit.get(self.catalog, c["id"]))

    def test_worker_recovers_published_job_and_cache_errors_can_retry_without_redrawing(self):
        c = self.publish(source_kind="generated_scene")
        cid, sha = c["id"], c["after_sha256"]
        with patch.object(audit, "_locate", side_effect=ValueError("offline")):
            self.assertEqual(audit.run(self.catalog, cid, sha)["status"], "error")
        with patch.object(audit, "_locate", return_value=("other_or_unknown", [], False)) as locate:
            self.assertEqual(audit.run(self.catalog, cid, sha)["status"], "error")
            result = audit.run(self.catalog, cid, sha, retry=True)
            self.assertEqual(result["status"], "no_digits")
            self.assertEqual(audit.run(self.catalog, cid, sha, retry=True), result)
            locate.assert_called_once()
        with self.assertRaises(RevisionConflict):
            audit.run(self.catalog, cid, "wrong")
        pack = self.catalog.dataset / "packs" / "sample"
        pack.mkdir(parents=True)
        (pack / "pairs.json").write_text('{"version":1,"cases":[]}')
        packed = self.catalog.select_pack("sample")
        frame = packed.save(self.png, self.png, {"title":"test", "source_kind":"generated_scene"})
        done = threading.Event()
        original = audit.run
        def complete(*args):
            result = original(*args)
            done.set()
            return result
        with (patch.object(audit, "run", side_effect=complete),
              patch.object(audit, "_locate", return_value=("other_or_unknown", [], False)),
              patch.object(audit, "_read_regions", side_effect=AssertionError("empty scan needs no OCR"))):
            stop = audit.start_worker(self.catalog)
            try:
                self.assertTrue(done.wait(5))
                self.assertEqual(audit.get(packed,frame["id"])["status"],"no_digits")
            finally:
                stop.set()

    def test_digits_rules_distinguish_duplicate_range_ambiguity_and_explicit_timer(self):
        rows = [{"kind":"squad_slot","legibility":"clear","observed_text":v} for v in ["2","2","3","5"]]
        rows += [{"kind":"equipment_key","legibility":"ambiguous","observed_text":""},
                 {"kind":"counter","legibility":"clear","observed_text":"2"},
                 {"kind":"timer","legibility":"clear","observed_text":"01:85"}]
        audit._classify("pubg_squad",rows,"01:35")
        self.assertEqual([r["reasons"] for r in rows], [["duplicate_slot"],["duplicate_slot"],[],["slot_range"],
                         ["unreadable"],[],["clock_seconds","expected_mismatch"]])
        audit._classify("other_or_unknown",rows)
        self.assertEqual([r["reasons"] for r in rows[:4]], [[],[],[],[]])
        self.assertEqual(audit._requested_timer({"instruction":"计时器显示 01:35。"}),"01:35")
        self.assertIsNone(audit._requested_timer({"instruction":"不要让倒计时显示 01:35。"}))

    def test_badges_are_refined_from_edges_at_a_different_size_and_offset(self):
        im = Image.new("RGB",(200,260),"#101010")
        draw = ImageDraw.Draw(im)
        slots = []
        for idx,color in enumerate(["#dab447","#965f3b","#df5954","#6487af"]):
            x,y=72,64+idx*36
            draw.rectangle((x,y,x+17,y+17),fill=color)
            draw.rectangle((x,y+20,x+90,y+24),fill="#eeeeee")
            drift = (-9,2,8,3)[idx]
            slots.append({"kind":"squad_slot","bbox_xyxy":[x-2,y+drift,x+20,y+21+drift]})
        audit._align_badges(im,slots)
        for idx,slot in enumerate(slots):
            l,t,r,b=slot["bbox_xyxy"]
            self.assertLessEqual(abs((l+r)/2-81),3)
            self.assertLessEqual(abs((t+b)/2-(73+idx*36)),3)

    def test_missing_explicit_timer_is_reported_without_manufacturing_a_label(self):
        c=self.publish(source_kind="generated_scene",generation={"prompt":"Show a timer reading exactly 01:35."})
        with patch.object(audit,"_locate",return_value=("other_or_unknown",[],False)):
            r=audit.run(self.catalog,c["id"],c["after_sha256"])
        self.assertEqual((r["status"],r["frame_issues"],r["regions"]),("needs_review",["timer_not_located"],[]))
