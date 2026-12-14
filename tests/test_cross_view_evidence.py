"""Independent-read and class/geometry invariants, without network or weights."""

import os
import unittest
from unittest.mock import patch

from PIL import Image

from game_edit import annotation_policy, annotation_targets, local_ppocr, people_detector


def word(text, left, view, score=.93):
    return {"text": text, "score": score, "bbox_xyxy": [left, 0, left+25, 14], "_views": {view}}


@patch.dict(os.environ, IMAGELAB_HARNESS="enhanced")
class CrossViewTests(unittest.TestCase):
    def test_two_independent_crops_beat_conflicting_single_and_preserve_raw_confidence(self):
        rows = [word("48", 0, 0, .99), word("46", 1, 1), word("46", 2, 2)]
        chosen, = local_ppocr._merge(rows)
        self.assertEqual((chosen["text"], chosen["score"]), ("46", .93))
        evidence = chosen["cross_view"]
        self.assertEqual((evidence["status"], evidence["alternatives"]), ("conflict", ["48"]))
        self.assertEqual((evidence["views"], evidence["reads"]), (2, 3))
        self.assertNotIn("_views", chosen)

    def test_no_votes_from_same_view_shared_crop_or_neighboring_equal_literal(self):
        first = word("7", 1, 0)
        first["_views"].add(1)
        rows = [first, word("7", 1, 2), word("7", 2, 0), word("7", 31, 2)]
        kept = list(local_ppocr._merge(rows))
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[0]["cross_view"]["reads"], 1)
        self.assertEqual(kept[1]["cross_view"]["status"], "single_view")

    def test_supported_two_identical_values_at_independent_locations(self):
        kept = list(local_ppocr._merge([word("ON", x+d, d) for x in [0, 51] for d in [0, 1]]))
        self.assertEqual([c["cross_view"]["status"] for c in kept], ["supported"]*2)

    def test_legacy_keeps_cache_key_and_score_only_selection(self):
        with patch.dict(os.environ, IMAGELAB_HARNESS="legacy"):
            self.assertTrue(annotation_policy.local_recipe("ppocr").startswith("ppocr-tiled-v1/"))
            rows = [word("48", 0, 0, .99), word("46", 1, 1), word("46", 2, 2)]
            chosen, = local_ppocr._merge(rows)
            self.assertEqual(chosen["text"], "48")
            self.assertNotIn("cross_view", chosen)
        self.assertTrue(annotation_policy.local_recipe("ppocr").startswith("ppocr-cross-view-v2/"))

    def test_duplicates_and_cross_class_do_not_corroborate_other_targets(self):
        frame = Image.new("RGB", (980, 512))
        box = [40, 40, 80, 130]
        queries = [{"category":"player", "bbox_xyxy": box},
                   {"category":"person", "bbox_xyxy": [41, 40, 81, 130]},
                   {"category":"vehicle", "bbox_xyxy": box}]
        hits = [(0, .91, box), (0, .89, [41, 40, 81, 130])]
        with patch.object(people_detector, "_runtime", return_value=(None, None)), \
             patch.object(people_detector, "_predict_classes", return_value=hits) as predict:
            result = people_detector.target_evidence(frame, queries)
        self.assertEqual(predict.call_count, 2)
        self.assertEqual([r["views"] for r in result], [2, 0, 0])
        self.assertGreater(result[0]["score"], .9)
        self.assertEqual(result[1]["status"], "unconfirmed")

    def test_vehicle_uses_local_coco_detection_and_singleton_survives(self):
        frame = Image.new("RGB", (440, 240))
        vehicle = {"category":"vehicle", "bbox_xyxy":[20, 20, 90, 70], "id":"v", "status":"supported"}
        cars = {"objects":[vehicle], "coverage":"supported"}
        with patch.object(people_detector, "_runtime", return_value=(None,None)), \
             patch.object(people_detector, "_predict_classes", return_value=[(2,.8,vehicle["bbox_xyxy"])]):
            result = annotation_targets.assemble("vehicles", {}, cars, frame.size, "id", "sha", image=frame)
        obj, = result["objects"]
        self.assertTrue(result["yolo_available"])
        self.assertEqual(obj["cross_view"]["status"], "single_view")
        self.assertNotIn("cross_view", vehicle)

    def test_missing_optional_runtime_and_legacy_both_preserve_vlm_proposals(self):
        frame = Image.new("RGB", (90,90))
        people = {"objects":[{"category":"pedestrian", "bbox_xyxy":[1,2,16,32],
                             "status":"supported", "id":"p"}], "coverage":"supported"}
        def assemble():
            return annotation_targets.assemble("people", people, {}, frame.size, "id", "sha", image=frame)

        with patch.object(people_detector, "_runtime", side_effect=people_detector.PeopleDetectorError) as load:
            result = assemble()
            self.assertEqual(result["objects"][0]["cross_view"]["status"], "unavailable")
            with patch.dict(os.environ, IMAGELAB_HARNESS="legacy"):
                legacy = assemble()
            self.assertNotIn("cross_view", legacy["objects"][0])
            self.assertEqual(result["objects"][0]["track_id"], legacy["objects"][0]["track_id"])
            self.assertTrue(result["yolo_available"])
            load.assert_called_once()
