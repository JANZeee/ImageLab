import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from game_edit import game_segmentation as segment, perception_pages


class GameSegmentationTests(unittest.TestCase):
    def test_verified_world_is_clipped_to_native_ui_and_failed_crops_are_excluded(self):
        plan = {"game":"openttd","page_type":"shop","modalities":dict.fromkeys(("depth","semantic","instances"),"visible_world")}
        receipt = {"version":1, "size":[100,80], "model":"reader", "image_sha256":"sha", "ui":[[0,0,100,5]],
            "proofs":[{"kind":"world","box":[0,0,40,80],"accepted":True,"evidence":"uncut map terrain"},
                      {"kind":"world","box":[60,0,100,80],"accepted":False,"evidence":"purchase table"}]}
        reader = {"regions":[{"bbox_xyxy":[0,60,100,80]}], "visible_world_boxes_xyxy":[[0,0,100,80]]}
        scoped = segment.scoped_reader(reader,receipt,"sha",(100,80))
        valid, states = perception_pages.masks(plan,scoped,np.zeros((80,100),np.uint8))
        self.assertEqual(int(valid.sum()),40*55)
        self.assertEqual(states["semantic"]["status"],"available")
        self.assertEqual(reader["regions"],[{"bbox_xyxy":[0,60,100,80]}])
        with self.assertRaises(ValueError):
            segment.scoped_reader(reader,receipt,"stale",(100,80))
        receipt["proofs"][0]["box"] = [-5,0,80,80]
        with self.assertRaises(ValueError):
            segment.scoped_reader(reader,receipt,"sha",(100,80))

    def test_pixel_contour_refuses_leaking_mask_and_repeated_object(self):
        rgb=Image.new("RGB",(80,60))
        good=Image.new("L",rgb.size)
        ImageDraw.Draw(good).ellipse((25,20,52,41), fill=255)
        bad=Image.new("L",rgb.size,255)
        item={"point":[38,30],"box":[24,19,54,43],"name":"combat unit",
              "outline":[[25,30],[30,22],[41,20],[52,29],[46,39],[32,40]]}
        valid=np.ones((60,80),bool)
        valid[:25]=False
        with patch.object(segment.point_segmenter,"_predict",return_value=[(.99,bad),(.91,good)]):
            sem,inst,objects,classes=segment.panoptic(rgb,{"segments":[item,item]},valid)
        self.assertFalse(inst[:25].any())
        self.assertEqual(len(objects),1)
        cat,_=objects[1]
        self.assertEqual(classes[cat],"combat unit")
        self.assertTrue(np.array_equal(inst==1,(np.asarray(good)>0)&valid))
        self.assertTrue((sem[inst==1]==cat).all())

    def test_grounding_is_supported_per_game_and_skipped_on_flat_pages(self):
        plan={"game":"wesnoth","page_type":"gameplay","modalities":{"semantic":"scene","instances":"scene"}}
        self.assertTrue(segment.applies(plan))
        self.assertFalse(segment.applies({**plan,"page_type":"settings"}))
        self.assertFalse(segment.applies({**plan,"modalities":{"semantic":"not_applicable","instances":"not_applicable"}}))
        self.assertFalse(segment.applies({**plan,"game":"unprofiled-game"}))

    def test_stale_or_rejected_crops_cannot_seed_a_cached_instance(self):
        target={"name":"building", "box":[5,5,25,24], "point":[14,14], "outline":[[6,6],[23,10],[13,23]]}
        proof={"kind":"segments","box":target["box"],"proposed":"building","accepted":True,"evidence":"visible roof"}
        survey={"size":[32,32],"version":1,"model":"reader","image_sha256":"sha",
                "world":[],"ui":[],"segments":[target],"proofs":[proof]}
        self.assertIs(segment._bound_survey(survey,"sha",(32,32),"reader"),survey)
        with self.assertRaises(ValueError):
            segment._bound_survey(survey,"sha",(32,32),"other-reader")
        proof["accepted"]=False
        with self.assertRaises(ValueError):
            segment._bound_survey(survey,"sha",(32,32),"reader")
