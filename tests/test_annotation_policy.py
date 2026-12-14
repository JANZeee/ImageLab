import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from game_edit import annotation_policy as policy, annotation_targets as targets, frame_annotations as fa
from game_edit.catalog import Catalog, RevisionConflict


def frame(colour, level=6):
    raw = BytesIO()
    Image.new("RGB", (100, 50), colour).save(raw, "PNG", compress_level=level)
    return raw.getvalue()


def observation(role, x=10):
    return {"category":role, "id":role+str(x), "bbox_xyxy":[x,10,x+20,40], "status":"supported"}


def reviewed(*rows):
    return {"coverage":"supported", "objects": list(rows)}


class AnnotationPolicyTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {
            "RAZERIMAGELAB_SETTINGS_DIR":str(root/"settings"), "RAZERIMAGELAB_OCR_MODELS":""}))
        self.enterContext(patch.object(policy,"available",return_value=["ppocr","vlm"]))
        self.enterContext(patch("game_edit.perception.enqueue"))
        (root/"pairs.json").write_text('{"version":1,"cases":[]}',encoding="utf-8")
        self.cat = Catalog(root, root/"runs")
        self.img = frame("red")
        data = self.cat.save(self.img, self.img, {"source_kind":"screenshot","objects":[], "title":"CS2 match"})
        self.root = self.cat.get(data["id"])
        self.a = data["id"], data["after_sha256"]

    def child(self, before=None):
        data = self.cat.save(before or self.img,frame("blue"),{"source_kind":"model_edit","parent_frame":"after",
            "parent_case_id":self.a[0],"parent_image_sha256":self.a[1],"objects":[],"instruction":"Change the car"})
        return data["id"],data["after_sha256"]

    def configure(self, pair, scope="people_vehicles"):
        config = policy.policy(self.cat,self.cat.get(pair[0]))
        return fa.apply_policy(self.cat,{"case_id":pair[0],"after_sha256":pair[1],
            "targets":scope,"ocr_engine":"ppocr","revision":config["revision"]})

    def freeze_mocks(self):
        self.enterContext(patch.object(fa, "_ocr", return_value={"recipe":fa.OCR_RECIPE, "numeric_checks":[]}))
        self.enterContext(patch.object(fa, "_players",return_value={"recipe":fa.PLAYER_RECIPE,**reviewed(
            observation("player"),observation("pedestrian",55))}))
        self.enterContext(patch.object(targets,"vehicles", return_value=reviewed(observation("vehicle",78))))
        self.words = self.enterContext(patch.object(policy,"local_words",
            return_value=[{"text":"42","bbox_xyxy":[50,5,64,20],"line":0}]))
        self.cloud = self.enterContext(patch.object(fa,"_gemini_words"))
        self.ground = self.enterContext(patch.object(fa,"_ground_words"))

    def test_task_scope_survives_default_change_and_relabels_siblings(self):
        fa.enqueue(self.cat,*self.a)
        saved = policy.policy(self.cat,self.root)
        policy.save_defaults({"targets":"none","ocr_engine":"ppocr","revision":"initial"})
        b = self.child()
        c = self.child()
        self.assertEqual(policy.policy(self.cat,self.cat.get(b[0])),saved)
        result = self.configure(b)
        self.assertEqual(result["queued"],3)
        self.assertEqual(policy.policy(self.cat,self.cat.get(c[0])),result["policy"])
        with self.assertRaises(RevisionConflict):
            policy.save_task(self.cat,self.root,saved)
        self.freeze_mocks()
        fa.process(self.cat,*b)
        self.assertEqual(fa.status(self.cat,*b)["status"],"processing")
        self.words.assert_not_called()
        for pair in (self.a,b,c):
            fa.process(self.cat,*pair)
        self.cloud.assert_not_called()
        self.ground.assert_not_called()
        self.assertEqual(self.words.call_count,3)
        self.assertTrue(all(call.kwargs["cs2_counters"] for call in self.words.call_args_list))
        r = fa.status(self.cat,*b)
        self.assertEqual(r["ocr"]["word_source"],"local_ppocr")
        self.assertEqual(r["targets"]["parent_case_id"], self.a[0])
        self.assertEqual([o["track_status"] for o in r["targets"]["objects"]],["matched"]*3)
        with ZipFile(BytesIO(fa.export(self.cat,*b))) as z:
            self.assertEqual(json.loads(z.read("targets.json")), r["targets"])
            self.assertEqual(z.read("targets_yolo/classes.txt"),b"person\nvehicle\n")
            lines = z.read("targets_yolo/labels/image.txt").decode().splitlines()
            self.assertEqual([line[0] for line in lines], ["0","0","1"])
            self.assertEqual(lines[-1],"1 0.88000000 0.50000000 0.20000000 0.60000000")
        self.configure(b, "pedestrians")
        fa.process(self.cat,*self.a)
        fa.process(self.cat,*b)
        self.assertEqual(self.words.call_count,3)
        with ZipFile(BytesIO(fa.export(self.cat,*b))) as z:
            self.assertNotIn("yolo/classes.txt",z.namelist())
            self.assertEqual(z.read("targets_yolo/classes.txt"), b"pedestrian\n")
            self.assertEqual(len(json.loads(z.read("targets.json"))["objects"]),1)

    def test_local_failure_no_paid_fallback(self):
        self.freeze_mocks()
        self.words.side_effect = RuntimeError("fixture")
        self.configure(self.a,"none")
        fa.process(self.cat,*self.a)
        r=fa.status(self.cat,*self.a)
        self.assertEqual(r["status"],"partial")
        self.assertIn("未转用云端",r["errors"]["words"])
        self.assertEqual(r["targets"]["objects"],[])
        self.cloud.assert_not_called()
        self.ground.assert_not_called()

    def test_reject_stale_rules_or_tampered_target_exports(self):
        self.freeze_mocks()
        self.configure(self.a,"people")
        fa.process(self.cat,*self.a)
        file = self.cat.runs/fa.DIRECTORY/self.a[0]/self.a[1]/"report.json"
        report = json.loads(file.read_bytes())
        report["targets"]["image_sha256"]="0"*64
        file.write_text(json.dumps(report),encoding="utf-8")
        with self.assertRaises(RevisionConflict):
            fa.export(self.cat,*self.a)
        config=policy.policy(self.cat,self.root)
        policy.save_task(self.cat,self.root,{**config,"targets":"none"})
        self.assertEqual(fa.status(self.cat,*self.a)["status"],"failed")
        with self.assertRaises(RevisionConflict):
            fa.export(self.cat,*self.a)

    def test_parent_identity_allows_lossless_reencoding_only(self):
        self.assertNotEqual(frame("red",0),self.img)
        self.assertEqual(fa._tracking_parent(self.cat,self.cat.get(self.child(frame("red",0))[0])),self.a)
        self.assertIsNone(fa._tracking_parent(self.cat,self.cat.get(self.child(frame("orange"))[0])))

    def test_role_conflict_is_not_an_empty_training_example(self):
        old = targets.assemble("players",reviewed(observation("player")),{},(100,50),"a","a")
        new = targets.assemble("players",reviewed(observation("pedestrian")),{},(100,50),"b","b",old)
        self.assertEqual(new["objects"],[])
        self.assertIn("role_conflict",new["review_reasons"])
        self.assertFalse(new["yolo_available"])

    def test_duplicate_vehicle_needs_review(self):
        v = observation("vehicle")
        new = targets.assemble("vehicles",{},reviewed(v,v),(100,50),"c","c")
        self.assertEqual(len(new["objects"]),1)
        self.assertIn("duplicate_box",new["review_reasons"])
        self.assertFalse(new["yolo_available"])
