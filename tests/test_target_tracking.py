import unittest
from copy import deepcopy

from game_edit.target_tracking import link


def body(name, x, category="player"):
    return {"id": name, "category": category, "status": "supported", "bbox_xyxy": [x, 10, x+20, 70]}


class TargetTrackingTests(unittest.TestCase):
    def test_reordered_resized_detections_keep_identity_and_measurement(self):
        source = [body("people-1", 10), body("people-2", 60, "pedestrian")]
        parent = link(source, (100, 80), "A")
        current = [dict(body("people-1", 0, "pedestrian"), bbox_xyxy=[121, 15, 160, 105]),
                   dict(body("people-2", 0), bbox_xyxy=[20, 15, 60, 105])]
        copy = deepcopy((current, parent))
        result = link(current, (200, 120), "B", previous=parent)
        self.assertEqual((current, parent), copy)
        self.assertEqual(result["not_seen"], [])
        for observed, detected, old in zip(result["objects"], current, reversed(parent["objects"])):
            self.assertEqual(observed["track_id"], old["track_id"])
            self.assertEqual(observed["track_status"], "matched")
            self.assertGreater(observed["track_iou"], .9)
            for field in detected:
                self.assertEqual(observed[field], detected[field])

    def test_deletion_and_new_arrival_never_recycle_ids(self):
        original = link([body("det-1", 10), body("det-2", 60)], (100, 80), "A")
        removed = link([body("det-1", 60)], (100, 80), "B", previous=original)
        self.assertEqual(removed["objects"][0]["track_id"], original["objects"][1]["track_id"])
        missing, = removed["not_seen"]
        self.assertEqual(missing["track_status"], "not_seen")
        self.assertEqual(missing["track_id"], original["objects"][0]["track_id"])
        blank = link([], (100, 80), "C", previous=removed)
        self.assertFalse(blank["objects"])
        new, = link([body("det-1", 10)], (100, 80), "D", previous=blank)["objects"]
        self.assertEqual(new["track_status"], "new")
        self.assertNotEqual(new["track_id"], missing["track_id"])

    def test_ambiguous_or_conflicting_observations_do_not_take_an_old_id(self):
        for old, fresh, reason in (
            ([body("a", 40)], [body("b", 40, "pedestrian")], "class_conflict"),
            ([body("a", 40)], [body("b", 48)], "weak_or_contested_overlap"),
            ([body("a", 40), body("b", 46)], [body("c", 43)], "ambiguous_overlap"),
            ([body("a", 40)], [body("b", 40), body("c", 40)], "ambiguous_overlap"),
        ):
            with self.subTest(old=old, fresh=fresh):
                parent = link(old, (100, 80), "A")
                out = link(fresh, (100, 80), "B", previous=parent)
                self.assertEqual(len(out["not_seen"]), len(old))
                self.assertEqual(len({row["track_id"] for row in out["objects"]}), len(fresh))
                for item, detection in zip(out["objects"], fresh):
                    self.assertEqual(item["track_status"], "uncertain")
                    self.assertNotEqual(item["track_id"], item["previous_track_id"])
                    self.assertEqual(item["category"], detection["category"])
                    if len(fresh) == 1:
                        self.assertEqual(item["track_reason"], reason)

    def test_legacy_and_reordered_first_observations_are_deterministic(self):
        source = [body("a", 10), body("b", 60, "vehicle")]
        parent = {"objects": source, "case_id": "A", "image_size": [100, 80]}
        expected = link(source, (100, 80), "A")["objects"]
        for fresh in (link(source[::-1], (100, 80), "A"), link(source[::-1], (100, 80), "B", previous=parent)):
            self.assertEqual([r["track_id"] for r in fresh["objects"]], [r["track_id"] for r in reversed(expected)])

    def test_rejects_inconsistent_parent_identity_and_out_of_frame_boxes(self):
        with self.assertRaises(ValueError):
            link([body("a", 90)], (100, 80), "A")
        dupe = [dict(body("x", 10), track_id="T"), dict(body("y", 60), track_id="T")]
        with self.assertRaises(ValueError):
            link([], (100, 80), "B", previous={"case_id":"A", "image_size":[100, 80], "objects":dupe})
