import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from game_edit import acceptance as a, review, parallel_edits
from game_edit.workflow import EditTools


def image(color):
    b = BytesIO()
    Image.new("RGB", (100,80),color).save(b,"PNG")
    return b.getvalue()


def judge(plan, visual="pass"):
    return {"status":"pass","atomic_review":a.judge_result(plan,{
        row["id"]:{"status":visual, "evidence":"inspected"} for row in plan["items"]})}


def hud():
    return {"status":"ready", "image_sha256":"a"*64,"image_size":[100,80],
            "ocr":{"words":[{"text":"128","bbox_xyxy":[79,64,94,73],
                             "cross_view":{"status":"supported"}}],
                   "verified_hud_numbers":[{"key":"vehicle_speed","raw_text":"128",
                                            "bbox_xyxy":[77,62,96,75]}]}}


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,IMAGELAB_HARNESS="enhanced"))
        self.plan = a.plan("把右下角车速从 143 改成 128，同时保留车漆。",mode="edit")

    def test_split_and_derive_only_user_constraints(self):
        x = a.plan("Show two players and keep the score 8. Show a city.",mode="generate")
        self.assertEqual([i["kind"] for i in x["items"]],["count","hud","visual"])
        self.assertEqual(x["items"][0]["expected"],2)
        self.assertEqual(self.plan["items"][0]["expected"],"128")
        self.assertTrue(a.plan("; ".join(map(str, range(50))),mode="edit")["truncated"])

    def test_model_records_image_fail_in_one_request(self):
        result = dict(checks=dict(intent_match="pass",scene_preserved="pass"),reasons=["general"],
                      annotations=[],atomic_checks={"c1":{"status":"fail","evidence":"still 143"}})
        with patch.object(review,"interact",return_value=[{"type":"text","text":json.dumps(result)}]) as call:
            receipt = review.review_edit(None,"image/png",image("white"),"Show speed 128",api_key="fake",model="fake")
        call.assert_called_once()
        self.assertEqual(receipt["status"],"fail")
        self.assertEqual(receipt["atomic_review"]["checks"]["c1"]["evidence"],"still 143")

    def test_verified_boxes_require_unique_support_and_do_not_grow(self):
        ocr=hud()["ocr"]
        corrected=a.align_numbers(ocr,[100,80])
        self.assertEqual(corrected["verified_hud_numbers"][0]["bbox_xyxy"],[79,64,94,73])
        self.assertEqual(ocr["verified_hud_numbers"][0]["bbox_xyxy"],[77,62,96,75])
        ocr["words"].append(dict(ocr["words"][0]))
        self.assertIs(a.align_numbers(ocr,[100,80]),ocr)
        del ocr["words"][-1]
        ocr["words"][0]["bbox_xyxy"]=[75,60,99,78]
        self.assertIs(a.align_numbers(ocr,[100,80]),ocr)

    def test_failures_route_separately_and_missing_judgment_is_not_pass(self):
        c=self.plan
        self.assertEqual(a.evaluate(c,judge(c),hud())["route"],"pass")
        self.assertEqual(a.evaluate(c,judge(c,"fail"),hud())["route"],"image")
        self.assertEqual(a.evaluate(c,{},hud())["route"],"review")
        for change in [dict(key="money"),dict(raw_text="1128"),dict(bbox_xyxy=[1,2,9,16])]:
            r=hud()
            r["ocr"]["verified_hud_numbers"][0].update(change)
            self.assertEqual(a.evaluate(c,judge(c),r)["route"],"labels")
        r=hud()
        r["ocr"]["words"][0]["cross_view"]["status"]="conflict"
        self.assertEqual(a.evaluate(c,judge(c),r)["route"],"labels")

    def test_does_not_merge_repeated_widget_or_another_version(self):
        r=hud()
        r["ocr"]["verified_hud_numbers"].append({"key":"vehicle_speed","raw_text":"143","bbox_xyxy":[61,48,77,56]})
        self.assertEqual(a.evaluate(self.plan,judge(self.plan),r)["checks"][0]["reason"],"duplicate_owner")
        other=a.plan("Change speed to 140",mode="edit")
        self.assertEqual(a.evaluate(self.plan,judge(other),hud())["route"],"review")

    def test_player_count_requires_observed_role(self):
        c=a.plan("生成 2 个玩家",mode="generate")
        r=hud()
        player={"category":"person","observed_role":"player","status":"supported"}
        r["targets"]={"classes":["person"],"yolo_available":True,"objects":[player,dict(player)]}
        self.assertEqual(a.evaluate(c,judge(c),r)["route"],"pass")
        r["targets"]["objects"][1]["observed_role"]="pedestrian"
        self.assertEqual(a.evaluate(c,judge(c),r)["route"],"labels")

    def test_missing_or_stale_frame_identity_never_gets_acceptance(self):
        from types import SimpleNamespace
        pair = SimpleNamespace(data={"id":"case", "after_sha256":"a"*64, "acceptance_plan":self.plan})
        for fields in ({}, {"case_id":"other","image_sha256":"a"*64},
                       {"case_id":"case","image_sha256":"b"*64}):
            report = {"status":"ready", **fields}
            self.assertNotIn("acceptance", a.attach(None, pair, report))

    def test_legacy_does_not_request_or_rewrite(self):
        with patch.dict(os.environ,IMAGELAB_HARNESS="legacy"):
            self.assertIsNone(a.plan("车速 128", mode="edit"))
            ocr=hud()["ocr"]
            self.assertIs(a.align_numbers(ocr,[100,80]),ocr)
            self.assertEqual(a.judge_request(None,review.REVIEW_SCHEMA),("",review.REVIEW_SCHEMA))

    def test_parallel_is_explicit_and_selects_only_independently_passed_draw(self):
        brief="Add a tree."
        calls=[]
        def draw(src,mime,text):
            calls.append(text)
            return image("blue" if text==brief else "green")
        def inspect(src,mime,out,text):
            self.assertEqual(text,brief)
            verdict = "fail" if out==image("blue") else "pass"
            return {**judge(a.plan(text,mode="edit"),verdict), "status":verdict,
                    "source":"test","annotations":[],"reasons":["checked"]}
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        chosen, status=parallel_edits.compare(image("red"),"image/png",brief,
                        tools=EditTools("stub",draw,"judge",inspect),runs_dir=root)
        self.assertEqual((chosen.name,status,len(set(calls))),("localized","pass",2))
        with self.assertRaises(ValueError):
            parallel_edits.compare(image("red"),"image/png",brief,
                        tools=EditTools("stub",lambda *args:image("blue"),"judge",inspect),runs_dir=root)
