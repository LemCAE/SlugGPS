import unittest
from math import floor

from navigation_builder.envelope import TILE, landing_envelope
from navigation_builder.motion import motion_library


class EnvelopeTests(unittest.TestCase):
    def test_offsets_are_linked_to_descending_crossings(self):
        library = motion_library()
        trajectories = {t.id: t for t in library.trajectories}
        for (pose, direction, offset), prefixes in landing_envelope().items():
            for prefix in prefixes:
                trajectory = trajectories[prefix.trajectory]
                self.assertEqual((pose, direction), (trajectory.pose, trajectory.facing))
                self.assertGreater(prefix.fraction, 0)
                self.assertLessEqual(prefix.fraction, 1)
                a, b = trajectory.frames[prefix.tick - 1:prefix.tick + 1]
                x, y = [p + (q - p) * prefix.fraction for p, q in zip(a.hips, b.hips)]
                self.assertEqual(floor(x / TILE), offset[0])
                self.assertAlmostEqual(y - library.profile.chunk1_rad, offset[1] * TILE)
                self.assertGreater(a.hips[1], b.hips[1])

    def test_maxima_cannot_be_combined(self):
        offsets = {offset for (pose, facing, offset) in landing_envelope()
                   if pose == "crawl" and facing == 1}
        self.assertGreater(len(offsets), 10)
        self.assertNotIn((max(x for x, _ in offsets), max(y for _, y in offsets)), offsets)
