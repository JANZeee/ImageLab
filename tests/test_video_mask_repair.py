import sys
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from game_edit.video_mask_repair import MaskRepair


def frame(index, left=10, track=3, *, observed=False):
    rgb = np.full((70, 110, 3), 110, np.uint8)
    sem = np.zeros(rgb.shape[:2], np.uint8)
    inst = np.zeros_like(sem)
    depth = np.ones_like(sem, dtype=np.float32)
    obj = np.s_[16:54, left+4:left+18]
    rgb[obj] = [10, 14, 20]
    depth[obj] = 3.
    person = dict(track_id=track, source="yolox", score=.8, instance_id=None,
                  bbox_xyxy=[left, 12, left+24, 58])
    row = dict(index=index, people=[person], instances=[])
    if observed:
        person["instance_id"] = 1
        row["instances"].append(dict(id=1, class_id=1, score=.96))
        sem[obj] = inst[obj] = 1
    return row, Image.fromarray(rgb), sem, inst, depth


class TestMaskRepair(unittest.TestCase):
    def start(self):
        repair = MaskRepair()
        self.assertEqual(repair.apply(*frame(0, observed=True)), 0)
        return repair

    def test_moving_instance_respects_existing_labels_and_uses_current_evidence(self):
        repair = self.start()
        row, rgb, sem, inst, depth = frame(1, left=14)
        # An existing instance, a stuff-only label and newly occluded pixels.
        row["instances"].append(dict(id=1, class_id=3, score=.97))
        sem[27:30, 20:28] = 3
        inst[27:30, 20:28] = 1
        sem[31:33, 21:27] = 115
        depth[40:43, 21:28] = .5
        self.assertEqual(repair.apply(row, rgb, sem, inst, depth), 1)
        self.assertTrue((sem[27:30, 20:28] == 3).all())
        self.assertTrue((sem[31:33, 21:27] == 115).all())
        self.assertTrue((inst[27:30, 20:28] == 1).all())
        self.assertFalse(inst[40:43, 21:28].any())
        self.assertEqual(inst[22, 22], 2)
        self.assertFalse(inst[22, 16])
        self.assertTrue(np.array_equal(inst == 2, sem == 1))
        p = row["people"][0]
        obj = row["instances"][1]
        self.assertEqual((p["source"], p["score"], p["instance_id"]), ("yolox", .8, 2))
        self.assertEqual(p["mask_source"], "temporal")
        self.assertEqual((obj["mask_source"], obj["anchor_index"]), ("temporal", 0))
        self.assertEqual(obj["score"], p["mask_score"])
        self.assertLessEqual(obj["score"], .8)

    def test_no_recursive_propagation_without_native_anchor_or_optional_cv(self):
        with patch.dict(sys.modules, {"cv2": None}):
            repair = self.start()
            for i in range(1, 5):
                parts = frame(i)[:-1]
                self.assertEqual(repair.apply(*parts), 1)
                self.assertEqual(parts[0]["instances"][0]["anchor_index"], 0)
            self.assertEqual(repair.apply(*frame(5)), 0)

    def test_reject_gaps_switches_and_unsupported_pixels(self):
        for reason in ("gap", "track", "drift", "scene", "rgb", "depth", "occupied", "weak"):
            with self.subTest(reason=reason):
                repair = self.start()
                row, rgb, sem, inst, depth = frame(2 if reason == "gap" else 1,
                                                  left=55 if reason == "drift" else 10,
                                                  track=6 if reason == "track" else 3)
                if reason == "scene":
                    rgb = Image.new("RGB", rgb.size, "white")
                if reason == "rgb":
                    rgb.paste((245, 230, 210), (10, 12, 34, 58))
                if reason == "depth":
                    depth.fill(.2)
                if reason == "occupied":
                    sem[16:52, 14:28] = 113
                if reason == "weak":
                    row["people"][0]["score"] = .2
                self.assertEqual(repair.apply(row, rgb, sem, inst, depth), 0)
                self.assertIsNone(row["people"][0]["instance_id"])
                self.assertFalse(inst.any())

    def test_does_not_reuse_ids_when_exhausted(self):
        repair = self.start()
        sample = frame(1)
        sample[0]["instances"] = [dict(id=i, class_id=3) for i in range(1, 256)]
        self.assertEqual(repair.apply(*sample), 0)
        self.assertFalse(sample[3].any())
