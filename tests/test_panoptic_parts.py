"""One query for a whole object and another for its part can both lose."""
import unittest

import numpy as np

from game_edit.perception_models import _segments


def masks():
    # One separate instance, one large object and one contained detail.
    raw = np.full((3, 5, 19), -8, dtype=np.float32)
    raw[0, :, :4] = 5
    raw[1, :, 6:16] = 3
    raw[2, :, 12:16] = 6
    raw[2, :2, 12:16] = 1
    cls = np.full((3, 134), -8, dtype=np.float32)
    cls[:, 2] = 5
    return cls, raw


def infer(cls, raw):
    return _segments(cls, raw, (18, 5), (19, 5))


class PartCompetitionTests(unittest.TestCase):
    def test_rescue_one_instance_without_moving_accepted_pixels(self):
        cls, raw = masks()
        for order in ([0, 1, 2], [2, 1, 0]):
            sem, inst, objects = infer(cls[order], raw[order])
            self.assertEqual(len(objects), 2)
            self.assertTrue(np.all(inst[:, :4] == 1))
            self.assertTrue(np.all(inst[:, 6:16] == 2))
            np.testing.assert_array_equal(sem, (inst > 0) * 3)
            self.assertEqual(np.count_nonzero(sem), 70)

    def test_accepted_objects_and_neighbours_stay_separate(self):
        cls, raw = masks()
        raw[2] = -8
        raw[2, :, 15:19] = 6
        sem, inst, objects = infer(cls, raw)
        self.assertEqual(sem.shape, (5, 18))
        self.assertEqual(len(objects), 3)
        self.assertNotEqual(inst[1, 14], inst[1, 15])

    def test_peer_size_overlap_is_not_proof_of_a_part(self):
        cls, raw = masks()
        raw[2, :, 6:12] = 1
        raw[2, 1:, 10:16] = 6
        self.assertEqual(len(infer(cls, raw)[2]), 1)

    def test_no_recovery_for_stuff_weak_or_cross_category_proposals(self):
        for mode in ("stuff", "weak", "different", "third_rival"):
            with self.subTest(mode=mode):
                cls, raw = masks()
                if mode == "stuff":
                    cls[1:, [2, 82]] = cls[1:, [82, 2]]
                elif mode == "weak":
                    cls[2, -1] = 3.5
                    raw[1, :, 12:16] = 1  # still lose 12 of 50 pixels to the weaker part
                elif mode == "different":
                    cls[2, [1, 2]] = cls[2, [2, 1]]
                else:
                    raw[0, :2, 6:8] = 7
                sem, inst, objects = infer(cls, raw)
                self.assertEqual(len(objects), 1)
                self.assertFalse(sem[:, 8:].any())
                self.assertFalse(inst[:, 8:].any())
