import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import data_engine, frame_annotations as labels, hud_glyph_edit
from game_edit.catalog import Catalog, RevisionConflict


class FrameAnnotationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {
            "RAZERIMAGELAB_SETTINGS_DIR": str(root / "settings"), "RAZERIMAGELAB_OCR_MODELS": ""}))
        (root / "pairs.json").write_text('{"version":1,"cases":[]}', encoding="utf-8")
        self.catalog = Catalog(root, root/"runs")
        content = BytesIO()
        Image.new("RGB", (100, 60)).save(content, "PNG")
        self.image = content.getvalue()
        saved = self.catalog.save(self.image, self.image, {"source_kind":"screenshot","objects":[]})
        self.cid, self.sha = saved["id"], saved["after_sha256"]

    def test_gemini_transcription_retains_multilingual_words_and_separate_occurrences(self):
        tokens = [{"text":"剩余", "box":[0,100,200,300]}, {"text":"4","box":[0,350,200,450]}]
        reply = {"lines":[{"words":[*tokens,tokens[0]]}, {"words":[{"text":"4","box":[500,350,700,450]}]}]}
        with patch.object(labels.hud_reader,"_ask",return_value=reply):
            result = labels._gemini_words(Image.new("RGB",(100,60)),"gemini-test")
        self.assertEqual([(w["text"],w["bbox_xyxy"],w["line"]) for w in result["words"]],
                         [("剩余",[10,0,30,12],0),("4",[35,0,45,12],0),("4",[35,30,45,42],1)])

    def test_both_branches_bound_to_same_frame_and_yolo_round_trips(self):
        labels.enqueue(self.catalog, self.cid, self.sha)
        self.assertEqual(labels.status(self.catalog, self.cid, self.sha)["status"], "processing")
        player = {"bbox_xyxy":[44, 10, 64, 50], "category":"player", "status":"supported"}
        people = {"recipe": labels.PLAYER_RECIPE, "objects":[player], "coverage":"supported"}
        ocr = {"recipe": labels.OCR_RECIPE, "words":[], "numeric_checks":[]}
        with (patch.object(labels,"_ocr",return_value=ocr) as text,
              patch.object(labels,"_gemini_words",return_value={"words":[]}),
              patch.object(labels,"_players",return_value=people) as players):
            labels.process(self.catalog, self.cid, self.sha)
            labels.enqueue(self.catalog, self.cid, self.sha)
            labels.process(self.catalog, self.cid, self.sha)
        self.assertEqual(text.call_count, 1)
        self.assertEqual(players.call_count, 1)
        with ZipFile(BytesIO(labels.export(self.catalog, self.cid, self.sha))) as bundle:
            self.assertEqual(bundle.read("image.png"), self.image)
            self.assertEqual(json.loads(bundle.read("ocr.json"))["word_source"],"gemini")
            self.assertEqual(bundle.read("yolo/labels/image.txt"), b"0 0.54000000 0.50000000 0.20000000 0.66666667\n")
            self.assertEqual(json.loads(bundle.read("manifest.json"))["image_sha256"],self.sha)
        with self.assertRaises(RevisionConflict):
            labels.export(self.catalog,self.cid,"9"*64)

    def test_word_geometry_uses_blind_crops_and_excludes_background(self):
        rows = [{"text":"ALIVE","bbox_xyxy":[10,10,40,20],"line":0},
                {"text":"window","bbox_xyxy":[50,10,80,20],"line":1}]
        result = {"items":[{"id":1,"text":"","box":[]},{"id":0,"text":"ALIVE","box":[250,250,750,750]}]}
        with patch.object(labels.hud_reader,"_ask",return_value=result) as ask:
            checked = labels._ground_words(Image.new("RGB",(100,60)),rows,"gemini-test")
        prompt = " ".join(p["text"] for p in ask.call_args.args[2] if p["type"]=="text")
        self.assertNotIn("ALIVE",prompt)
        self.assertEqual([w["text"] for w in checked["words"]],["ALIVE"])
        self.assertEqual(checked["words"][0]["proposal_bbox_xyxy"],[10,10,40,20])
        self.assertEqual(checked["words"][0]["bbox_xyxy"],[13,8,37,22])
        self.assertEqual(checked["unresolved_words"][0]["text"],"window")

    def test_word_geometry_keeps_verified_words_when_a_later_batch_fails(self):
        proposals = [{"text":str(i), "bbox_xyxy":[10,10,40,20], "line":i} for i in range(11)]
        reply = {"items":[{"id":i, "text":str(i), "box":[250,250,750,750]} for i in range(10)]}
        with patch.object(labels.hud_reader, "_ask", side_effect=[reply, RuntimeError("provider failed")]):
            result = labels._ground_words(Image.new("RGB", (100,60)), proposals, "gemini-test")
        self.assertIn("error", result)
        self.assertEqual([v["text"] for v in result["words"]], [str(i) for i in range(10)])
        self.assertEqual([(v["text"], v["reason"]) for v in result["unresolved_words"]], [("10", "read_failed")])

    def test_uncertain_coverage_omits_yolo_and_only_failed_branch_retries(self):
        labels.enqueue(self.catalog, self.cid, self.sha)
        ocr = {"recipe":labels.OCR_RECIPE,"words":[],"numeric_checks":[]}
        player = {"bbox_xyxy":[44, 10, 64, 50], "category":"player", "status":"supported"}
        with (patch.object(labels,"_ocr",return_value=ocr) as text,
              patch.object(labels,"_gemini_words",side_effect=lambda _,model:{"words":[],"recipe":"gemini-words-1/"+model}) as transcribe,
              patch.object(labels,"_players",side_effect=[ValueError("failed"),
                  {"recipe":labels.PLAYER_RECIPE,"coverage":"possibly_missing","objects":[player]}])):
            labels.process(self.catalog,self.cid,self.sha)
            self.assertEqual(labels.status(self.catalog,self.cid,self.sha)["status"],"partial")
            labels.enqueue(self.catalog,self.cid,self.sha,retry=True)
            labels.process(self.catalog,self.cid,self.sha)
        self.assertEqual(text.call_count,1)
        self.assertEqual(transcribe.call_count,1)
        with ZipFile(BytesIO(labels.export(self.catalog,self.cid,self.sha))) as bundle:
            self.assertNotIn("yolo/labels/image.txt",bundle.namelist())
            self.assertEqual(len(json.loads(bundle.read("players.json"))["objects"]),1)

    def hud_edit_fixture(self):
        box = [57,38,77,56]
        player = {"id":"p1", "category":"player", "status":"supported", "bbox_xyxy":[32,8,67,60]}
        ocr = {"recipe":labels.OCR_RECIPE, "verified_hud_numbers":[{"key":"ammo_clip", "bbox_xyxy":box}]}
        people = {"recipe":labels.PLAYER_RECIPE, "objects":[player], "coverage":"supported",
                  "case_id":self.cid, "image_sha256":self.sha}
        labels.enqueue(self.catalog, self.cid, self.sha)
        with (patch.object(labels,"_ocr",return_value=ocr),
              patch.object(labels,"_gemini_words",return_value={"words":[]}),
              patch.object(labels,"_players",return_value=people)):
            labels.process(self.catalog, self.cid, self.sha)
        child = hud_glyph_edit.repair(self.catalog, {"case_id":self.cid, "after_sha256":self.sha,
            "annotation_revision":None, "regions":[{"id":"ammo", "bbox_xyxy":box, "text":"20"}]})
        return child, player

    def test_verified_hud_edit_keeps_player_geometry_and_rebinds_export(self):
        child, player = self.hud_edit_fixture()
        args = self.catalog, child["id"], child["after_sha256"]
        labels.enqueue(*args)
        with (patch.object(labels,"_ocr",return_value={"recipe":labels.OCR_RECIPE}) as read_hud,
              patch.object(labels,"_gemini_words",return_value={"words":[]}),
              patch.object(labels,"annotate_people",side_effect=AssertionError("Unexpected player inference")) as detect):
            labels.process(*args)
        detect.assert_not_called()
        read_hud.assert_called_once()
        with ZipFile(BytesIO(labels.export(*args))) as archive:
            people = json.loads(archive.read("players.json"))
            self.assertEqual(people["objects"], [player])
            self.assertEqual(people["image_sha256"], child["after_sha256"])
            self.assertEqual(people["source_image_sha256"], self.sha)
            self.assertEqual(archive.read("yolo/labels/image.txt").count(b"\n"), 1)

    def test_changed_world_pixels_or_unverified_parent_hud_trigger_detection(self):
        child, _ = self.hud_edit_fixture()
        pair = self.catalog.get(child["id"])
        image = labels.displayed_frame(pair.asset("after").read_bytes())
        moved = image.copy()
        moved.putpixel((35, 10), (255, 0, 0))
        original_report = labels.status(self.catalog, self.cid, self.sha)
        for subcase, frame, source_report in (
                ("world pixels changed", moved, original_report),
                ("parent HUD unverified", image, {**original_report, "ocr":{}})):
            with (self.subTest(subcase=subcase), patch.object(labels,"status",return_value=source_report),
                  patch.object(labels,"annotate_people",return_value={"people_detection":{"objects":[]}}) as detect,
                  patch.object(labels,"_verify_players",return_value={"objects":[], "coverage":"supported"})):
                self.assertEqual(labels._players(self.catalog,pair,frame)["objects"], [])
                detect.assert_called_once()

    def test_readable_candidate_can_be_rechecked_and_keeps_original_index(self):
        fields = [{"key":"minimap","status":"observed","evidence_type":"icon"},
                  {"key":"ammo_clip","status":"unreadable","evidence_type":"text",
                   "field_type":"number","raw_text":"18","bbox_xyxy":[51,43,62,51]}]
        response = [{"index":0,"status":"wrong_owner", "claim":labels.audit.claim(fields[1])}]
        with patch.object(labels.audit,"verify_claims",return_value=response) as verify:
            reviewer = data_engine.NumericReview(Image.new("RGB",(100,60)), "gameplay", mode="full",
                                                 review="gemini-test", recheck="gemini-test", signature="test")
            checks = reviewer.run(fields)
        self.assertEqual(checks,[{**response[0], "index":1, "route":"full"}])
        self.assertEqual(verify.call_args.args[1][0]["status"],"observed")
        self.assertEqual(fields[1]["status"],"unreadable")

    def test_coverage_failure_prompts_a_single_tiled_pass_then_rechecks(self):
        pair = self.catalog.get(self.cid)
        near = {"id":"near","category":"people","bbox_xyxy":[44,10,64,50]}
        distant = {"id":"recovered-1","category":"people","bbox_xyxy":[15,25,20,30]}
        guessed = {"objects":[near],"coverage":"possibly_missing","coverage_evidence":"Body at corner"}
        outcome = {"objects":[near,{**distant,"status":"needs_review"}],
                   "coverage":"uncertain","coverage_evidence":"Small region ambiguous"}
        with (patch.object(labels,"annotate_people",return_value={"people_detection":{"objects":[near]}}),
              patch.object(labels,"_verify_players",side_effect=[guessed,outcome]) as review,
              patch.object(labels,"_recover_players",return_value=[distant]) as recover):
            result = labels._players(self.catalog,pair,Image.new("RGB",(100,60)))
        self.assertEqual(recover.call_count,1)
        self.assertEqual(review.call_args.args[1],[near,distant])
        self.assertEqual(result["coverage"],"uncertain")
        self.assertEqual(result["objects"][-1]["status"],"needs_review")

    def test_visual_locator_uses_one_coordinate_origin_and_keeps_repeated_values(self):
        row = {"key":"score","owner":"team","label":"Score","literal":"4"}
        answer = {"items":[{**row,"box":[40,800,80,830]}, {**row,"box":[100,800,140,830]}]}
        with patch.object(labels.hud_reader,"_ask",return_value=answer) as call:
            fields = labels._discover_numbers(Image.new("RGB",(1000,500)),"gameplay",[])
        self.assertEqual(sum(part["type"] == "image" for part in call.call_args.args[2]),1)
        self.assertEqual([r["bbox_xyxy"] for r in fields], [[800,20,830,40],[800,50,830,70]])
