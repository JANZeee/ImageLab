"""Regressions for crop boundaries, independently supported boxes and mask bounds."""
from importlib.util import find_spec
import unittest

from game_edit import people_detector


def person(coords, score=.85):
    return {"category": "people", "bbox_xyxy": coords, "score": score}


def fuse(full, tiles):
    return people_detector._fuse_people(
        (1000, 800), {(0, 0, 1000, 800): full, **tiles}, flag_uncertain=True)


class ViewFusionTests(unittest.TestCase):
    def test_crossing_a_seam_compares_to_visible_part_even_below_nms_iou(self):
        whole = person([400, 350, 540, 756])
        half = person([402, 351, 542, 509], .96)
        partial = person([399, 350, 540, 683], .91)
        self.assertEqual(fuse([whole], {
            (200, 0, 712, 512): [half],
            (200, 288, 712, 800): [partial],
        }), [whole])

    def test_crossing_horizontal_border_and_unrelated_small_person(self):
        whole = person([390, 180, 610, 390])
        partial = person([389, 179, 508, 390], .93)
        small = person([469, 360, 496, 406], .49)
        self.assertEqual(fuse([whole], {(0, 0, 512, 512): [partial, small]}), [whole, small])

    def test_unmatched_tile_and_strong_tiny_target_are_preserved(self):
        items = [person([120, 305, 209, 508], .92), person([96, 45, 111, 65], .8),
                 person([350, 148, 361, 176], .39)]
        self.assertEqual(fuse([], {(0, 0, 512, 512): items}), items)

    def test_unconfirmed_compact_and_border_objects_have_review_reason(self):
        compact = person([189, 90, 207, 109], .45)
        edge = person([0, 100, 80, 260], .36)
        view = (0, 0, 512, 512)
        items = fuse([], {view: [compact, edge]})
        self.assertEqual([p["review_reason"] for p in items], ["weak_tile_only"]*2)
        self.assertNotIn("review_reason", compact)
        self.assertNotIn("review_reason", fuse([person(compact["bbox_xyxy"], .39)], {view:[compact]})[0])


@unittest.skipUnless(find_spec("numpy"), "video analysis requires numpy")
class InstanceSupportTests(unittest.TestCase):
    def test_unbroken_mask_can_extend_feet_but_not_an_unrelated_fragment(self):
        import numpy as np
        from game_edit.video_labels import _people
        original = person([35, 10, 95, 140])
        row = {"people":[original], "instances":[{"id":3, "class_id":1, "score":.95}]}
        mask = np.zeros((240, 150), np.uint8)
        mask[11:170, 36:96] = 3
        result, = _people(row, mask)
        self.assertEqual(result["bbox_xyxy"], [35, 10, 95, 170])
        self.assertEqual(original["bbox_xyxy"][3], 140)
        mask[150:155] = 0
        self.assertEqual(_people(row, mask)[0]["bbox_xyxy"][3], 140)
        mask[150:] = 0
        self.assertEqual(_people(row, mask)[0]["bbox_xyxy"][3], 140)

    def test_only_independent_support_promotes_weak_tiles(self):
        from game_edit.video_labels import _track
        def row(weak=True, mask=None):
            candidate = dict(person([20, 15, 36, 32], .4), source="yolox", instance_id=mask)
            if weak:
                candidate["review_reason"] = "weak_tile_only"
            return {"detections":[candidate]}
        rows = [row(False), row(), row(), row(), row()]
        _track(rows)
        self.assertEqual([len(r["people"]) for r in rows], [1, 1, 1, 0, 0])
        self.assertNotIn("review_reason", rows[1]["people"][0])
        self.assertEqual(rows[-1]["people_review"][0]["review_reason"], "weak_tile_only")
        rows = [row(mask=2), row()]
        _track(rows)
        self.assertEqual([len(r["people"]) for r in rows], [1, 1])


if __name__ == "__main__":
    unittest.main()
