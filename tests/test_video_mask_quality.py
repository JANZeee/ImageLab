"""Temporal mask evidence and restored instance-ID invariants."""

import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from game_edit import perception_models as models
from game_edit.video_mask_repair import MaskRepair


def sample(index, *, observed=False, gap=False):
    values = np.full((128, 128, 3), 150, np.uint8)
    semantic = np.zeros(values.shape[:2], np.uint8)
    instance = np.zeros_like(semantic)
    silhouette = np.zeros_like(semantic, bool)
    silhouette[35:91, 50:68] = True
    silhouette[49:63, 41:76] = True
    values[silhouette] = (220, 168, 44) if not observed else (30, 60, 190)
    person = dict(category="people", track_id=3, source="yolox", bbox_xyxy=[39, 34, 77, 94],
                  score=.93 if observed else .39, instance_id=2 if observed else None)
    row = dict(index=index, people=[] if gap else [person], instances=[])
    if observed:
        row["instances"].append(dict(id=2, class_id=1, score=.95))
        semantic[silhouette] = 1
        instance[silhouette] = 2
    return row, Image.fromarray(values), semantic, instance


class TestVideoMaskQuality(unittest.TestCase):
    def test_short_gap_requires_native_anchors_and_visible_contrast(self):
        inputs = [sample(0, observed=True), sample(1), sample(2, gap=True),
                  sample(3, observed=True)]
        rows = [v[0] for v in inputs]
        # Occlusion, then a different existing category. Neither can be painted over.
        inputs[1][1].paste((150, 150, 150), (52, 53, 56, 62))
        inputs[1][1].paste((253, 245, 60), (59, 53, 65, 62))
        inputs[2][2][55:61, 54:64] = 90
        repair = MaskRepair(rows, lambda j: inputs[j][3])
        self.assertEqual([repair.apply(*v) for v in inputs], [0, 1, 1, 0])
        self.assertFalse(inputs[1][3][53:62, 52:56].any())
        self.assertFalse(inputs[1][3][53:62, 59:65].any())
        self.assertFalse(inputs[2][3][55:61, 54:64].any())
        self.assertTrue((inputs[2][2][55:61, 54:64] == 90).all())
        self.assertEqual(rows[1]["people"][0]["source"], "yolox")
        self.assertEqual(rows[2]["people"][0]["source"], "temporal_contrast")
        for row, _, sem, mask in inputs[1:3]:
            obj = row["instances"][0]
            self.assertTrue(obj["review_recommended"])
            self.assertTrue(row["people"][0]["review_recommended"])
            self.assertEqual((obj["anchor_index"], obj["next_anchor_index"]), (0, 3))
            self.assertEqual(row["people"][0]["instance_id"], obj["id"])
            self.assertTrue(np.array_equal(mask == obj["id"], sem == 1))

    def test_no_invention_when_hidden_unconfirmed_or_cut(self):
        for case in ("uniform", "cut", "occupied", "other", "weak", "derived", "duplicate"):
            with self.subTest(case=case):
                values = [sample(0, observed=True), sample(1, gap=True), sample(2, observed=True)]
                rows = [v[0] for v in values]
                row, rgb, sem, inst = values[1]
                if case == "uniform":
                    rgb.paste((150, 150, 150), (0, 0, *rgb.size))
                if case == "cut":
                    rgb.paste((0, 0, 0), (0, 0, 100, 128))
                if case == "occupied":
                    sem[:] = 110
                if case == "other":
                    rows[2]["people"][0]["track_id"] = 4
                if case == "weak":
                    rows[0]["people"][0]["score"] = .2
                if case == "derived":
                    rows[2]["people"][0]["mask_source"] = "temporal"
                if case == "duplicate":
                    row["people"].append(dict(rows[0]["people"][0], track_id=8, instance_id=None))
                repair = MaskRepair(rows, lambda j: values[j][3])
                self.assertEqual([repair.apply(*v) for v in values], [0, 0, 0])
                self.assertFalse(inst.any())
                self.assertFalse(any(p["track_id"] == 3 for p in row["people"]))

    def test_subpixel_instance_removed_without_renumbering(self):
        model = Mock()
        model.get_inputs.return_value = []
        model.run.return_value = ([None], [None])
        labels = Mock()
        labels.read_bytes.return_value = b'{"id2label":{"0":"person","8":"boat"}}'
        ids = np.full((4, 4), 2, np.uint16)
        ids[0, 0] = 1
        semantic = np.where(ids == 2, 1, 9).astype(np.uint16)
        objects = {1: (9, .95), 2: (1, .98)}
        with (patch.object(models, "session", return_value=model),
              patch.object(models, "weight", return_value=labels),
              patch.object(models, "_segments", return_value=(semantic, ids, objects))):
            sem, inst, objects, _ = models.panoptic(Image.new("RGB", (2, 2)))
        self.assertTrue((sem == 1).all())
        self.assertTrue((inst == 2).all())
        self.assertEqual(objects, {2: (1, .98)})
