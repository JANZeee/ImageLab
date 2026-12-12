import unittest

from game_edit.layout_guard import fit_grounded_person


class GroundedPersonTests(unittest.TestCase):
    def test_moves_from_occupied_npc_to_reviewed_surface_before_freezing(self):
        obj = {"id": "people-1", "category": "people", "bbox_xyxy": [610, 205, 656, 314]}
        result = fit_grounded_person(obj, (1376, 768), [708, 315, 754, 330], [[596, 194, 676, 324]], [100, 115])
        l, t, r, b = result["bbox_xyxy"]
        self.assertTrue(708 <= (l + r) // 2 < 754 and 315 <= b - 1 < 330)
        self.assertEqual(b - t, 109)
        self.assertGreater(l - 6, 676)
        self.assertEqual(obj["bbox_xyxy"], [610, 205, 656, 314])

    def test_rejects_inpaint_halo_or_offscreen_placement(self):
        obj = {"bbox_xyxy": [38, 25, 48, 50]}
        with self.assertRaisesRegex(ValueError, "overlaps"):
            fit_grounded_person(obj, (100, 100), [39, 47, 46, 57], [[52, 35, 59, 44]], [20, 30])
        with self.assertRaisesRegex(ValueError, "frame"):
            fit_grounded_person(obj, (100, 100), [2, 2, 4, 5], [], [20, 30])
